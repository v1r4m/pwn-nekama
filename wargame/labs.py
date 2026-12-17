"""
Pink Lounge: the "girls-only" community the challenges are set in.

Every gate here is broken on purpose — pretending to be a girl is the whole game.
There are no flags to copy: get past a gate while logged in and the challenge is marked solved.
(The flag column still exists for challenges an admin adds by hand, or ones hosted elsewhere.)
- Girls Only: the sign-up form simply trusts the gender you pick
- Voice Verification: only checks that your voice's pitch is high enough (TTS passes)
"""
from flask import Blueprint, abort, jsonify, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .models import Challenge, Solve, Submission
from .voice import VoiceError, judge

bp = Blueprint("labs", __name__, url_prefix="/labs")


# Built-in gates that are solved by passing them (no flag form on the challenge page).
AUTO_SOLVE = {"gender", "voice"}


def challenge_for(key):
    chal = Challenge.query.filter_by(lab_key=key).first()
    if chal is None or not chal.visible:
        abort(404)
    return chal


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
    if choice == "female":
        return render_template("labs/gender.html", result="ok", nickname=nickname, solve=mark_solved(chal))
    if choice == "male":
        return render_template("labs/gender.html", result="denied", nickname=nickname)
    return render_template("labs/gender.html", result="invalid", nickname=nickname)


# ---------- 2. Voice Verification (high pitch = girl) ----------

MESSAGES = {
    "female": "Voice verified. Welcome in, sis 💕",
    "male": "...a male voice was detected. Access denied. 🚫",
    "unsure": "Hmm, we couldn't quite tell. Please record again, a little clearer.",
    "silent": "We can barely hear you. Please speak for at least half a second.",
}


@bp.route("/voice/")
def voice():
    challenge_for("voice")
    return render_template("labs/voice.html")


@bp.route("/voice/verify", methods=["POST"])
def voice_verify():
    chal = challenge_for("voice")
    upload = request.files.get("voice")
    data = upload.read() if upload else request.get_data()
    if not data:
        return jsonify(ok=False, message="Send a WAV file (multipart field 'voice', or the raw body)."), 400
    try:
        result = judge(data)
    except VoiceError as e:
        return jsonify(ok=False, message=f"Could not read that audio: {e}"), 400

    body = {
        "ok": result["verdict"] == "female",
        "verdict": result["verdict"],
        "f0_hz": round(result["f0"], 1) if result["f0"] else None,
        "voiced_sec": round(result["voiced"], 2),
        "message": MESSAGES[result["verdict"]],
    }
    if body["ok"]:
        body["solve"] = mark_solved(chal)
    return jsonify(body)
