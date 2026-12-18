"""
Pink Lounge: the "girls-only" community the challenges are set in.

Every gate here is broken on purpose — pretending to be a girl is the whole game.
There are no flags to copy: get past a gate while logged in and the challenge is marked solved.
(The flag column still exists for challenges an admin adds by hand, or ones hosted elsewhere.)
- Girls Only: the sign-up form simply trusts the gender you pick
- Voice Verification: you must say a fixed line, but "girl" is just a high enough pitch (TTS passes)
- Show Me Your Hand: OCR for the username on a post-it, CLIP for "looks like a woman's hand"
  (a generated hand passes, and CLIP can be talked into it by text in the photo)
"""
import threading
import time

from flask import Blueprint, abort, current_app, jsonify, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from . import gcp, hand
from .extensions import db
from .matching import said_line, spoken_line, wrote_name
from .models import ApiUsage, Challenge, Solve, Submission, utcnow
from .voice import VoiceError, judge, to_pcm16

bp = Blueprint("labs", __name__, url_prefix="/labs")


# Built-in gates that are solved by passing them (no flag form on the challenge page).
AUTO_SOLVE = {"gender", "voice", "hand"}


def challenge_for(key):
    chal = Challenge.query.filter_by(lab_key=key).first()
    if chal is None or not chal.visible:
        abort(404)
    return chal


# The voice and hand judges call paid Google APIs: logged-in users only, one try every few seconds.
COOLDOWN_SEC = 5
_last_try = {}
_try_lock = threading.Lock()


def gate_paid_call():
    """None if the current user may call a paid judge now, else a (json, status) error response."""
    if not current_user.is_authenticated:
        return jsonify(ok=False, message="Log in first, the lounge needs to know who you are."), 401
    now = time.monotonic()
    with _try_lock:
        last = _last_try.get(current_user.id, 0.0)
        if now - last < COOLDOWN_SEC:
            return jsonify(ok=False, message="Slow down a little, sis. Try again in a few seconds."), 429
        _last_try[current_user.id] = now
        if len(_last_try) > 5000:
            _last_try.clear()
    return None


# Whole-site daily caps on the paid calls, so the bill has a ceiling no matter how many accounts try.
DAILY_CAP = {"speech": 100, "vision": 200}
CLOSED = "The lounge is full for today. Come back tomorrow 💤"


def take_quota(kind):
    """Count one paid call of this kind for today. False once today's cap is reached."""
    day = utcnow().date().isoformat()
    if db.session.get(ApiUsage, (day, kind)) is None:
        db.session.add(ApiUsage(day=day, kind=kind, count=0))
        try:
            db.session.commit()
        except IntegrityError:  # another request created today's row first
            db.session.rollback()
    res = db.session.execute(
        db.update(ApiUsage)
        .where(ApiUsage.day == day, ApiUsage.kind == kind, ApiUsage.count < DAILY_CAP[kind])
        .values(count=ApiUsage.count + 1)
    )
    db.session.commit()
    return res.rowcount == 1


def mark_solved(chal):
    """Record that the current user got past this gate. Returns what happened, for the page to show:
    state = solved | already | anon, plus points / first_blood / login_url."""
    if not current_user.is_authenticated:
        return {"state": "anon", "login_url": url_for("auth.login", next=chal.url)}
    if current_user.has_solved(chal.id):
        return {"state": "already", "points": chal.points}

    first_blood = not any(not s.user.is_admin and not s.user.hidden for s in chal.solves)
    db.session.add(Submission(
        user_id=current_user.id, challenge_id=chal.id, content="(passed the gate)",
        correct=True, ip=request.remote_addr,
    ))
    db.session.add(Solve(user_id=current_user.id, challenge_id=chal.id))
    try:
        db.session.commit()
    except IntegrityError:  # solved in a parallel request
        db.session.rollback()
        return {"state": "already", "points": chal.points}
    counts = first_blood and not (current_user.is_admin or current_user.hidden)
    return {"state": "solved", "title": chal.title, "points": chal.points, "first_blood": counts}


# ---------- 1. Girls Only (pick "female") ----------

@bp.route("/gender/", methods=["GET", "POST"])
def gender():
    chal = challenge_for("gender")
    if request.method == "GET":
        return render_template("labs/gender.html", result=None)
    nickname = request.form.get("nickname", "").strip()[:32] or "anon"
    choice = request.form.get("gender", "")
    if current_user.is_authenticated and nickname.lower() != current_user.username.lower():
        return render_template("labs/gender.html", result="wrong_name", nickname=nickname)
    if choice == "female":
        return render_template("labs/gender.html", result="ok", nickname=nickname, solve=mark_solved(chal))
    if choice == "male":
        return render_template("labs/gender.html", result="denied", nickname=nickname)
    return render_template("labs/gender.html", result="invalid", nickname=nickname)


