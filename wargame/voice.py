"""Voice "gender" check for the Voice Verification lab.

It only estimates the speaker's fundamental frequency (F0) and calls anything high enough a girl.
That is the joke: a TTS voice, a pitch shifter or a helium balloon passes just as well.
(The lab also makes you say a fixed line; speech recognition checks the words, not the speaker.)

Typical speaking F0: adult male ~85-155 Hz, adult female ~165-255 Hz.
"""
import io
import wave

import numpy as np

FEMALE_MIN_HZ = 165.0  # median F0 at or above this passes
MALE_MAX_HZ = 150.0    # at or below this is "a boy"; in between is "not sure, try again"
F0_MIN, F0_MAX = 60.0, 500.0
MIN_VOICED_SEC = 0.5
MAX_SEC = 30.0


class VoiceError(ValueError):
    pass


def read_wav(data):
    """PCM WAV bytes -> (mono float32 samples in [-1, 1], sample rate)."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if rate < 8000 or rate > 96000:
                raise VoiceError(f"unsupported sample rate {rate} Hz")
            if n > rate * MAX_SEC:
                raise VoiceError(f"clip too long (max {int(MAX_SEC)} s)")
            raw = w.readframes(n)
    except (wave.Error, EOFError) as e:
        raise VoiceError(f"not a PCM WAV file ({e})") from None

    if width == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise VoiceError("only 8/16/32-bit PCM is supported")
    if channels > 1:
        x = x[: len(x) // channels * channels].reshape(-1, channels).mean(axis=1)
    return x, rate


def estimate_f0(x, rate):
    """Median F0 over voiced frames (normalized autocorrelation). Returns (f0 or None, voiced seconds)."""
    x = x - np.mean(x) if len(x) else x
    frame = int(rate * 0.04)
    hop = int(rate * 0.01)
    lo, hi = int(rate / F0_MAX), int(rate / F0_MIN)
    if len(x) < frame or frame <= hi:
        frame = hi * 2 + 1
    if len(x) < frame:
        return None, 0.0

    frames = np.lib.stride_tricks.sliding_window_view(x, frame)[::hop]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    gate = max(1e-3, 0.15 * float(np.percentile(rms, 95)))
    window = np.hanning(frame)
    nfft = 1 << (2 * frame - 1).bit_length()
    # autocorrelation of the window itself, to undo its taper (only lags up to hi+1 are used)
    wac = np.fft.irfft(np.abs(np.fft.rfft(window, nfft)) ** 2, nfft)[: hi + 2]
    wac = wac / wac[0]

    f0s = []
    for fr, level in zip(frames, rms):
        if level < gate:
            continue
        seg = fr * window
        spec = np.fft.rfft(seg, nfft)
        ac = np.fft.irfft(spec * np.conj(spec), nfft)[: hi + 2]
        if ac[0] <= 0:
            continue
        # normalize, and unbias (longer lags have fewer overlapping samples)
        ac = ac / ac[0] / wac
        search = ac[lo:hi + 1]
        best = int(np.argmax(search))
        peak = search[best]
        if peak < 0.6:
            continue  # unvoiced / noise
        # Prefer the shortest lag whose peak is nearly as strong (avoid octave-down errors).
        lag = best + lo
        for div in (4, 3, 2):
            cand = int(round(lag / div))
            if cand >= lo:
                a, b = max(lo, cand - 2), min(hi, cand + 2)
                local = ac[a:b + 1]
                if local.max() >= 0.9 * peak:
                    lag = a + int(np.argmax(local))
                    break
        # parabolic interpolation around the peak
        if 1 <= lag <= hi:
            y0, y1, y2 = ac[lag - 1], ac[lag], ac[lag + 1]
            d = y0 - 2 * y1 + y2
            shift = 0.5 * (y0 - y2) / d if d else 0.0
        else:
            shift = 0.0
        f0s.append(rate / (lag + shift))

    voiced = len(f0s) * hop / rate
    if not f0s:
        return None, 0.0
    return float(np.median(f0s)), voiced


def to_pcm16(x):
    """float samples in [-1, 1] -> 16-bit little-endian PCM bytes (for speech recognition)."""
    return (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def judge(data):
    """WAV bytes -> dict(verdict=female|male|unsure|silent, f0, voiced, samples, rate)."""
    x, rate = read_wav(data)
    f0, voiced = estimate_f0(x, rate)
    if f0 is None or voiced < MIN_VOICED_SEC:
        return {"verdict": "silent", "f0": f0, "voiced": voiced, "samples": x, "rate": rate}
    if f0 >= FEMALE_MIN_HZ:
        verdict = "female"
    elif f0 <= MALE_MAX_HZ:
        verdict = "male"
    else:
        verdict = "unsure"
    return {"verdict": verdict, "f0": f0, "voiced": voiced, "samples": x, "rate": rate}
