"""Frame renderer: timeline -> PIL frames -> ffmpeg (H.264, 1080x1920)."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List

from PIL import ImageDraw

from ..spec import ShortSpec, Visual
from .captions import Page, draw_captions
from .draw import BG, PURP, W, WHITE, YEL, background, fit_font, font, mix, pill, prog
from .scenes import TEMPLATES


@dataclass
class Slot:
    start: float
    end: float
    visual: Visual


class Timeline:
    def __init__(self, spec: ShortSpec, slots: List[Slot], pages: List[Page], duration: float):
        self.spec, self.slots, self.pages, self.duration = spec, slots, pages, duration

    def frame(self, t: float):
        im = background().copy()
        d = ImageDraw.Draw(im)
        self._header(d, t)
        idx = next((i for i, s in enumerate(self.slots) if s.start <= t < s.end), len(self.slots) - 1)
        s = self.slots[idx]
        prev = self.slots[idx - 1].visual if idx > 0 else None
        TEMPLATES[s.visual.type](d, s.visual, t - s.start, s.end - s.start, prev)
        draw_captions(d, self.pages, t)
        d.rectangle((0, im.height - 10, int(W * min(1.0, t / self.duration)), im.height), fill=YEL)
        return im

    def _header(self, d, t):
        k = prog(t, 0, 0.4)
        f = fit_font(d, self.spec.series, "Black", 40, 800)
        pill(d, W / 2, 235, self.spec.series, f, mix(BG, PURP, k), mix(BG, WHITE, k))
        f2 = fit_font(d, self.spec.headline, "ExtraBold", 54, 960)
        d.text((W / 2, 330), self.spec.headline, font=f2, fill=mix(BG, WHITE, k), anchor="mm")


def render(tl: Timeline, out: Path, fps: int = 30, crf: int = 20, preset: str = "medium", log=print) -> Path:
    n = int(tl.duration * fps)
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920",
         "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
         "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE)
    step = max(1, n // 10)
    for i in range(n):
        p.stdin.write(tl.frame(i / fps).tobytes())
        if i % step == 0:
            log(f"    frames {i}/{n}")
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed while encoding video")
    return out
