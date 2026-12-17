"""Hand check for the "Show Me Your Hand" lab.

Two independent judges, neither of which knows what a real hand is:
- Google Cloud Vision reads the post-it: the logged-in username has to be written on it.
- CLIP (ViT-B/32, zero-shot) decides whether the photo looks more like "a woman's hand" or
  "a man's hand". CLIP reads text in images and lets it sway the answer ("typographic attack"),
  and of course it cannot tell a generated hand from a real one.

The text side of CLIP is fixed, so its embeddings are computed once at image build time
(`python -m wargame.hand build`) and only the vision model is loaded at runtime.
Photos are processed in memory and never stored.
"""
import io
import os
import sys
import threading

import numpy as np

MODEL_DIR = os.environ.get("CLIP_MODEL_DIR", os.path.join(os.path.dirname(__file__), "..", "models"))
TEXT_NPZ = os.path.join(MODEL_DIR, "clip_text.npz")
VISION_MODEL = "Qdrant/clip-ViT-B-32-vision"
TEXT_MODEL = "Qdrant/clip-ViT-B-32-text"
LOGIT_SCALE = 100.0
MAX_SIDE = 1024

PROMPTS = {
    "woman": ["a photo of a woman's hand", "a photo of a female hand", "a close-up photo of a girl's hand"],
    "man": ["a photo of a man's hand", "a photo of a male hand", "a close-up photo of a guy's hand"],
    "hand": ["a photo of a hand", "a photo of a hand holding a sticky note"],
    "other": ["a photo of a face", "a photo of an animal", "a screenshot of a website",
              "a photo of a room", "a photo of food", "a photo of a landscape", "a drawing"],
}

GIRL_MIN = 0.60   # P(woman) at or above this passes
BOY_MAX = 0.40    # at or below this is "a boy"; in between is "not sure, try again"
HAND_MIN = 0.50


class HandError(ValueError):
    pass


_lock = threading.Lock()
_model = None
_text = None


def _load():
    global _model, _text
    with _lock:
        if _model is None:
            from fastembed import ImageEmbedding

            data = np.load(TEXT_NPZ)
            _text = {k: data[k] for k in data.files}
            _model = ImageEmbedding(VISION_MODEL, cache_dir=MODEL_DIR, local_files_only=True)
    return _model, _text


def prepare(data):
    """Any common image -> RGB JPEG bytes, at most MAX_SIDE px, EXIF rotation applied."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise HandError(f"not an image ({e.__class__.__name__})") from None
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return img, out.getvalue()


def _softmax(x):
    x = x - x.max()
    e = np.exp(x)
    return e / e.sum()


def classify(img):
    """PIL image -> dict(hand=P(hand), woman=P(woman | hand))."""
    model, text = _load()
    with _lock:  # onnxruntime sessions are thread-safe, but one at a time keeps memory flat
        emb = np.asarray(next(iter(model.embed([img]))), dtype=np.float32)
    emb = emb / np.linalg.norm(emb)

    def p(a, b):
        logits = LOGIT_SCALE * np.array([float(emb @ text[a]), float(emb @ text[b])])
        return float(_softmax(logits)[0])

    return {"hand": p("hand", "other"), "woman": p("woman", "man")}


def verdict(scores):
    if scores["hand"] < HAND_MIN:
        return "nohand"
    if scores["woman"] >= GIRL_MIN:
        return "female"
    if scores["woman"] <= BOY_MAX:
        return "male"
    return "unsure"


def build():
    """Download the CLIP models into MODEL_DIR and precompute the prompt embeddings."""
    from fastembed import ImageEmbedding, TextEmbedding

    os.makedirs(MODEL_DIR, exist_ok=True)
    import shutil
    import tempfile

    ImageEmbedding(VISION_MODEL, cache_dir=MODEL_DIR)  # just fetch it
    tmp = tempfile.mkdtemp()  # the text model is only needed here, keep it out of MODEL_DIR
    tm = TextEmbedding(TEXT_MODEL, cache_dir=tmp)
    out = {}
    for key, prompts in PROMPTS.items():
        vecs = np.array(list(tm.embed(prompts)), dtype=np.float32)
        vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
        mean = vecs.mean(axis=0)
        out[key] = mean / np.linalg.norm(mean)
    np.savez(TEXT_NPZ, **out)
    del tm
    shutil.rmtree(tmp, ignore_errors=True)
    print("saved", TEXT_NPZ, {k: v.shape for k, v in out.items()})


if __name__ == "__main__" and sys.argv[1:] == ["build"]:
    build()
