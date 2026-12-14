"""Kokoro: free, offline, natural-sounding neural TTS (Apache-2.0).

Runs on a normal CPU. Model files (~120 MB) are downloaded once by
`python -m autoshorts setup-voice`.
"""
from __future__ import annotations

from pathlib import Path

from . import Speech, TTSProvider, estimate_words

MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx"
VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"


def model_paths(cfg: dict) -> tuple[Path, Path]:
    from ..config import ROOT
    d = Path(cfg["tts"]["kokoro"]["model_dir"])
    d = d if d.is_absolute() else ROOT / d
    return d / "kokoro.onnx", d / "voices.bin"


def download_models(cfg: dict) -> None:
    import requests
    for url, dst in zip((MODEL_URL, VOICES_URL), model_paths(cfg)):
        if dst.exists():
            print(f"  already have {dst.name}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        print(f"  downloading {dst.name} ...")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            tmp = dst.with_suffix(".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            tmp.rename(dst)


class KokoroTTS(TTSProvider):
    name = "kokoro"
    _engine = None

    def _load(self):
        if KokoroTTS._engine is None:
            from kokoro_onnx import Kokoro
            model, voices = model_paths(self.cfg)
            if not model.exists():
                raise RuntimeError("Kokoro model missing. Run:  python -m autoshorts setup-voice")
            KokoroTTS._engine = Kokoro(str(model), str(voices))
        return KokoroTTS._engine

    def synthesize(self, text: str, out_wav: Path) -> Speech:
        import soundfile as sf
        k = self._load()
        kc = self.cfg["tts"]["kokoro"]
        samples, sr = k.create(text, voice=kc["voice"], speed=float(self.cfg["tts"]["speed"]), lang="en-us")
        sf.write(str(out_wav), samples, sr)
        dur = len(samples) / sr
        return Speech(out_wav, dur, estimate_words(text, dur, lead=0.08, trail=0.2))

    def voices(self) -> list[str]:
        return sorted(self._load().get_voices())
