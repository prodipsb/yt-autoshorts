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
        idx = next((i for i, s in enumerate(self.slots) if s.start <= t < s.end), len(self.slots) - 1)
        s = self.slots[idx]
        prev = self.slots[idx - 1].visual if idx > 0 else None
        if s.visual.background:
            from PIL import Image
            from ..config import ROOT
            image_path = Path(s.visual.background)
            if not image_path.is_absolute():
                image_path = ROOT / image_path
            if image_path.is_file():
                photo = Image.open(image_path).convert("RGB")
                scale = max(W / photo.width, H / photo.height)
                photo = photo.resize((int(photo.width * scale), int(photo.height * scale)), Image.Resampling.LANCZOS)
                left = (photo.width - W) // 2
                top = (photo.height - H) // 2
                photo = photo.crop((left, top, left + W, top + H))
                opacity = max(0.0, min(1.0, s.visual.background_opacity))
                im = Image.blend(im, photo, opacity)
                d = ImageDraw.Draw(im)
        full = s.visual.type in ("animals3d", "compare3d", "cheer3d", "picture")   # 3D scenes fill the whole screen
        if not full:
            self._header(d, t)
        TEMPLATES[s.visual.type](d, s.visual, t - s.start, s.end - s.start, prev)
        if full:
            self._header(d, t)
        draw_captions(d, self.pages, t, getattr(self.spec, "captions", None))
        d.rectangle((0, im.height - 10, int(W * min(1.0, t / self.duration)), im.height), fill=YEL)
        return im

    def _header(self, d, t):
        k = prog(t, 0, 0.4)
        f = fit_font(d, self.spec.series, "Black", 40, 800)
        pill(d, W / 2, 235, self.spec.series, f, mix(BG, PURP, k), mix(BG, WHITE, k))
        f2 = fit_font(d, self.spec.headline, "ExtraBold", 54, 960)
        d.text((W / 2, 330), self.spec.headline, font=f2, fill=mix(BG, WHITE, k), anchor="mm", stroke_width=6, stroke_fill=(20, 40, 80))


_TL = None


def _frame_bytes(i_fps):
    i, fps = i_fps
    return _TL.frame(i / fps).tobytes()


def render(tl: Timeline, out: Path, fps: int = 30, crf: int = 20, preset: str = "medium", log=print, workers: int = 0) -> Path:
    """Render all frames (in parallel on every CPU core) and pipe them to ffmpeg."""
    import multiprocessing as mp
    import os
    global _TL
    n = int(tl.duration * fps)
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920",
         "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
         "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE)
    step = max(1, n // 10)
    _TL = tl
    log(f"    rendering {n} frames on {workers} CPU cores")
    try:
        with mp.get_context("fork").Pool(workers) as pool:
            for i, data in enumerate(pool.imap(_frame_bytes, ((k, fps) for k in range(n)), chunksize=4)):
                p.stdin.write(data)
                if i % step == 0:
                    log(f"    frames {i}/{n}")
    finally:
        p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed while encoding video")
    return out