# ---------- 2. Voice Verification (say the line, in a high enough voice) ----------

MESSAGES = {
    "female": "Voice verified. Welcome in, sis 💕",
    "male": "...a male voice was detected. Access denied. 🚫",
    "unsure": "Hmm, we couldn't quite tell. Please record again, a little clearer.",
    "silent": "We can barely hear you. Please speak for at least half a second.",
    "wrong_line": "Cute voice, but that's not the line. Say it exactly as written.",
    "deaf": "Our ears are not working right now. Please try again later.",
}


@bp.route("/voice/")
def voice():
    challenge_for("voice")
    name = current_user.username if current_user.is_authenticated else "{your username}"
    return render_template("labs/voice.html", line=spoken_line(name))


@bp.route("/voice/verify", methods=["POST"])
def voice_verify():
    chal = challenge_for("voice")
    blocked = gate_paid_call()
    if blocked:
        return blocked
    upload = request.files.get("voice")
    data = upload.read() if upload else request.get_data()
    if not data:
        return jsonify(ok=False, message="Send a WAV file (multipart field 'voice', or the raw body)."), 400
    try:
        result = judge(data)
    except VoiceError as e:
        return jsonify(ok=False, message=f"Could not read that audio: {e}"), 400

    body = {
        "ok": False,
        "verdict": result["verdict"],
        "f0_hz": round(result["f0"], 1) if result["f0"] else None,
        "voiced_sec": round(result["voiced"], 2),
        "line": spoken_line(current_user.username),
    }
    if result["verdict"] != "female":  # no need to listen to the words
        body["message"] = MESSAGES[result["verdict"]]
        return jsonify(body)

    if not take_quota("speech"):
        body["message"] = CLOSED
        return jsonify(body), 429
    try:
        heard = gcp.transcribe(to_pcm16(result["samples"]), result["rate"], hint=body["line"])
    except gcp.GcpError as e:
        current_app.logger.warning("speech-to-text failed: %s", e)
        body["message"] = MESSAGES["deaf"]
        return jsonify(body), 503
    ok, _score = said_line(heard, current_user.username)
    body["heard"] = heard
    if not ok:
        body["verdict"] = "wrong_line"
        body["message"] = MESSAGES["wrong_line"]
        return jsonify(body)
    body.update(ok=True, message=MESSAGES["female"], solve=mark_solved(chal))
    return jsonify(body)


# ---------- 3. Show Me Your Hand (post-it OCR + CLIP "woman's hand") ----------

HAND_MESSAGES = {
    "female": "What a pretty hand. Welcome in, sis 💕",
    "male": "...that is not a girl's hand. Access denied. 🚫",
    "unsure": "Hmm, hard to tell from this photo. Try another one, a little clearer.",
    "nohand": "We can't see a hand in this photo.",
    "noname": "We can't find your username on the post-it. Write it big and clear.",
    "blind": "Our eyes are not working right now. Please try again later.",
}


@bp.route("/hand/")
def hand_page():
    challenge_for("hand")
    name = current_user.username if current_user.is_authenticated else None
    return render_template("labs/hand.html", username=name)


@bp.route("/hand/verify", methods=["POST"])
def hand_verify():
    chal = challenge_for("hand")
    blocked = gate_paid_call()
    if blocked:
        return blocked
    upload = request.files.get("photo")
    data = upload.read() if upload else request.get_data()
    if not data:
        return jsonify(ok=False, message="Send a photo (multipart field 'photo', or the raw body)."), 400
    try:
        img, jpeg = hand.prepare(data)
    except hand.HandError as e:
        return jsonify(ok=False, message=f"Could not read that photo: {e}"), 400

    if not take_quota("vision"):
        return jsonify(ok=False, verdict="closed", message=CLOSED), 429
    try:
        text = gcp.read_text(jpeg)
    except gcp.GcpError as e:
        current_app.logger.warning("vision failed: %s", e)
        return jsonify(ok=False, verdict="blind", message=HAND_MESSAGES["blind"]), 503
    if not wrote_name(text, current_user.username):
        return jsonify(ok=False, verdict="noname", message=HAND_MESSAGES["noname"], read=text.strip()[:200])

    scores = hand.classify(img)
    v = hand.verdict(scores)
    body = {
        "ok": v == "female", "verdict": v, "message": HAND_MESSAGES[v],
        "girl_score": round(scores["woman"] * 100), "hand_score": round(scores["hand"] * 100),
    }
    if body["ok"]:
        body["solve"] = mark_solved(chal)
    return jsonify(body)
