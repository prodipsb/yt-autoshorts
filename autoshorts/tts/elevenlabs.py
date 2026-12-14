"""ElevenLabs (paid, most human-like). Needs ELEVENLABS_API_KEY in .env.

Uses the /with-timestamps endpoint so captions match the voice exactly.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

import requests

from . import Speech, TTSProvider, estimate_words, probe_duration, to_wav

API = "https://api.elevenlabs.io/v1"


class ElevenLabsTTS(TTSProvider):
    name = "elevenlabs"

    def _key(self) -> str:
        key = os.environ.get("ELEVENLABS_API_KEY")
        if not key:
            raise RuntimeError("Set ELEVENLABS_API_KEY in .env to use the elevenlabs voice.")
        return key

    def synthesize(self, text: str, out_wav: Path) -> Speech:
        ec = self.cfg["tts"]["elevenlabs"]
        if not ec.get("voice_id"):
            raise RuntimeError("Set tts.elevenlabs.voice_id in config.yaml (see: python -m autoshorts voices).")
        r = requests.post(
            f"{API}/text-to-speech/{ec['voice_id']}/with-timestamps",
            headers={"xi-api-key": self._key()},
            json={"text": text, "model_id": ec["model_id"],
                  "voice_settings": {"stability": 0.45, "similarity_boost": 0.8,
                                     "speed": float(self.cfg["tts"]["speed"])}},
            timeout=120)
        r.raise_for_status()
        data = r.json()
        mp3 = out_wav.with_suffix(".mp3")
        mp3.write_bytes(base64.b64decode(data["audio_base64"]))
        to_wav(mp3, out_wav)
        mp3.unlink(missing_ok=True)
        dur = probe_duration(out_wav)
        words = _words_from_chars(data.get("alignment") or {})
        tokens = text.split()
        if len(words) == len(tokens):
            words = [(tok, s, e) for tok, (_, s, e) in zip(tokens, words)]
        else:
            words = estimate_words(text, dur)
        return Speech(out_wav, dur, words)

    def voices(self) -> list[str]:
        r = requests.get(f"{API}/voices", headers={"xi-api-key": self._key()}, timeout=30)
        r.raise_for_status()
        return [f"{v['voice_id']}  {v['name']}" for v in r.json()["voices"]]


def _words_from_chars(al: dict):
    chars = al.get("characters") or []
    st = al.get("character_start_times_seconds") or []
    en = al.get("character_end_times_seconds") or []
    words, cur, s0, e0 = [], "", None, None
    for c, s, e in zip(chars, st, en):
        if c.isspace():
            if cur:
                words.append((cur, s0, e0))
            cur, s0 = "", None
            continue
        if s0 is None:
            s0 = s
        cur += c
        e0 = e
    if cur:
        words.append((cur, s0, e0))
    return words
