"""Pluggable text-to-speech.

Every provider turns one scene's narration into a WAV file and, when it can,
returns per-word timings so captions can follow the voice exactly. When a
provider can't give timings we estimate them from word length.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

Word = Tuple[str, float, float]  # (text, start_s, end_s)


@dataclass
class Speech:
    wav: Path
    duration: float
    words: List[Word] = field(default_factory=list)


class TTSProvider:
    name = "base"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def synthesize(self, text: str, out_wav: Path) -> Speech:  # pragma: no cover
        raise NotImplementedError

    def voices(self) -> list[str]:
        return []


# ---------------------------------------------------------------- helpers
def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def to_wav(src: Path, dst: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "48000", str(dst)],
                   check=True)


def estimate_words(text: str, duration: float, lead: float = 0.05, trail: float = 0.15) -> List[Word]:
    """Spread words over the clip, weighting by length and punctuation pauses."""
    tokens = text.split()
    if not tokens:
        return []
    weights = []
    for t in tokens:
        w = len(re.sub(r"[^\w]", "", t)) + 2.0
        if re.search(r"[.!?]$", t):
            w += 4
        elif re.search(r"[,;:]$", t):
            w += 2
        weights.append(w)
    span = max(0.1, duration - lead - trail)
    total = sum(weights)
    out, t0 = [], lead
    for tok, w in zip(tokens, weights):
        d = span * w / total
        out.append((tok, t0, t0 + d))
        t0 += d
    return out


def get_provider(cfg: dict, override: Optional[str] = None) -> TTSProvider:
    name = (override or cfg["tts"]["provider"]).lower()
    if name == "myvoice":  # the voice cloned from your own sample
        mine = cfg["tts"].get("my_voice") or {}
        if mine.get("engine") == "local":  # free, offline, from your sample
            from .clone import LocalCloneTTS
            return LocalCloneTTS(cfg)
        if not mine.get("voice_id"):
            raise RuntimeError("No cloned voice yet. Create one with 'Use my own voice' in the Generate Video dialog.")
        cfg["tts"].setdefault("elevenlabs", {})["voice_id"] = mine["voice_id"]
        name = "elevenlabs"
    if name == "kokoro":
        from .kokoro import KokoroTTS as P
    elif name == "edge":
        from .edge import EdgeTTS as P
    elif name == "openai":
        from .openai_tts import OpenAITTS as P
    elif name == "elevenlabs":
        from .elevenlabs import ElevenLabsTTS as P
    elif name == "silent":
        P = SilentTTS
    else:
        raise ValueError(f"Unknown TTS provider '{name}'. Use kokoro, edge, openai, elevenlabs or silent.")
    return P(cfg)


class SilentTTS(TTSProvider):
    """No voice: timings from reading speed. Useful for previews."""
    name = "silent"

    def synthesize(self, text: str, out_wav: Path) -> Speech:
        dur = max(1.5, len(text.split()) / 2.6)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                        "-t", f"{dur:.3f}", str(out_wav)], check=True)
        return Speech(out_wav, dur, estimate_words(text, dur))
