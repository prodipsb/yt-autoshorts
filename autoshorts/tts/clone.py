"""Free, offline voice cloning from your own sample (Chatterbox, MIT licence).

It runs in its own environment (.venv-clone) so its heavy libraries never touch the Studio's. One worker
process is kept alive for the whole render, so the model is loaded once, not for every scene.
"""
from __future__ import annotations

import atexit
import json
import subprocess
import sys
from pathlib import Path

from . import Speech, TTSProvider, estimate_words, probe_duration, to_wav

ROOT = Path(__file__).resolve().parents[2]
CLONE_PY = ROOT / ".venv-clone" / "bin" / "python"
WORKER = Path(__file__).with_name("_clone_worker.py")
SAMPLE_DIR = ROOT / ".voice-clone"


def available() -> bool:
    return CLONE_PY.is_file()


class LocalCloneTTS(TTSProvider):
    name = "your cloned voice"
    _proc: subprocess.Popen | None = None
    _ref: str | None = None

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        mine = cfg["tts"].get("my_voice") or {}
        self.reference = mine.get("sample")
        if not available():
            raise RuntimeError("Local voice cloning is not installed. See 'Use my own voice' in the Generate Video dialog.")
        if not self.reference or not Path(self.reference).is_file():
            raise RuntimeError("Your voice sample is missing. Upload it again in 'Use my own voice'.")

    def _worker(self) -> subprocess.Popen:
        cls = LocalCloneTTS
        if cls._proc and cls._proc.poll() is None and cls._ref == self.reference:
            return cls._proc
        if cls._proc and cls._proc.poll() is None:
            cls._proc.kill()
        cls._proc = subprocess.Popen([str(CLONE_PY), str(WORKER), self.reference], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        cls._ref = self.reference
        atexit.register(lambda p=cls._proc: p.poll() is None and p.kill())
        for line in cls._proc.stdout:  # waits while the model loads; libraries may print noise first
            if '"ready"' in line:
                break
        else:
            raise RuntimeError("The voice cloning engine failed to start. Reinstall it (see the Studio notes).")
        return cls._proc

    def synthesize(self, text: str, out_wav: Path) -> Speech:
        proc = self._worker()
        raw = out_wav.with_suffix(".clone.wav")
        proc.stdin.write(json.dumps({"text": text, "out": str(raw)}) + "\n")
        proc.stdin.flush()
        reply = {"error": "the cloning engine stopped"}
        for line in proc.stdout:
            if line.startswith("{"):
                reply = json.loads(line)
                break
        if not reply.get("ok"):
            raise RuntimeError(f"Voice cloning failed: {reply.get('error')}")
        to_wav(raw, out_wav)
        raw.unlink(missing_ok=True)
        dur = probe_duration(out_wav)
        return Speech(out_wav, dur, estimate_words(text, dur))
