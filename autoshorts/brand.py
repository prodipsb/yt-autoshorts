"""Channel brand kit: colours, logo and handle, applied to the video frames and the thumbnails.

The scene code imports its colours by value (`from .draw import YEL`), so `apply()` swaps the colour tuples in
every render module in place instead of asking every template to look them up again.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

from . import config as C

DEFAULTS = {"accent": "#ffcc00", "primary": "#aa78ff", "background": "#0d111c", "logo": "", "logo_position": "top-right",
            "show_logo": True, "handle": "", "thumbnails": True}
POSITIONS = ("top-right", "top-left", "bottom-right", "bottom-left")

current: dict = dict(DEFAULTS)
_state = {"bg": None, "accent": None, "primary": None}   # the tuples currently installed in the render modules


def _parse(value: str):
    v = (value or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
    except (ValueError, IndexError):
        return None


def hex_to_rgb(value: str, fallback: str) -> tuple[int, int, int]:
    """#rrggbb -> (r, g, b); anything unreadable falls back to the stock colour."""
    return _parse(value) or _parse(fallback) or (0, 0, 0)


def settings(cfg) -> dict:
    raw = (cfg.get("brand") if hasattr(cfg, "get") else None) or {}
    out = {**DEFAULTS, **{k: v for k, v in raw.items() if v is not None}}
    out["accent_rgb"] = hex_to_rgb(out["accent"], DEFAULTS["accent"])
    out["primary_rgb"] = hex_to_rgb(out["primary"], DEFAULTS["primary"])
    out["background_rgb"] = hex_to_rgb(out["background"], DEFAULTS["background"])
    if out["logo_position"] not in POSITIONS:
        out["logo_position"] = DEFAULTS["logo_position"]
    return out


def is_custom(b: dict | None = None) -> bool:
    b = b or current
    return any(str(b.get(k, "")).lower() != DEFAULTS[k] for k in ("accent", "primary", "background"))


def _swap(old, new) -> None:
    """Replace every module-level reference to the tuple `old` with `new` in the autoshorts render modules."""
    if old is new:
        return
    for name, mod in list(sys.modules.items()):
        if not name.startswith("autoshorts.") or mod is None:
            continue
        for key, val in list(vars(mod).items()):
            if val is old:
                setattr(mod, key, new)


def apply(cfg) -> dict:
    """Install this channel's colours. Safe to call repeatedly, and for any channel."""
    from .render import draw
    global current
    current = settings(cfg)
    if _state["bg"] is None:   # remember the stock objects the first time, so we can always swap from what is installed
        _state.update(bg=draw.BG, accent=draw.YEL, primary=draw.PURP)
    bg, accent, primary = current["background_rgb"], current["accent_rgb"], current["primary_rgb"]
    if bg != _state["bg"]:
        new_bg = tuple(bg)
        _swap(_state["bg"], new_bg)
        draw.BG = new_bg
        # panel and grid keep the same offsets from the background as the stock theme
        for name, add in (("PANEL", (14, 16, 22)), ("GRID", (5, 6, 8))):
            old = getattr(draw, name)
            new = tuple(min(255, c + a) for c, a in zip(new_bg, add))
            _swap(old, new)
            setattr(draw, name, new)
        _state["bg"] = new_bg
        draw.background.cache_clear()
    if accent != _state["accent"]:
        new = tuple(accent)
        _swap(_state["accent"], new)
        draw.COLORS["yellow"] = new
        draw.YEL = new
        _state["accent"] = new
    if primary != _state["primary"]:
        new = tuple(primary)
        _swap(_state["primary"], new)
        draw.COLORS["purple"] = new
        draw.PURP = new
        _state["primary"] = new
    return current


# ------------------------------------------------------------------ logo / handle overlay
_logo_cache: dict = {}


def logo_path() -> Path | None:
    p = (current.get("logo") or "").strip()
    if not p:
        return None
    path = Path(p) if Path(p).is_absolute() else C.ROOT / p
    return path if path.is_file() else None


def load_logo(max_h: int) -> Image.Image | None:
    path = logo_path()
    if path is None:
        return None
    key = (str(path), path.stat().st_mtime, max_h)
    if key not in _logo_cache:
        im = Image.open(path).convert("RGBA")
        scale = max_h / im.height
        _logo_cache.clear()
        _logo_cache[key] = im.resize((max(1, int(im.width * scale)), max_h), Image.LANCZOS)
    return _logo_cache[key]


def stamp(im: Image.Image, margin: int, max_h: int, opacity: float = 0.9, bottom_safe: int = 0) -> None:
    """Draw the logo (or, with no logo, the @handle) in the chosen corner of a frame, in place."""
    if not current.get("show_logo", True):
        return
    logo = load_logo(max_h)
    handle = (current.get("handle") or "").strip()
    if logo is None and not handle:
        return
    from PIL import ImageDraw
    from .render.draw import font
    W, H = im.size
    pos = current.get("logo_position", "top-right")
    if logo is not None:
        w, h = logo.size
    else:
        f = font("Bold", max(22, max_h // 2))
        w, h = int(ImageDraw.Draw(im).textlength(handle, font=f)), int(max_h * 0.6)
    x = margin if pos.endswith("left") else W - margin - w
    y = margin if pos.startswith("top") else H - margin - h - bottom_safe
    if logo is not None:
        tile = logo if opacity >= 1 else _fade(logo, opacity)
        im.paste(tile, (x, y), tile)
    else:
        d = ImageDraw.Draw(im)
        d.text((x, y), handle, font=f, fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0))


def _fade(logo: Image.Image, opacity: float) -> Image.Image:
    a = logo.getchannel("A").point(lambda v: int(v * opacity))
    out = logo.copy()
    out.putalpha(a)
    return out
