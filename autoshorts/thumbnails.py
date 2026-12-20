"""Thumbnail suggestions: two designed 1080x1920 covers built from the Short's own frame and headline."""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .render.draw import COLORS, DARK, H, W, font, pill, set_family, wrap
from .spec import ShortSpec

PALETTES = [  # (accent, deep background)
    ((255, 204, 0), (24, 18, 64)), ((52, 211, 120), (8, 38, 52)), ((255, 107, 129), (44, 14, 56)),
    ((80, 200, 255), (14, 20, 70)), ((255, 150, 60), (50, 14, 30)),
]
OPTIONS = {"bold": "Bold headline", "spotlight": "Spotlight card"}


def ensure_original(folder: Path) -> Path:
    """thumbnail.auto.jpg is the untouched video frame every suggestion is built from."""
    auto = folder / "thumbnail.auto.jpg"
    if not auto.exists() and (folder / "thumbnail.jpg").exists():
        auto.write_bytes((folder / "thumbnail.jpg").read_bytes())
    return auto


def _palette(spec: ShortSpec):
    return PALETTES[int(hashlib.md5(spec.slug().encode()).hexdigest(), 16) % len(PALETTES)]


def _fit_block(d, text: str, weight: str, max_w: int, max_h: int, start: int, min_size: int = 80):
    size = start
    while True:
        f = font(weight, size)
        lines = wrap(d, text, f, max_w)
        if (len(lines) * size * 1.08 <= max_h and all(d.textlength(l, font=f) <= max_w for l in lines)) or size <= min_size:
            return f, lines, size
        size -= 6


def _headline(spec: ShortSpec) -> str:
    return (spec.headline or spec.title).strip().upper().rstrip("?.!") 


def _cover(frame: Image.Image) -> Image.Image:
    return ImageOps.fit(frame.convert("RGB"), (W, H), Image.LANCZOS)


def _bold(spec: ShortSpec, frame: Image.Image) -> Image.Image:
    accent, deep = _palette(spec)
    bg = Image.new("RGB", (W, H), deep)
    glow = Image.new("RGB", (W, H), deep)
    g = ImageDraw.Draw(glow)
    g.ellipse((-300, 120, 760, 1180), fill=tuple((a + 2 * c) // 3 for a, c in zip(accent, deep)))
    g.ellipse((420, 980, 1500, 2060), fill=tuple((a + 3 * c) // 4 for a, c in zip(accent, deep)))
    bg = Image.blend(bg, glow.filter(ImageFilter.GaussianBlur(150)), 0.9)
    d = ImageDraw.Draw(bg)
    pill(d, W // 2, 190, (spec.series or "").upper() or "TECH SHORT", font("ExtraBold", 46), accent, DARK, pad_x=44, h=96)
    f, lines, size = _fit_block(d, _headline(spec), "Black", W - 140, 980, 230)
    y = H // 2 - (len(lines) * size * 1.08) / 2 + size * 0.54
    for i, line in enumerate(lines):
        fill = accent if i == len(lines) - 1 else (255, 255, 255)
        d.text((W // 2, y + i * size * 1.08), line, font=f, fill=fill, anchor="mm", stroke_width=max(8, size // 14), stroke_fill=(10, 10, 24))
    d.rounded_rectangle((W // 2 - 150, H - 330, W // 2 + 150, H - 316), 7, fill=accent)
    sub = (spec.title or "").strip()
    if sub and sub.upper() != _headline(spec):
        sf = font("Bold", 52)
        for j, line in enumerate(wrap(d, sub, sf, W - 200)[:2]):
            d.text((W // 2, H - 250 + j * 66), line, font=sf, fill=(235, 240, 250), anchor="mm", stroke_width=4, stroke_fill=(10, 10, 24))
    return bg


def _spotlight(spec: ShortSpec, frame: Image.Image) -> Image.Image:
    accent, deep = _palette(spec)
    bg = Image.new("RGB", (W, H), accent)
    d = ImageDraw.Draw(bg)
    for r, k in ((1500, 0.0), (1100, 0.18), (750, 0.3)):  # soft radial glow behind the card
        c = tuple(int(a + (255 - a) * k) for a in accent)
        d.ellipse((W // 2 - r, 1000 - r, W // 2 + r, 1000 + r), fill=c)
    d.rectangle((0, 0, W, 330), fill=deep)
    pill(d, W // 2, 165, (spec.series or "").upper() or "TECH SHORT", font("ExtraBold", 46), accent, DARK, pad_x=44, h=96)
    f, lines, size = _fit_block(d, _headline(spec), "Black", W - 200, 430, 170)
    cy = 330 + 80 + (len(lines) * size * 1.08) / 2
    for i, line in enumerate(lines):
        d.text((W // 2 + 6, cy + (i - (len(lines) - 1) / 2) * size * 1.08 + 8), line, font=f, fill=tuple(int(c * .45) for c in accent), anchor="mm")
        d.text((W // 2, cy + (i - (len(lines) - 1) / 2) * size * 1.08), line, font=f, fill=deep, anchor="mm")
    top = int(cy + (len(lines) * size * 1.08) / 2 + 60)
    box = (90, top, W - 90, H - 150)
    d.rounded_rectangle((box[0] + 14, box[1] + 18, box[2] + 14, box[3] + 18), 70, fill=tuple(int(c * .55) for c in accent))
    d.rounded_rectangle(box, 70, fill=deep)
    for k, (dx, dy, r) in enumerate(((0.93, 0.07, 80), (0.07, 0.93, 60))):
        x, y = box[0] + (box[2] - box[0]) * dx, box[1] + (box[3] - box[1]) * dy
        d.ellipse((x - r, y - r, x + r, y + r), outline=accent, width=14)
    vis = spec.scenes[0].visual if spec.scenes else None
    label = (vis.title if vis and vis.title else spec.title).strip()
    sub = (vis.subtitle if vis and vis.subtitle else "").strip()
    mid = (box[1] + box[3]) // 2 - 40
    lf, llines, lsize = _fit_block(d, label, "ExtraBold", box[2] - box[0] - 140, 360, 120, 60)
    for i, line in enumerate(llines):
        d.text((W // 2, mid + (i - (len(llines) - 1) / 2) * lsize * 1.1), line, font=lf, fill=(255, 255, 255), anchor="mm")
    if sub:
        sf = font("Bold", 50)
        for j, line in enumerate(wrap(d, sub, sf, box[2] - box[0] - 200)[:3]):
            d.text((W // 2, mid + len(llines) * lsize * 0.62 + 70 + j * 64), line, font=sf, fill=accent, anchor="mm")
    # play badge
    cx, cy2 = W // 2, box[3] - 50
    d.ellipse((cx - 70, cy2 - 70, cx + 70, cy2 + 70), fill=(255, 255, 255), outline=deep, width=10)
    d.polygon([(cx - 20, cy2 - 34), (cx - 20, cy2 + 34), (cx + 38, cy2)], fill=deep)
    return bg


def generate(folder: Path, font_family: str | None = None) -> dict[str, Path]:
    """Write thumbs/bold.jpg and thumbs/spotlight.jpg; returns {id: path}."""
    spec = ShortSpec.load(folder / "spec.json")
    set_family(font_family)
    original = ensure_original(folder)
    frame = Image.open(original) if original.exists() else Image.new("RGB", (W, H), _palette(spec)[1])
    out = folder / "thumbs"
    out.mkdir(exist_ok=True)
    paths = {}
    for key, fn in (("bold", _bold), ("spotlight", _spotlight)):
        p = out / f"{key}.jpg"
        fn(spec, frame).save(p, quality=92)
        paths[key] = p
    return paths
