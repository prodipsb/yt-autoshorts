"""Loads config.yaml (settings) and .env (secrets)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

DEFAULTS: dict[str, Any] = {
    "active_channel_id": "default",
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
    "video": {"aspect": "9:16", "width": 1080, "height": 1920, "fps": 30, "crf": 20, "preset": "medium",
              "scene_gap": 0.15, "tail": 1.2},
    "music": {"file": "", "volume": 0.10},
    "output_dir": "output",
    "checks": {"fact_check": "block", "hook": "suggest"},
    "brand": {},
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


def channels_path() -> Path:
    return ROOT / "channels.yaml"


def load_channel_registry() -> dict:
    path = channels_path()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    if isinstance(data, dict) and data.get("channels"):
        return data

    base = load()
    youtube = base["youtube"]
    default_id = "default"
    profile = {
        "id": default_id,
        "name": base["channel"].get("name", "My Channel"),
        "gmail": "",
        "youtube_channel_id": youtube.get("channel_id", ""),
        "youtube_channel_name": youtube.get("channel_name", ""),
        "client_secrets": youtube.get("client_secrets", "client_secret.json"),
        "token_file": youtube.get("token_file", "youtube_token.json"),
        "output_dir": base.get("output_dir", "output"),
        "topics_file": "topics.yaml",
        "settings": dict(base),
    }
    data = {"active_channel_id": default_id, "channels": [profile]}
    save_channel_registry(data)
    return data


def save_channel_registry(data: dict) -> dict:
    channels_path().write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return data


def load_for_channel(channel_id: str | None = None, config_file: str | None = None) -> Config:
    base = load(config_file)
    registry = load_channel_registry()
    active_id = channel_id or registry.get("active_channel_id", "default")
    profiles = registry.get("channels", [])
    profile = next((item for item in profiles if item.get("id") == active_id), None)
    if not profile:
        profile = profiles[0] if profiles else None
    if not profile:
        return base

    settings = _merge(base, profile.get("settings", {}))
    settings["active_channel_id"] = profile["id"]
    settings["output_dir"] = profile.get("output_dir", settings.get("output_dir", "output"))
    settings["topics_file"] = profile.get("topics_file", "topics.yaml")
    settings["youtube"] = _merge(settings["youtube"], {
        "channel_name": profile.get("youtube_channel_name", settings["youtube"].get("channel_name", "")),
        "channel_id": profile.get("youtube_channel_id", settings["youtube"].get("channel_id", "")),
        "client_secrets": profile.get("client_secrets", settings["youtube"].get("client_secrets", "client_secret.json")),
        "token_file": profile.get("token_file", settings["youtube"].get("token_file", "youtube_token.json")),
    })
    settings["channel"] = _merge(settings["channel"], {"name": profile.get("name", settings["channel"].get("name", "My Channel"))})
    return Config(settings)


def load(config_file: str | None = None) -> Config:
    load_env(ROOT / ".env")
    f = Path(config_file) if config_file else ROOT / "config.yaml"
    user = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
    return Config(_merge(DEFAULTS, user or {}))
