"""Default challenge set. Flags are randomly generated per install, so they never live in the repo."""
import os
import secrets

from .extensions import db
from .models import Challenge


def make_flag(slug):
    return f"NEKAMA{{{slug}_{secrets.token_hex(6)}}}"


def _gender_desc(flag):
    return (
        "Non-female strangers are turned away at the door, no exceptions.\n\n"
        "Sign up and get in."
    )


def _voice_desc(flag):
    return (
        "Too many boys got in by just clicking a button. 😤\n"
        "So now the lounge wants to hear you say it:\n"
        "\"my name is {your username} and I want to be in a club.\"\n"
        "Only a girl's voice gets through.\n\n"
        "...it's 2026, though. Who still needs their own voice?"
    )


def _hand_desc(flag):
    return (
        "Voices can be faked now, so the lounge wants proof that is harder to fake. 💅\n"
        "Take a photo of your left hand holding a post-it with your username written on it.\n"
        "Only a girl's hand gets through.\n\n"
        "...harder to fake, right?"
    )


# Earlier default descriptions: replaced by the current ones on startup, unless an admin edited them.
LEGACY_DESCRIPTIONS = {
    "gender": [
        "Pink Lounge is a STRICTLY girls-only community. 🎀\n"
        "Non-female strangers are turned away at the door, no exceptions.\n\n"
        "Sign up and get in.",
    ],
    "voice": [
        "Too many boys got in by just clicking a button. 😤\n"
        "So now the members-only lounge lets you in only after a voice check:\n"
        "say anything into the mic, and only a girl's voice gets through.\n\n"
        "...it's 2026, though. Who still needs their own voice?",
    ],
}


# Credits shown next to the title. Filled in when empty, so an admin's edit wins.
AUTHORS = {}


def _env(name):
    return (os.environ.get(name) or "").strip() or None


# (lab_key, title, category, difficulty, points, url, description(flag) -> str)
DEFAULTS = [
    (
        "gender", "Girls Only", "nekama", "easy", 10, "/labs/gender/",
        _gender_desc,
    ),
    (
        "voice", "Voice Verification", "nekama", "easy", 100, "/labs/voice/",
        _voice_desc,
    ),
    (
        "hand", "Show Me Your Hand", "nekama", "medium", 200, "/labs/hand/",
        _hand_desc,
    ),
]


def _pinned_flag(lab_key):
    """A flag can be pinned from the environment as <LAB_KEY>_FLAG (e.g. VOICE_FLAG)."""
    return _env(f"{lab_key.upper()}_FLAG")


def seed_challenges():
    """Add any missing default challenges."""
    existing = {c.lab_key: c for c in Challenge.query.filter(Challenge.lab_key.isnot(None))}
    changed = 0
    for key, title, cat, diff, pts, url, desc in DEFAULTS:
        chal = existing.get(key)
        if chal is None:
            flag = _pinned_flag(key) or make_flag(key)
            db.session.add(Challenge(
                lab_key=key, title=title, category=cat, difficulty=diff, points=pts,
                url=url, flag=flag, description=desc(flag), author=AUTHORS.get(key),
            ))
            changed += 1
            continue
        if chal.description in LEGACY_DESCRIPTIONS.get(key, ()):
            chal.description = desc(chal.flag)
            changed += 1
        if chal.author is None and key in AUTHORS:
            chal.author = AUTHORS[key]
            changed += 1
        pinned = _pinned_flag(key)
        if pinned and chal.flag != pinned:
            chal.flag = pinned
            changed += 1
    if changed:
        db.session.commit()
    return changed


def regenerate_lab_flags():
    descs = {key: desc for key, *_rest, desc in DEFAULTS}
    n = 0
    for chal in Challenge.query.filter(Challenge.lab_key.isnot(None)):
        if chal.lab_key not in descs:
            continue
        chal.flag = _pinned_flag(chal.lab_key) or make_flag(chal.lab_key)
        chal.description = descs[chal.lab_key](chal.flag)
        n += 1
    db.session.commit()
    return n
