"""OpenAI text-to-speech (paid). Needs OPENAI_API_KEY in .env."""
from __future__ import annotations

import os
from pathlib import Path

import requests

from . import Speech, TTSProvider, estimate_words, probe_duration, to_wav


class OpenAITTS(TTSProvider):
    name = "openai"

    def synthesize(self, text: str, out_wav: Path) -> Speech:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("Set OPENAI_API_KEY in .env to use the openai voice.")
        oc = self.cfg["tts"]["openai"]
        r = requests.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": oc["model"], "voice": oc["voice"], "input": text, "response_format": "wav",
                  "speed": float(self.cfg["tts"]["speed"])},
            timeout=120)
        r.raise_for_status()
        raw = out_wav.with_suffix(".raw.wav")
        raw.write_bytes(r.content)
        to_wav(raw, out_wav)
        raw.unlink(missing_ok=True)
        dur = probe_duration(out_wav)
        return Speech(out_wav, dur, estimate_words(text, dur))

    def voices(self) -> list[str]:
        return ["alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer"]
