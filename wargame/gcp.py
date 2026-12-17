"""Tiny REST client for the two Google Cloud APIs the labs use (Speech-to-Text, Vision).

On Cloud Run the service account's credentials come from the metadata server. For local runs,
pass a short-lived token in GCP_ACCESS_TOKEN (e.g. `gcloud auth print-access-token`).
GCP_PROJECT names the project billed for the calls.
"""
import base64
import os
import threading

import requests

TIMEOUT = 20
_lock = threading.Lock()
_creds = None


class GcpError(RuntimeError):
    pass


def _token():
    env = (os.environ.get("GCP_ACCESS_TOKEN") or "").strip()
    if env:
        return env
    global _creds
    import google.auth
    import google.auth.transport.requests

    with _lock:
        if _creds is None:
            _creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not _creds.valid:
            _creds.refresh(google.auth.transport.requests.Request())
        return _creds.token


def _post(url, body):
    try:
        headers = {"Authorization": f"Bearer {_token()}"}
    except Exception as e:  # no credentials configured
        raise GcpError(f"no Google Cloud credentials ({e.__class__.__name__})") from None
    project = (os.environ.get("GCP_PROJECT") or "").strip()
    if project:
        headers["x-goog-user-project"] = project
    try:
        r = requests.post(url, json=body, headers=headers, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise GcpError(f"request failed ({e.__class__.__name__})") from None
    if r.status_code != 200:
        raise GcpError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json()


def transcribe(pcm16, rate, hint=None):
    """16-bit mono PCM bytes -> best English transcript ('' if nothing was recognized)."""
    config = {
        "encoding": "LINEAR16",
        "sampleRateHertz": int(rate),
        "languageCode": "en-US",
        "maxAlternatives": 1,
    }
    if hint:
        config["speechContexts"] = [{"phrases": [hint], "boost": 15}]
    body = {"config": config, "audio": {"content": base64.b64encode(pcm16).decode()}}
    out = _post("https://speech.googleapis.com/v1/speech:recognize", body)
    parts = [r["alternatives"][0].get("transcript", "") for r in out.get("results", []) if r.get("alternatives")]
    return " ".join(p.strip() for p in parts).strip()


def read_text(image_bytes):
    """Image bytes -> all text Vision can read in it (handwriting included)."""
    body = {"requests": [{
        "image": {"content": base64.b64encode(image_bytes).decode()},
        "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
    }]}
    out = _post("https://vision.googleapis.com/v1/images:annotate", body)
    res = (out.get("responses") or [{}])[0]
    if "error" in res:
        raise GcpError(res["error"].get("message", "vision error"))
    return (res.get("fullTextAnnotation") or {}).get("text", "")
