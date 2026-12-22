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
OPTIONS = {"bold": "Bold headline", "spotlight": "Spotlight card", "contrast": "High contrast", "split": "Split headline"}


def ensure_original(folder: Path) -> Path:
    """thumbnail.auto.jpg is the untouched video frame."""
    auto = folder / "thumbnail.auto.jpg"
    if not auto.exists() and (folder / "thumbnail.jpg").exists():
        auto.write_bytes((folder / "thumbnail.jpg").read_bytes())
    return auto


def _palette(spec: ShortSpec):
    from . import brand
    b = brand.current
    if b.get("thumbnails", True) and brand.is_custom(b):      # a branded channel keeps one recognisable colour scheme
        accent, bg, pri = b["accent_rgb"], b["background_rgb"], b["primary_rgb"]
        return accent, tuple(int(x * 0.65 + y * 0.35) for x, y in zip(bg, pri))
    return PALETTES[int(hashlib.md5(spec.slug().encode()).hexdigest(), 16) % len(PALETTES)]


def _fit_block(d, text: str, weight: str, max_w: int, max_h: int, start: int, min_size: int = 40):
    size = start
    while True:
        f = font(weight, size)
        lines = wrap(d, text, f, max_w)
        if (len(lines) * size * 1.08 <= max_h and all(d.textlength(l, font=f) <= max_w for l in lines)) or size <= min_size:
            return f, lines, size
        size -= 4


def _clean(text: str) -> str:
    """Emoji and symbols are not in the thumbnail fonts and would draw as empty boxes."""
    return "".join(c for c in (text or "") if ord(c) < 0x2000 or c in "\u2018\u2019\u201c\u201d\u2013\u2014\u2026").strip()


def _headline(spec: ShortSpec) -> str:
    return _clean(spec.headline or spec.title).upper().rstrip("?.!")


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
    sub = _clean(spec.title)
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
    label = _clean(vis.title if vis and vis.title else spec.title)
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


def _short_headline(spec: ShortSpec, limit: int = 4) -> str:
    words = _headline(spec).split()
    return " ".join(words[:limit])


