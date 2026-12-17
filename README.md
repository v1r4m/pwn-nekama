# Nekama Wargame
so this **STRICT** girls-only community **STRONGLY** restrict any non-female strangers... can you pwn this girls utophia? 🎀

**Nekama Wargame** is a wargame about pretending to be a girl on the internet.
Every challenge is a gate of **Pink Lounge**, a girls-only community, and every gate trusts
something it shouldn't. There are no flags to copy around: get past a gate while logged in
and you get a big **PROBLEM SOLVED!** and the points, first blood included.

## Challenges

| Challenge | Points | The gate | How it falls |
|---|---|---|---|
| Girls Only | 10 | The sign-up form asks for your gender | It believes whatever you pick. Pick "girl" |
| Voice Verification | 100 | Only a girl's voice gets in | It only measures pitch. A female TTS voice (or a pitch shifter) walks right in |

Gates in `AUTO_SOLVE` (`wargame/labs.py`) are solved by passing them, so their challenge page has no
flag form. Challenges an admin adds by hand (or ones hosted in another container later) still use
classic `NEKAMA{...}` flag submission.

> ⚠️ Spoilers below, for whoever runs the server.

### Voice Verification
`wargame/voice.py` estimates the speaker's fundamental frequency (F0) with a normalized
autocorrelation and takes the median over voiced frames:

- ≥ 165 Hz: girl, PROBLEM SOLVED!
- ≤ 150 Hz: boy, access denied
- in between: "couldn't tell, record again"

Nothing else is checked. That is the challenge: in 2026 a voice is just a number.
Tested against macOS `say` voices: male voices land at 78–125 Hz, female ones at 176–295 Hz.

The lab page records from the mic (or takes any audio file), converts it to 16 kHz mono WAV
in the browser and posts it to `/labs/voice/verify`. The endpoint takes a WAV directly too:

```bash
say -v Samantha -o voice.wav --data-format=LEI16@16000 "Hi, I'd love to join the lounge!"
curl -F voice=@voice.wav http://localhost:8000/labs/voice/verify
```

Mic recording needs a secure context (HTTPS or localhost); file upload works anywhere.

## Run it

### Docker (OrbStack, Coolify, …)
```bash
docker build -t pwn-nekama .
docker run -d --name pwn-nekama -p 8000:8000 -v pwn-nekama-data:/app/instance \
  -e ADMIN_USERNAME=admin -e ADMIN_PASSWORD='change-me-please' pwn-nekama
# → http://localhost:8000
```

Mount a volume at `/app/instance`, or every redeploy wipes the DB. Health check: `/healthz`.

| Variable | |
|---|---|
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | create the admin on first start (ignored if the account exists) |
| `TRUSTED_PROXIES=1` | see the real client IP / HTTPS behind a reverse proxy |
| `SESSION_COOKIE_SECURE=1` | when served over HTTPS |
| `SECRET_KEY` | optional (otherwise generated and kept on the volume) |
| `SITE_NAME` | defaults to `Nekama` (shown as "Nekama Wargame") |

### Local
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

flask --app run create-admin admin          # prompts for the password
flask --app run run --debug --port 5050     # → http://127.0.0.1:5050
```

On first start, the DB (`wargame.db`) and a secret key are created under `instance/`, and the challenges are added.

```bash
flask --app run reset-flags   # regenerate flags (only matters for flag-based challenges)
```

## Adding a gate
1. Add a route to `wargame/labs.py` (and a template under `templates/labs/`). When the player gets
   past the gate, call `mark_solved(challenge_for("<lab_key>"))` and show `labs/_solved.html`.
2. Add the key to `AUTO_SOLVE` and a row to `DEFAULTS` in `wargame/seed.py`. It shows up on the next start.

## Layout
```
wargame/
  __init__.py   app factory, CLI commands
  models.py     User / Challenge / Solve / Submission
  auth.py       sign up / log in
  main.py       challenges, submissions, scoreboard, profiles
  admin.py      admin pages
  labs.py       Pink Lounge gates (the challenges)
  voice.py      pitch-based "is this a girl's voice" check
  seed.py       default challenge set
  templates/  static/
```

The platform (accounts, flag submission with rate limit and first blood, scoreboard, admin)
comes from war-usg.
