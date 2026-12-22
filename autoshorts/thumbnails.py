"""Thumbnail suggestions, drawn natively for the video's shape (9:16 tall, 1:1 square, 16:9 wide).

The thumbnail you pick is uploaded to YouTube exactly as it is, in the ratio you chose for the video.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .render.draw import DARK, font, pill, set_family, wrap
from .spec import ShortSpec

SIZES = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1280, 720)}
PALETTES = [  # (accent, deep background)
    ((255, 204, 0), (24, 18, 64)), ((52, 211, 120), (8, 38, 52)), ((255, 107, 129), (44, 14, 56)),
    ((80, 200, 255), (14, 20, 70)), ((255, 150, 60), (50, 14, 30)),
]
OPTIONS = {"bold": "Bold headline", "spotlight": "Spotlight card"}


def ensure_original(folder: Path) -> Path:
    """thumbnail.auto.jpg is the untouched video frame."""
    auto = folder / "thumbnail.auto.jpg"
    if not auto.exists() and (folder / "thumbnail.jpg").exists():
        auto.write_bytes((folder / "thumbnail.jpg").read_bytes())
    return auto


def _palette(spec: ShortSpec):
    return PALETTES[int(hashlib.md5(spec.slug().encode()).hexdigest(), 16) % len(PALETTES)]


def _fit_block(d, text: str, weight: str, max_w: int, max_h: int, start: int, min_size: int = 40):
    size = start
    while True:
        f = font(weight, size)
        lines = wrap(d, text, f, max_w)
        if (len(lines) * size * 1.08 <= max_h and all(d.textlength(l, font=f) <= max_w for l in lines)) or size <= min_size:
            return f, lines, size
        size -= 4


def _headline(spec: ShortSpec) -> str:
    return (spec.headline or spec.title).strip().upper().rstrip("?.!")


def fit_aspect(img: Image.Image, aspect: str) -> Image.Image:
    """Place a picture in a 1:1 or 16:9 frame: the picture at full height, the sides a blurred copy (same look as the video)."""
    sizes = {"1:1": (1080, 1080), "16:9": (1920, 1080)}
    if aspect not in sizes:
        return img
    return _contain_blur(img, sizes[aspect])


def _contain_blur(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    w, h = size
    bg = ImageOps.fit(img.convert("RGB"), (w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(30))
    bg = Image.blend(bg, Image.new("RGB", (w, h), (0, 0, 0)), 0.15)
    scale = min(w / img.width, h / img.height)
    fg = img.convert("RGB").resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return bg


# ------------------------------------------------------------------ designs
def _bold(spec: ShortSpec, size: tuple[int, int]) -> Image.Image:
    W, H = size
    s = min(W, H) / 1080
    accent, deep = _palette(spec)
    glow = Image.new("RGB", (W, H), deep)
    g = ImageDraw.Draw(glow)
    mix = lambda k: tuple((a + k * c) // (1 + k) for a, c in zip(accent, deep))
    g.ellipse((-0.28 * W, 0.06 * H, 0.70 * W, 0.62 * H), fill=mix(2))
    g.ellipse((0.40 * W, 0.50 * H, 1.40 * W, 1.10 * H), fill=mix(3))
    bg = Image.blend(Image.new("RGB", (W, H), deep), glow.filter(ImageFilter.GaussianBlur(int(150 * s))), 0.9)
    d = ImageDraw.Draw(bg)
    wide = W > H * 1.3
    pill(d, W // 2, int(0.1 * H), (spec.series or "").upper() or "TECH SHORT", font("ExtraBold", int(46 * s)), accent, DARK,
         pad_x=int(44 * s), h=int(96 * s))
    f, lines, fs = _fit_block(d, _headline(spec), "Black", W - int(140 * s), int(0.5 * H), int(0.3 * min(W, H)))
    y = H * 0.5 - (len(lines) * fs * 1.08) / 2 + fs * 0.54
    for i, line in enumerate(lines):
        fill = accent if i == len(lines) - 1 else (255, 255, 255)
        d.text((W // 2, y + i * fs * 1.08), line, font=f, fill=fill, anchor="mm", stroke_width=max(6, fs // 14), stroke_fill=(10, 10, 24))
    d.rounded_rectangle((W // 2 - int(150 * s), int(0.835 * H), W // 2 + int(150 * s), int(0.835 * H) + max(8, int(14 * s))), 7, fill=accent)
    sub = (spec.title or "").strip()
    if sub and sub.upper() != _headline(spec):
        sf = font("Bold", int(52 * s))
        for j, line in enumerate(wrap(d, sub, sf, W - int(200 * s))[: 1 if wide else 2]):
            d.text((W // 2, int(0.885 * H) + j * int(66 * s)), line, font=sf, fill=(235, 240, 250), anchor="mm", stroke_width=4, stroke_fill=(10, 10, 24))
    return bg


def _card(d, spec: ShortSpec, box, accent, deep, s: float):
    """Dark title card with the first scene's title and subtitle, and a play badge."""
    x0, y0, x1, y1 = (int(v) for v in box)
    off = max(8, int(14 * s))
    d.rounded_rectangle((x0 + off, y0 + off, x1 + off, y1 + off), int(70 * s), fill=tuple(int(c * .55) for c in accent))
    d.rounded_rectangle((x0, y0, x1, y1), int(70 * s), fill=deep)
    k = min(1.0, (y1 - y0) / 800)  # shorter cards get smaller decorations so nothing collides with the text
    r1, r2 = int(80 * s * k), int(60 * s * k)
    for (fx, fy), r in (((0.93, 0.07), r1), ((0.07, 0.93), r2)):
        x, y = x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy
        d.ellipse((x - r, y - r, x + r, y + r), outline=accent, width=max(6, int(14 * s)))
    vis = spec.scenes[0].visual if spec.scenes else None
    label = (vis.title if vis and vis.title else spec.title).strip()
    sub = (vis.subtitle if vis and vis.subtitle else "").strip()
    mid_y = (y0 + y1) // 2 - int((0.04 + 0.08 * (1 - k)) * (y1 - y0))
    cx = (x0 + x1) // 2
    lf, ll, ls = _fit_block(d, label, "ExtraBold", x1 - x0 - int(140 * s), int(0.38 * (y1 - y0)), int(120 * s), 36)
    for i, line in enumerate(ll):
        d.text((cx, mid_y + (i - (len(ll) - 1) / 2) * ls * 1.1), line, font=lf, fill=(255, 255, 255), anchor="mm")
    if sub:
        sf = font("Bold", int(50 * s))
        for j, line in enumerate(wrap(d, sub, sf, x1 - x0 - int(200 * s))[:3]):
            d.text((cx, mid_y + len(ll) * ls * 0.62 + int(70 * s) + j * int(64 * s)), line, font=sf, fill=accent, anchor="mm")
    pr = int(70 * s * (0.75 + 0.25 * k))
    by = y1 - int(30 * s * k) - (pr // 2 if k < 1 else int(20 * s))
    kk = s * (0.75 + 0.25 * k)
    d.ellipse((cx - pr, by - pr, cx + pr, by + pr), fill=(255, 255, 255), outline=deep, width=max(5, int(10 * s)))
    d.polygon([(cx - 20 * kk, by - 34 * kk), (cx - 20 * kk, by + 34 * kk), (cx + 38 * kk, by)], fill=deep)


def _spotlight(spec: ShortSpec, size: tuple[int, int]) -> Image.Image:
    W, H = size
    s = min(W, H) / 1080
    accent, deep = _palette(spec)
    bg = Image.new("RGB", (W, H), accent)
    d = ImageDraw.Draw(bg)
    cy0 = int(0.52 * H)
    for r, k in ((1.4, 0.0), (1.0, 0.18), (0.7, 0.3)):  # soft glow behind the card
        c = tuple(int(a + (255 - a) * k) for a in accent)
        rr = int(r * max(W, H) * (0.8 if W > H else 1.0))
        d.ellipse((W // 2 - rr, cy0 - rr, W // 2 + rr, cy0 + rr), fill=c)
    series = (spec.series or "").upper() or "TECH SHORT"
    sf = font("ExtraBold", int(46 * s))
    shadow = tuple(int(c * .45) for c in accent)

    def headline(cx, top, max_w, max_h, start):
        f, lines, fs = _fit_block(d, _headline(spec), "Black", max_w, max_h, start)
        cy = top + (len(lines) * fs * 1.08) / 2
        for i, line in enumerate(lines):
            yy = cy + (i - (len(lines) - 1) / 2) * fs * 1.08
            d.text((cx + 6 * s, yy + 8 * s), line, font=f, fill=shadow, anchor="mm")
            d.text((cx, yy), line, font=f, fill=deep, anchor="mm")
        return top + len(lines) * fs * 1.08

    if W > H * 1.3:  # wide: headline on the left, card on the right
        pill(d, int(0.29 * W), int(0.13 * H), series, sf, deep, accent, pad_x=int(40 * s), h=int(90 * s))
        headline(int(0.29 * W), 0.24 * H, int(0.5 * W), int(0.6 * H), int(190 * s))
        _card(d, spec, (0.6 * W, 0.08 * H, 0.96 * W, 0.92 * H), accent, deep, s * 0.8)
    else:
        d.rectangle((0, 0, W, int(0.172 * H)), fill=deep)
        pill(d, W // 2, int(0.086 * H), series, sf, accent, DARK, pad_x=int(44 * s), h=int(96 * s))
        bottom = headline(W // 2, int(0.172 * H) + int(0.04 * H), W - int(200 * s), int(0.224 * H), int(170 * s))
        _card(d, spec, (0.083 * W, bottom + 0.03 * H, W - 0.083 * W, H - 0.078 * H), accent, deep, s)
    return bg


DESIGNS = {"bold": _bold, "spotlight": _spotlight}


def generate(folder: Path, font_family: str | None = None) -> dict[str, Path]:
    """Write thumbs/<id>.jpg for each design, drawn for the video ratio."""
    from .pipeline import read_status
    spec = ShortSpec.load(folder / "spec.json")
    set_family(font_family)
    ensure_original(folder)
    aspect = read_status(folder).get("aspect", "9:16")
    size = SIZES.get(aspect, SIZES["9:16"])
    out = folder / "thumbs"
    out.mkdir(exist_ok=True)
    paths = {}
    for key, fn in DESIGNS.items():
        p = out / f"{key}.jpg"
        fn(spec, size).save(p, quality=92)
        paths[key] = p
    return paths
