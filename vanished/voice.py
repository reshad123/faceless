"""Narration: one wav per sentence at audio/s{section}_{sentence:02d}.wav (what the renderer reads).

Engines
  gemini  Gemini text-to-speech, voice Charon (the default). Tries several TTS models until one works.
  edge    Microsoft Edge voices (free, no key). Used as a fallback when asked for, or when Gemini TTS is unavailable.
  draft   A synthetic tone "voice" that takes the right amount of time. Not speech: for dry runs of the video only.

Every sentence is cached by (engine, voice, style, text), so changing one line re-voices only that line,
and a run that hits a quota limit resumes where it stopped.
"""
import asyncio
import hashlib
import io
import os
import re
import threading
import time
import wave

import numpy as np
import soundfile as sf

import config
from vanished import project as P

SR = 24000
# Newest first. Preview models may disappear, so each is tried in turn; the first that answers is remembered.
GEMINI_TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview",
                     "gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]
EDGE_VOICE = "en-US-AndrewNeural"


class QuotaError(RuntimeError):
    """The TTS service says we are out of requests for now. Everything done so far is saved: run again to resume."""


# ------------------------------------------------------------------ text prep
def apply_pronounce(text: str, table: dict) -> str:
    for k in sorted(table, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(k)}\b", table[k], text)
    return text


def _speakable(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("—", ", ").replace("–", " to ")).strip()


def cache_key(engine: str, voice: str, style: str, text: str) -> str:
    return hashlib.sha1(f"{engine}|{voice}|{style}|{text}".encode()).hexdigest()[:20]


# ------------------------------------------------------------------ audio helpers
def _pcm_to_array(data: bytes, mime: str = "") -> np.ndarray:
    """Gemini returns raw 16-bit mono PCM at 24 kHz (sometimes WAV-wrapped). Returns float32 at SR."""
    if data[:4] == b"RIFF":
        a, sr = sf.read(io.BytesIO(data), dtype="float32")
        if a.ndim > 1:
            a = a.mean(1)
        if sr != SR:
            a = _resample(a, sr, SR)
        return a
    rate = SR
    m = re.search(r"rate=(\d+)", mime or "")
    if m:
        rate = int(m.group(1))
    a = np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    return _resample(a, rate, SR) if rate != SR else a


def _resample(a: np.ndarray, sr: int, to: int) -> np.ndarray:
    if sr == to or len(a) == 0:
        return a
    n = int(round(len(a) * to / sr))
    return np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)


def split_by_silence(a: np.ndarray, n: int, min_gap: float = 0.16) -> list | None:
    """Cut one recording of n spoken sentences into n pieces at the n-1 longest quiet gaps. None if it can't be done reliably."""
    if n == 1:
        return [a]
    hop = int(SR * 0.01)
    frames = len(a) // hop
    if frames < n * 20:
        return None
    rms = np.sqrt((a[: frames * hop].reshape(frames, hop) ** 2).mean(1))
    quiet = rms < max(0.004, 0.06 * np.percentile(rms, 95))
    runs, i = [], 0
    while i < frames:
        if quiet[i]:
            j = i
            while j < frames and quiet[j]:
                j += 1
            if i > 5 and j < frames - 5 and (j - i) * 0.01 >= min_gap:
                runs.append((j - i, i, j))
            i = j
        else:
            i += 1
    if len(runs) < n - 1:
        return None
    best = sorted(sorted(runs, reverse=True)[: n - 1], key=lambda r: r[1])
    cuts = [0] + [((r[1] + r[2]) // 2) * hop for r in best] + [len(a)]
    return [a[cuts[k]:cuts[k + 1]] for k in range(n)]


def _write(path: str, a: np.ndarray) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sf.write(path, np.clip(a, -1, 1), SR, subtype="PCM_16")


# ------------------------------------------------------------------ engines
_gem = {"model": None}


def _is_quota(e: Exception) -> bool:
    s = str(e).lower()
    return "429" in s or "resource_exhausted" in s or "quota" in s or "rate limit" in s


def _gemini_once(text: str, voice: str, style: str, model: str) -> np.ndarray:
    from google.genai import types
    from agents.gemini_client import _get_client
    prompt = f"{style}:\n\n{text}" if style else text
    cfg = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))))
    resp = _get_client().models.generate_content(model=model, contents=prompt, config=cfg)
    for cand in (resp.candidates or []):
        for part in (cand.content.parts or []):
            inl = getattr(part, "inline_data", None)
            if inl and inl.data:
                return _pcm_to_array(inl.data, getattr(inl, "mime_type", "") or "")
    raise RuntimeError("Gemini TTS returned no audio")


