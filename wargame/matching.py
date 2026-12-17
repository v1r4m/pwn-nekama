"""Loose text matching for what speech recognition / OCR hands back."""
import re
from difflib import SequenceMatcher

# handwriting / OCR look-alikes, folded the same way on both sides
_FOLD = str.maketrans({"0": "o", "1": "l", "i": "l", "|": "l", "5": "s", "8": "b", "_": "", "-": ""})


def words(s):
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split()


def compact(s):
    return "".join(words(s))


def fold(s):
    return re.sub(r"[^a-z0-9]", "", s.lower().replace("rn", "m").translate(_FOLD))


def ratio(a, b):
    return SequenceMatcher(None, a, b).ratio()


def spoken_line(username):
    return f"my name is {username} and I want to be in a club"


_DIGITS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
           "six": "6", "seven": "7", "eight": "8", "nine": "9", "underscore": "", "dash": "", "hyphen": "",
           "wanna": "wantto", "the": "a"}
_HEAD, _TAIL = "mynameis", "andiwanttobeinaclub"


def said_line(transcript, username):
    """Did the transcript say 'my name is <username> and I want to be in a club'? -> (ok, name_score).

    The fixed words must be there; the name only has to sound roughly right, since speech
    recognition spells unusual usernames however it likes ("zero two" for "02" is fine)."""
    got = "".join(_DIGITS.get(w, w) for w in words(transcript))
    if ratio(got[:len(_HEAD)], _HEAD) < 0.8:
        return False, 0.0
    # where does the fixed ending start? (allow a few letters of slack)
    cut, best = None, 0.0
    for k in range(len(_TAIL) - 3, len(_TAIL) + 4):
        if k <= len(got) - len(_HEAD):
            r = ratio(got[-k:], _TAIL)
            if r > best:
                cut, best = len(got) - k, r
    if cut is None or best < 0.85:
        return False, 0.0
    name = fold(got[len(_HEAD):cut])
    want = fold(username)
    score = 1.0 if name == want else ratio(name, want)
    return score >= 0.5, score


def wrote_name(text, username):
    """Does the OCR text contain the username (allowing handwriting look-alikes)?"""
    want = fold(username)
    if not want:
        return False
    for line in [text] + text.splitlines():
        got = fold(line)
        if want in got:
            return True
        # best window of the same length
        n = len(want)
        for i in range(max(1, len(got) - n + 1)):
            if ratio(got[i:i + n], want) >= 0.85:
                return True
    return False