def _contrast(spec: ShortSpec, size: tuple[int, int]) -> Image.Image:
    """Solid brand colour, one huge dark headline of at most four words: the pattern that reads best at small sizes."""
    W, H = size
    s = min(W, H) / 1080
    accent, deep = _palette(spec)
    bg = Image.new("RGB", (W, H), accent)
    d = ImageDraw.Draw(bg)
    lighter = tuple(int(c + (255 - c) * 0.22) for c in accent)
    d.ellipse((-0.3 * W, -0.35 * H, 0.75 * W, 0.55 * H), fill=lighter)
    pill(d, W // 2, int(0.1 * H), (spec.series or "").upper() or "TECH SHORT", font("ExtraBold", int(46 * s)), deep, accent,
         pad_x=int(44 * s), h=int(96 * s))
    f, lines, fs = _fit_block(d, _short_headline(spec), "Black", W - int(120 * s), int(0.62 * H), int(0.4 * min(W, H)))
    y = H * 0.52 - (len(lines) * fs * 1.06) / 2 + fs * 0.53
    shadow = tuple(int(c + (255 - c) * 0.55) for c in accent)
    for i, line in enumerate(lines):
        d.text((W // 2 + 7 * s, y + i * fs * 1.06 + 9 * s), line, font=f, fill=shadow, anchor="mm")
        d.text((W // 2, y + i * fs * 1.06), line, font=f, fill=deep, anchor="mm")
    return bg


def _split(spec: ShortSpec, size: tuple[int, int]) -> Image.Image:
    """Two-tone: the first half of the headline in white on the dark band, the punchline dark on the brand colour."""
    W, H = size
    s = min(W, H) / 1080
    accent, deep = _palette(spec)
    bg = Image.new("RGB", (W, H), deep)
    d = ImageDraw.Draw(bg)
    wide = W > H * 1.3
    if wide:
        d.polygon([(0.46 * W, 0), (W, 0), (W, H), (0.54 * W, H)], fill=accent)
    else:
        d.polygon([(0, 0.56 * H), (W, 0.44 * H), (W, H), (0, H)], fill=accent)
    words = _headline(spec).split()
    k = max(1, len(words) // 2) if len(words) > 1 else 1
    first, second = " ".join(words[:k]), " ".join(words[k:])
    pill(d, W // 2, int(0.08 * H), (spec.series or "").upper() or "TECH SHORT", font("ExtraBold", int(40 * s)), accent, DARK,
         pad_x=int(40 * s), h=int(84 * s))

    def fit(text, box):
        x0, y0, x1, y1 = box
        return _fit_block(d, text, "Black", int((x1 - x0) * 0.9), int((y1 - y0) * 0.9), int(0.3 * min(W, H)))

    def block(text, box, fill, size):
        x0, y0, x1, y1 = box
        if not text:
            return
        f = font("Black", size)
        lines = wrap(d, text, f, int((x1 - x0) * 0.9))
        cy = (y0 + y1) / 2 - (len(lines) - 1) * size * 1.06 / 2
        for i, line in enumerate(lines):
            d.text(((x0 + x1) / 2, cy + i * size * 1.06), line, font=f, fill=fill, anchor="mm",
                   stroke_width=max(4, size // 18), stroke_fill=(10, 10, 24) if fill == (255, 255, 255) else deep)

    top_box, low_box = ((0.03 * W, 0.18 * H, 0.46 * W, 0.92 * H), (0.56 * W, 0.12 * H, 0.97 * W, 0.92 * H)) if wide else \
        ((0.04 * W, 0.15 * H, 0.96 * W, 0.46 * H), (0.04 * W, 0.56 * H, 0.96 * W, 0.92 * H))
    second = second or _clean(spec.title)
    size = min([fit(t, bx)[2] for t, bx in ((first, top_box), (second, low_box)) if t])    # both halves in the same size
    block(first, top_box, (255, 255, 255), size)
    block(second, low_box, deep, size)
    return bg


DESIGNS = {"bold": _bold, "spotlight": _spotlight, "contrast": _contrast, "split": _split}


def _lum(c) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def _ratio(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def rank(spec: ShortSpec) -> dict[str, int]:
    """A rough 0-100 'will it read at thumbnail size' score per design. A heuristic (text length, contrast, size), not a CTR prediction."""
    accent, deep = _palette(spec)
    white = (255, 255, 255)
    words = len(_headline(spec).split())
    # (main text colour, what it sits on, extra points for how much of the frame the text gets)
    pairs = {"bold": (white, deep, 6), "spotlight": (deep, accent, 0), "contrast": (deep, accent, 12), "split": (white, deep, 8)}
    out = {}
    for key, (fg, bgc, bonus) in pairs.items():
        shortened = min(words, 4) if key == "contrast" else words
        ln = {1: 12, 2: 20, 3: 24, 4: 20, 5: 10, 6: 4}.get(shortened, 0)
        out[key] = int(min(100, min(_ratio(fg, bgc), 12) * 4.5 + ln + bonus))
    return out


def generate(folder: Path, font_family: str | None = None, cfg=None) -> dict[str, Path]:
    """Write thumbs/<id>.jpg for each design, drawn for the video ratio."""
    from .pipeline import read_status
    spec = ShortSpec.load(folder / "spec.json")
    if cfg is not None:
        from . import brand
        brand.apply(cfg)
    set_family(font_family)
    ensure_original(folder)
    aspect = read_status(folder).get("aspect", "9:16")
    size = SIZES.get(aspect, SIZES["9:16"])
    out = folder / "thumbs"
    out.mkdir(exist_ok=True)
    paths = {}
    for key, fn in DESIGNS.items():
        p = out / f"{key}.jpg"
        img = fn(spec, size)
        from . import brand
        brand.stamp(img, margin=int(40 * min(size) / 1080), max_h=int(120 * min(size) / 1080), opacity=1.0)
        img.save(p, quality=92)
        paths[key] = p
    return paths
