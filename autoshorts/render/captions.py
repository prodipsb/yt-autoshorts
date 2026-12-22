"""Word-timed captions: the spoken word lights up as the voice says it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .draw import BG, DARK, L, WHITE, YEL, font, mix, pick, prog

CAP_Y = 1400
FONT_W, FONT_S = "ExtraBold", 68
MAX_W = 900
MAX_WORDS = 5


@dataclass
class CapWord:
    text: str      # without * markers
    start: float
    end: float
    emph: bool
    scene: int = 0


@dataclass
class Page:
    words: List[CapWord]
    start: float
    end: float


def build_words(narration: str, timed, offset: float, scene: int = 0) -> List[CapWord]:
    """Merge TTS timings with the *emphasis* markers in the narration."""
    tokens = narration.split()
    out = []
    for i, (tok, s, e) in enumerate(timed):
        src = tokens[i] if i < len(tokens) else tok
        out.append(CapWord(src.replace("*", ""), offset + s, offset + e, "*" in src, scene))
    # emphasis spans like "*cache hit.*" cover several tokens
    inside = False
    for i, tok in enumerate(tokens[:len(out)]):
        stars = tok.count("*")
        if inside:
            out[i].emph = True
        if stars % 2 == 1:
            inside = not inside
    return out


def paginate(words: List[CapWord], d) -> List[Page]:
    fnt = font(FONT_W, FONT_S)
    pages, cur = [], []

    def width(ws):
        return d.textlength(" ".join(w.text for w in ws), font=fnt)

    for w in words:
        ends = w.text.endswith((".", "?", "!", ","))
        full = len(cur) >= (MAX_WORDS + 1 if ends else MAX_WORDS) or width(cur + [w]) > MAX_W * 1.8
        if cur and (full or w.scene != cur[-1].scene):
            pages.append(cur)
            cur = []
        cur.append(w)
        if w.text.endswith((".", "?", "!")) and len(cur) >= 2:
            pages.append(cur)
            cur = []
    if cur:
        pages.append(cur)
    out = []
    for i, ws in enumerate(pages):
        nxt = pages[i + 1][0].start if i + 1 < len(pages) else ws[-1].end + 0.6
        out.append(Page(ws, ws[0].start, min(nxt, ws[-1].end + 0.6)))
    return out


def draw_captions(d, pages: List[Page], t: float, style=None):
    style = style or {}
    if isinstance(style, object) and hasattr(style, "visible"):
        if not style.visible:
            return
        position = style.position
        size = style.size
        highlight = style.highlight_color
    else:
        if not style.get("visible", True):
            return
        position = style.get("position", "bottom")
        size = style.get("size", "medium")
        highlight = style.get("highlight_color", "yellow")
    page = next((p for p in pages if p.start - 0.05 <= t < p.end), None)
    if page is None:
        return
    font_size = {"small": 56, "medium": 68, "large": 82}[size]
    fnt = font(FONT_W, font_size)
    k = prog(t, page.start - 0.05, page.start + 0.15)
    # split into at most 2 lines
    lines, cur = [], []
    for w in page.words:
        test = " ".join(x.text for x in cur + [w])
        if cur and d.textlength(test, font=fnt) > pick(MAX_W, 1500):
            lines.append(cur)
            cur = []
        cur.append(w)
    lines.append(cur)
    lh = {"small": 76, "medium": 92, "large": 108}[size]
    cap_y = pick({"top": 480, "center": 980, "bottom": CAP_Y}, {"top": 200, "center": 480, "bottom": 850})[position]
    y0 = cap_y + int((1 - k) * 30)
    space = d.textlength(" ", font=fnt)
    spoken = [w for w in page.words if w.start <= t]
    current = spoken[-1] if spoken and t < spoken[-1].end + 0.4 else None
    for li, ln in enumerate(lines):
        total = sum(d.textlength(w.text, font=fnt) for w in ln) + space * (len(ln) - 1)
        x = (L.W - total) / 2
        y = y0 + li * lh
        for w in ln:
            tw = d.textlength(w.text, font=fnt)
            active = w is current
            colors = {"yellow": YEL, "green": (78, 205, 167), "blue": (94, 147, 255), "red": (255, 105, 115), "white": WHITE}
            active_color = colors[highlight]
            if active:
                d.rounded_rectangle((x - 12, y - 6, x + tw + 12, y + int(font_size * 1.2)), 16, fill=active_color)
                fill = DARK
            else:
                fill = mix(BG, active_color if w.emph else WHITE, k)
            # dark outline keeps captions readable over anything
            if not active:
                d.text((x, y), w.text, font=fnt, fill=fill, stroke_width=6, stroke_fill=(0, 0, 0))
            else:
                d.text((x, y), w.text, font=fnt, fill=fill)
            x += tw + space