def gemini_tts(text: str, voice: str, style: str) -> np.ndarray:
    models = ([_gem["model"]] if _gem["model"] else []) + [m for m in GEMINI_TTS_MODELS if m != _gem["model"]]
    last, quota = None, None
    for model in models:
        for attempt in range(3):
            try:
                a = _gemini_once(text, voice, style, model)
                if len(a) < SR * 0.2:
                    raise RuntimeError("audio too short")
                _gem["model"] = model
                return a
            except Exception as e:
                last = e
                if _is_quota(e):
                    quota = e
                    time.sleep(2 + attempt * 6)      # per-minute limits clear quickly; per-day limits will not
                    continue
                msg = str(e).lower()
                if "404" in msg or "not found" in msg or "not supported" in msg or "invalid" in msg and "model" in msg:
                    break                            # this model is not available: try the next
                time.sleep(1.5)
        # next model
    if quota is not None:
        raise QuotaError(f"Gemini voice quota is used up for now ({str(quota)[:160]}). Everything finished so far is saved; run again later to continue.")
    raise RuntimeError(f"Gemini TTS failed on every model: {str(last)[:240]}")


def edge_tts_wav(text: str, voice: str = EDGE_VOICE) -> np.ndarray:
    import edge_tts
    import tempfile

    async def go(path):
        await edge_tts.Communicate(text, voice, rate="-4%").save(path)
    with tempfile.TemporaryDirectory() as td:
        mp3 = os.path.join(td, "x.mp3")
        asyncio.run(go(mp3))
        import subprocess
        wav = os.path.join(td, "x.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", wav], check=True)
        a, _ = sf.read(wav, dtype="float32")
        return a


def draft_wav(text: str) -> np.ndarray:
    """NOT speech. A soft pulsing tone as long as the sentence would take, so a dry-run video has the right timing."""
    n = max(4, len(text.split()))
    dur = n / P.WPS
    t = np.arange(int(dur * SR)) / SR
    syl = 0.5 + 0.5 * np.sin(2 * np.pi * 3.2 * t)
    a = 0.12 * syl * (np.sin(2 * np.pi * 150 * t) + 0.4 * np.sin(2 * np.pi * 300 * t))
    fade = np.minimum(1, np.minimum(t, dur - t) / 0.05)
    return (a * fade).astype(np.float32)


def synth(engine: str, text: str, voice: str, style: str) -> np.ndarray:
    if engine == "gemini":
        return gemini_tts(text, voice, style)
    if engine == "edge":
        return edge_tts_wav(text, voice if "Neural" in (voice or "") else EDGE_VOICE)
    if engine == "draft":
        return draft_wav(text)
    raise ValueError(f"unknown voice engine {engine}")


# ------------------------------------------------------------------ project-level
def _cache_path(p: dict, key: str) -> str:
    return P.path(p, "audio", "cache", key + ".wav")


def _link(p: dict, key: str, i: int, j: int) -> None:
    src = _cache_path(p, key)
    dst = P.path(p, "audio", f"s{i}_{j:02d}.wav")
    a, sr = sf.read(src, dtype="float32")
    sf.write(dst, a, sr, subtype="PCM_16")


