"""Fit one full voice recording to the scenes of a Short.

The recording is a single file, so we have to find where each scene's narration
starts in it. Best method first:

1. speech recognition (faster-whisper, free, runs on the CPU): gives every
   spoken word with a time, which is matched to the narration text;
2. pauses: silence detection, scene starts are snapped to the nearest pause;
3. word counts: spread the scenes by how many words they have (rough).
"""
from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path
from typing import Callable

_MODEL = {}


def _norm(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("*", ""))


def transcribe(wav: Path, model_name: str = "base") -> list[tuple[str, float, float]] | None:
    """Words with times from the recording, or None when faster-whisper is not installed or fails."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    try:
        model = _MODEL.get(model_name) or _MODEL.setdefault(model_name, WhisperModel(model_name, device="cpu", compute_type="int8"))
        segments, _ = model.transcribe(str(wav), word_timestamps=True, vad_filter=True, beam_size=1)
        words = [(w.word, float(w.start), float(w.end)) for seg in segments for w in (seg.words or [])]
        return words or None
    except Exception:
        return None


def silences(wav: Path, noise_db: int = -32, min_len: float = 0.18) -> list[tuple[float, float]]:
    out = subprocess.run(["ffmpeg", "-i", str(wav), "-af", f"silencedetect=n={noise_db}dB:d={min_len}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
    return list(zip(starts, ends))


def _from_words(spoken, narrations: list[str], total: float) -> list[float] | None:
    """Scene start times from recognised words, by matching them against the narration text."""
    nar_tokens: list[str] = []
    first_idx: list[int] = []
    for text in narrations:
        first_idx.append(len(nar_tokens))
        nar_tokens += _norm(text)
    heard = [(_norm(w)[0] if _norm(w) else "", s, e) for w, s, e in spoken]
    heard = [h for h in heard if h[0]]
    if len(heard) < max(3, len(nar_tokens) // 4) or not nar_tokens:
        return None
    sm = difflib.SequenceMatcher(None, nar_tokens, [h[0] for h in heard], autojunk=False)
    anchor: dict[int, float] = {}
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            anchor[blk.a + k] = heard[blk.b + k][1]
    if len(anchor) < len(nar_tokens) * 0.4:
        return None
    keys = sorted(anchor)

    def time_at(i: int) -> float:
        if i in anchor:
            return anchor[i]
        before = [k for k in keys if k < i]
        after = [k for k in keys if k > i]
        if before and after:
            a, b = before[-1], after[0]
            return anchor[a] + (anchor[b] - anchor[a]) * (i - a) / (b - a)
        if before:
            return min(total, anchor[before[-1]] + 0.35 * (i - before[-1]))
        return max(0.0, anchor[after[0]] - 0.35 * (after[0] - i))

    starts = [time_at(i) if i < len(nar_tokens) else total for i in first_idx]
    starts[0] = 0.0
    return starts


def _from_pauses(wav: Path, narrations: list[str], total: float) -> list[float]:
    weights = [max(1, len(_norm(t))) for t in narrations]
    whole = sum(weights)
    guess, acc = [], 0.0
    for w in weights:
        guess.append(total * acc / whole)
        acc += w
    guess[0] = 0.0
    pauses = [(a + b) / 2 for a, b in silences(wav) if 0.3 < (a + b) / 2 < total - 0.3]
    slack = 0.4 * total / len(narrations)
    starts = [0.0]
    for g in guess[1:]:
        near = [p for p in pauses if abs(p - g) <= slack and p > starts[-1] + 0.5]
        starts.append(min(near, key=lambda p: abs(p - g)) if near else max(g, starts[-1] + 0.5))
    return starts


def scene_durations(wav: Path, total: float, narrations: list[str], log: Callable[[str], None] = print) -> list[float]:
    """How long each scene should stay on screen so it matches the recording (they add up to `total`)."""
    n = len(narrations)
    if n == 1:
        return [total]
    starts = None
    spoken = transcribe(wav)
    if spoken:
        starts = _from_words(spoken, narrations, total)
        if starts:
            log("  voice sync: matched your words to the scenes")
    if not starts:
        starts = _from_pauses(wav, narrations, total)
        log("  voice sync: used pauses in the recording (install faster-whisper for exact matching)")
    # keep every scene visible long enough and in order
    for i in range(1, n):
        starts[i] = max(starts[i], starts[i - 1] + 0.8)
        starts[i] = min(starts[i], total - 0.8 * (n - i))
    bounds = starts + [total]
    return [round(bounds[i + 1] - bounds[i], 3) for i in range(n)]
