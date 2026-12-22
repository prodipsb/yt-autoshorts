"""Theme + drawing primitives shared by every scene template."""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from ..config import ASSETS

W, H = 1080, 1920          # the vertical (Shorts) canvas: also what the 3D scenes are drawn on


class _Layout:
    """Which canvas the 2D scene templates draw on. 'portrait' is 1080x1920; 'landscape' is a real 1920x1080 frame."""
    landscape = False
    W, H = 1080, 1920

    @property
    def cx(self):
        return self.W / 2


L = _Layout()


def set_layout(landscape: bool) -> None:
    L.landscape = bool(landscape)
    L.W, L.H = (1920, 1080) if landscape else (1080, 1920)


def pick(portrait, landscape):
    """A value for the current layout."""
    return landscape if L.landscape else portrait
BG = (13, 17, 28)
PANEL = (27, 33, 50)
GRID = (18, 23, 36)
WHITE = (240, 244, 250)
GREY = (140, 150, 170)
DARK = (10, 12, 20)
COLORS = {
    "yellow": (255, 204, 0), "red": (255, 82, 82), "green": (52, 211, 120),
    "blue": (80, 160, 255), "purple": (170, 120, 255), "grey": (140, 150, 170),
}
YEL, RED, GRN, BLUE, PURP = (COLORS[c] for c in ("yellow", "red", "green", "blue", "purple"))
NODE_CYCLE = ["blue", "green", "purple", "yellow", "red"]


def col(name, default="blue"):
    return COLORS.get(name or default, COLORS[default])


FAMILY = "Inter"
_WGHT = {"Medium": 500, "SemiBold": 600, "Bold": 700, "ExtraBold": 700, "Black": 700}


def set_family(name: str | None) -> None:
    """Use a friendlier downloaded font (Fredoka, Baloo2, Nunito, Quicksand) if its file exists."""
    global FAMILY
    FAMILY = name if name and (ASSETS / "fonts" / f"{name}.ttf").exists() else "Inter"
    font.cache_clear()


@lru_cache(maxsize=256)
def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    if FAMILY != "Inter":
        f = ImageFont.truetype(str(ASSETS / "fonts" / f"{FAMILY}.ttf"), size)
        try:
            axes = f.get_variation_axes()
            vals = [(_WGHT.get(weight, 700) if "eight" in str(a.get("name")) else a["default"]) for a in axes]
            f.set_variation_by_axes(vals)
        except Exception:
            pass
        return f
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Inter-{weight}.otf"), size)


@lru_cache(maxsize=None)
def mono(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ASSETS / "fonts" / "DejaVuSansMono-Bold.ttf"), size)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def prog(t, a, b):
    return ease((t - a) / (b - a)) if b > a else 1.0


def mix(c1, c2, k):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * k) for i in range(3))


@lru_cache(maxsize=4)
def background(w: int = W, h: int = H) -> Image.Image:
    im = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(im)
    for gx in range(0, w, 90):
        d.line((gx, 0, gx, h), fill=GRID)
    for gy in range(0, h, 90):
        d.line((0, gy, w, gy), fill=GRID)
    return im


def fit_font(d, text, weight, size, max_w, min_size=24):
    while size > min_size and d.textlength(text, font=font(weight, size)) > max_w:
        size -= 2
    return font(weight, size)


def wrap(d, text, fnt, max_w):
    lines, cur = [], ""
    for w in text.split():
        test = (cur + " " + w).strip()
        if cur and d.textlength(test, font=fnt) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines


def box(d, cx, cy, label, sub, color, k=1.0, w=200, h=170, glow=0.0, dim=0.0):
    if k <= 0:
        return
    w2, h2 = w * (0.6 + 0.4 * k) / 2, h * (0.6 + 0.4 * k) / 2
    if glow > 0:
        g = int(18 * glow)
        d.rounded_rectangle((cx - w2 - g, cy - h2 - g, cx + w2 + g, cy + h2 + g), 34, fill=mix(BG, color, 0.25 * glow))
    edge = mix(color, GREY, dim)
    d.rounded_rectangle((cx - w2, cy - h2, cx + w2, cy + h2), 26, fill=mix(BG, PANEL, k),
                        outline=mix(BG, edge, k), width=6)
    f1 = fit_font(d, label, "ExtraBold", 40 if w >= 180 else 34, w - 24)
    d.text((cx, cy - (18 if sub else 0)), label, font=f1, fill=mix(BG, mix(WHITE, GREY, dim), k), anchor="mm")
    if sub:
        f2 = fit_font(d, sub, "Medium", 28 if w >= 180 else 24, w - 20)
        d.text((cx, cy + 32), sub, font=f2, fill=mix(BG, GREY, k), anchor="mm")


def arrow(d, p1, p2, color, k=1.0, width=7):
    if k <= 0:
        return
    (x1, y1), (x2, y2) = p1, p2
    xe, ye = x1 + (x2 - x1) * k, y1 + (y2 - y1) * k
    d.line((x1, y1, xe, ye), fill=color, width=width)
    a = math.atan2(ye - y1, xe - x1)
    s = 22
    pts = [(xe, ye),
           (xe - s * math.cos(a) + 14 * math.sin(a), ye - s * math.sin(a) - 14 * math.cos(a)),
           (xe - s * math.cos(a) - 14 * math.sin(a), ye - s * math.sin(a) + 14 * math.cos(a))]
    d.polygon(pts, fill=color)


def dot(d, p1, p2, k, color, r=16):
    if 0 <= k <= 1:
        x = p1[0] + (p2[0] - p1[0]) * k
        y = p1[1] + (p2[1] - p1[1]) * k
        d.ellipse((x - r, y - r, x + r, y + r), fill=color)


def pill(d, cx, cy, text, fnt, fill, text_fill, pad_x=30, h=70):
    tw = d.textlength(text, font=fnt)
    d.rounded_rectangle((cx - tw / 2 - pad_x, cy - h / 2, cx + tw / 2 + pad_x, cy + h / 2), h / 2, fill=fill)
    d.text((cx, cy), text, font=fnt, fill=text_fill, anchor="mm")