def voice_section(p: dict, i: int, sentences: list, progress=print, stop: threading.Event | None = None) -> int:
    """Voice one section. Returns how many sentences were newly synthesised."""
    v = p["voice"]
    engine, voice, style = v.get("engine", "gemini"), v.get("voice", "Charon"), v.get("style", "")
    table = p.get("pronounce", {})
    texts = [_speakable(apply_pronounce(s["t"], table)) for s in sentences]
    keys = [cache_key(engine, voice, style, t) for t in texts]
    todo = [j for j, k in enumerate(keys) if not os.path.exists(_cache_path(p, k))]
    chunk = int(v.get("chunk") or 0)
    made = 0
    if engine == "gemini" and chunk > 1 and todo:
        # fewer requests: several sentences per call, cut apart at the silences. Falls back to one-by-one if the cut is unclear.
        groups = [todo[g:g + chunk] for g in range(0, len(todo), chunk)]
        singles = []
        for grp in groups:
            if stop is not None and stop.is_set():
                raise InterruptedError("Stopped")
            if len(grp) == 1 or grp != list(range(grp[0], grp[0] + len(grp))):
                singles += grp
                continue
            a = synth(engine, "\n".join(texts[j] for j in grp), voice, style)
            parts = split_by_silence(a, len(grp))
            if parts is not None:          # sanity: each piece must be about as long as its word count suggests
                words = np.array([max(1, len(texts[j].split())) for j in grp], float)
                durs = np.array([len(x) / SR for x in parts])
                rate = durs.sum() / words.sum()
                if np.any(durs < 0.45 * words * rate) or np.any(durs > 2.2 * words * rate):
                    parts = None
            if parts is None:
                singles += grp
                continue
            for j, part in zip(grp, parts):
                _write(_cache_path(p, keys[j]), part); made += 1
        todo = sorted(singles)
    for j in todo:
        if stop is not None and stop.is_set():
            raise InterruptedError("Stopped")
        _write(_cache_path(p, keys[j]), synth(engine, texts[j], voice, style)); made += 1
        if made % 5 == 0:
            progress(f"  …{made} sentences voiced in this section")
    for j, k in enumerate(keys):
        _link(p, k, i, j)
    return made


def voice_all(p: dict, progress=print, stop: threading.Event | None = None) -> dict:
    """Voice hook, every town and the outro. Resumable. Returns {seconds, per_section}."""
    secs = P.section_list(p)
    os.makedirs(P.path(p, "audio", "cache"), exist_ok=True)
    for i, s in enumerate(secs):
        if not s["sentences"]:
            raise ValueError(f"Section '{s['title']}' has no script yet.")
        progress(f"Voice {i + 1}/{len(secs)}: {s['title'].title()}…")
        voice_section(p, i, s["sentences"], progress, stop)
    info = measure(p)
    p["stage"]["voice"] = "done"
    p["audio"] = info
    P.save(p)
    return info


def measure(p: dict) -> dict:
    """Real durations from the voiced files: total video length and per section. (The renderer adds the same slot rules.)"""
    secs = P.section_list(p)
    n = len(p["towns"])
    per, total = [], 0.0
    for i, s in enumerate(secs):
        t = 0.0
        for j, sent in enumerate(s["sentences"]):
            f = P.path(p, "audio", f"s{i}_{j:02d}.wav")
            a, sr = sf.read(f, dtype="float32")
            e = np.where(np.abs(a) > 0.012)[0] if a.ndim == 1 else np.where(np.abs(a.mean(1)) > 0.012)[0]
            sp = (e[-1] - e[0] + int(0.09 * sr)) / sr if len(e) else 0.2
            pause = float(sent.get("pause", 0.6))
            if i == len(secs) - 1 and j == len(s["sentences"]) - 1:
                pause = 0.8 + 6.0
            elif i == 0 and j == len(s["sentences"]) - 1:
                pause = 0.6
            elif j == len(s["sentences"]) - 1:
                pause += 0.5
            t += sp + pause
        t += 4.5 if 1 <= i <= n else 0.0
        per.append(round(float(t), 1)); total += float(t)
    total += 9.0
    return {"seconds": round(float(total), 1), "per_section": per, "minutes": round(float(total) / 60, 2)}
