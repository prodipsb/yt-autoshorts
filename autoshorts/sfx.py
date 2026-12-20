"""Sound effects: a soft pop on every scene change and a chime on the last scene (CC0 files in assets/sfx)."""
from __future__ import annotations

import subprocess

import numpy as np

from .config import ASSETS

SR = 48000
DEFAULTS = {"enabled": True, "volume": 0.3,
            "transition": ["a-slide-pop-sound.mp3", "bubbles-pop.ogg", "pleasing-bell-sound-effect.ogg"],
            "finish": "completion-sound.mp3"}
_cache: dict = {}


def _load(name: str, max_s: float = 2.5):
    if name in _cache:
        return _cache[name]
    p = ASSETS / "sfx" / name
    if not p.is_file():
        _cache[name] = None
        return None
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(p), "-t", str(max_s), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.float32).copy()
    if len(a):
        a /= max(1e-6, np.abs(a).max())          # same loudness for every effect
        n = min(len(a), int(0.05 * SR))
        a[-n:] *= np.linspace(1, 0, n)            # no click at the end
    _cache[name] = a
    return a


def mix_into(track: np.ndarray, starts: list[float], cfg: dict) -> None:
    sc = {**DEFAULTS, **(cfg.get("sfx") or {})}
    if not sc["enabled"] or not starts:
        return
    vol = float(sc["volume"])
    for i, t in enumerate(starts):
        last = i == len(starts) - 1 and len(starts) > 1
        if i == 0 and not last:
            continue  # the hook starts clean
        names = [sc["finish"]] if last else list(sc["transition"])
        a = _load(names[i % len(names)])
        if a is None:
            continue
        i0 = max(0, int(t * SR) - int(0.03 * SR))
        seg = a[: max(0, len(track) - i0)]
        track[i0:i0 + len(seg)] += seg * vol
