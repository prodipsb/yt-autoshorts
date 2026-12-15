"""Loads config.yaml (settings) and .env (secrets)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

DEFAULTS: dict[str, Any] = {
    "channel": {"name": "My Channel", "series_prefix": "INTERVIEW QUESTION", "language": "en"},
    "writer": {
        "provider": "ollama",
        "model": "claude-opus-5-5",
        "effort": "medium",
        "target_seconds": 45,
        "anthropic": {"model": "claude-opus-5-5", "effort": "medium"},
        "ollama": {"model": "llama3.1:latest", "base_url": "http://127.0.0.1:11434", "timeout": 900},
    },
    "tts": {
        "provider": "kokoro",
        "speed": 1.1,
        "kokoro": {"voice": "am_michael", "model_dir": "models/kokoro"},
        "edge": {"voice": "en-US-AndrewNeural", "rate": "+8%"},
        "openai": {"model": "gpt-4o-mini-tts", "voice": "onyx"},
        "elevenlabs": {"voice_id": "", "model_id": "eleven_multilingual_v2"},
    },
    "video": {"width": 1080, "height": 1920, "fps": 30, "crf": 20, "preset": "medium",
              "scene_gap": 0.15, "tail": 1.2},
    "music": {"file": "", "volume": 0.10},
    "output_dir": "output",
    "automation": {"enabled": False, "schedule_time": "09:00", "count": 1, "auto_publish": False},
    "youtube": {
        "client_secrets": "client_secret.json",
        "token_file": "youtube_token.json",
        "category_id": "28",
        "privacy": "private",
        "timezone": "UTC",
        "publish_times": ["18:00"],
        "made_for_kids": False,
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_env(path: Path) -> None:
    """Minimal .env reader (KEY=value lines). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Config(dict):
    def path(self, *keys: str) -> Path:
        v: Any = self
        for k in keys:
            v = v[k]
        p = Path(v)
        return p if p.is_absolute() else ROOT / p

    @property
    def out_dir(self) -> Path:
        d = self.path("output_dir")
        d.mkdir(parents=True, exist_ok=True)
        return d


def load(config_file: str | None = None) -> Config:
    load_env(ROOT / ".env")
    f = Path(config_file) if config_file else ROOT / "config.yaml"
    user = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
    return Config(_merge(DEFAULTS, user or {}))
