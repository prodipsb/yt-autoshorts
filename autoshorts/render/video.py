"""Frame renderer: timeline -> PIL frames -> ffmpeg (H.264, 1080x1920)."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List

from PIL import ImageDraw

from ..spec import ShortSpec, Visual
from .captions import Page, draw_captions
from .draw import BG, L, PURP, W, WHITE, YEL, background, fit_font, font, mix, pick, pill, prog, set_layout
from .scenes import TEMPLATES


@dataclass
class Slot:
    start: float
    end: float
    visual: Visual


class Timeline:
    def __init__(self, spec: ShortSpec, slots: List[Slot], pages: List[Page], duration: float):
        self.spec, self.slots, self.pages, self.duration = spec, slots, pages, duration
        self.landscape = False     # True: draw a real 1920x1080 frame instead of a vertical one

    @property
    def size(self):
        return (1920, 1080) if self.landscape else (1080, 1920)

    def frame(self, t: float):
        if not self.landscape:
            set_layout(False)
            return self._frame(t)
        idx = next((i for i, s in enumerate(self.slots) if s.start <= t < s.end), len(self.slots) - 1)
        if self.slots[idx].visual.type not in PORTRAIT_ONLY:
            set_layout(True)
            return self._frame(t)
        set_layout(False)                      # kids and 3D scenes are drawn for a phone screen: centre them on a blurred copy
        try:
            return _centre_on_blur(self._frame(t), self.size)
        finally:
            set_layout(True)

    def _frame(self, t: float):
        im = background(L.W, L.H).copy()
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
                scale = max(L.W / photo.width, L.H / photo.height)
                photo = photo.resize((int(photo.width * scale), int(photo.height * scale)), Image.Resampling.LANCZOS)
                left = (photo.width - L.W) // 2
                top = (photo.height - L.H) // 2
                photo = photo.crop((left, top, left + L.W, top + L.H))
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
        d.rectangle((0, im.height - 10, int(L.W * min(1.0, t / self.duration)), im.height), fill=YEL)
        from .. import brand
        brand.stamp(im, margin=pick(40, 28), max_h=pick(96, 64))
        return im

    def _header(self, d, t):
        k = prog(t, 0, 0.4)
        if L.landscape:   # slim header so the scene gets the whole frame
            f = fit_font(d, self.spec.series, "Black", 30, 700)
            pill(d, L.cx, 52, self.spec.series, f, mix(BG, PURP, k), mix(BG, WHITE, k), pad_x=24, h=52)
            f2 = fit_font(d, self.spec.headline, "ExtraBold", 50, 1700)
            d.text((L.cx, 120), self.spec.headline, font=f2, fill=mix(BG, WHITE, k), anchor="mm", stroke_width=5, stroke_fill=(20, 40, 80))
            return
        f = fit_font(d, self.spec.series, "Black", 40, 800)
        pill(d, L.cx, 235, self.spec.series, f, mix(BG, PURP, k), mix(BG, WHITE, k))
        f2 = fit_font(d, self.spec.headline, "ExtraBold", 54, 960)
        d.text((L.cx, 330), self.spec.headline, font=f2, fill=mix(BG, WHITE, k), anchor="mm", stroke_width=6, stroke_fill=(20, 40, 80))


PORTRAIT_ONLY: set = set()        # every scene type now has a native widescreen layout


def _centre_on_blur(im, size):
    """Put a vertical frame at full height in the middle of a wide one; the sides are a blurred, darkened copy."""
    from PIL import Image, ImageEnhance, ImageFilter
    w, h = size
    small = im.resize((w // 8, int(im.height * w / im.width / 8)), Image.BILINEAR)
    bg = small.resize((w, int(small.height * 8)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(6))
    bg = ImageEnhance.Brightness(bg.crop((0, (bg.height - h) // 2, w, (bg.height - h) // 2 + h))).enhance(0.55)
    fw = im.width * h // im.height
    bg.paste(im.resize((fw, h), Image.LANCZOS), ((w - fw) // 2, 0))
    return bg


_TL = None


def _frame_bytes(i_fps):
    i, fps = i_fps
    return _TL.frame(i / fps).tobytes()


ASPECTS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}


def frame_filter(aspect: str) -> list[str]:
    """ffmpeg args that place the vertical 1080x1920 picture inside a 1:1 or 16:9 frame.

    The scenes are laid out for a phone screen, so instead of stretching them the vertical picture is centred at full
    height and the rest of the frame is filled with a blurred, enlarged copy of the same picture.
    """
    w, h = ASPECTS.get(aspect, ASPECTS["9:16"])
    if (w, h) == ASPECTS["9:16"]:
        return []
    fg_w = (h * 9 // 16) // 2 * 2
    return ["-filter_complex",
            f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=30:2,eq=brightness=-0.1[bg];"
            f"[b]scale={fg_w}:{h}[fg];[bg][fg]overlay=(W-w)/2:0"]


def render(tl: Timeline, out: Path, fps: int = 30, crf: int = 20, preset: str = "medium", log=print, workers: int = 0,
           aspect: str = "9:16") -> Path:
    """Render all frames (in parallel on every CPU core) and pipe them to ffmpeg."""
    import multiprocessing as mp
    import os
    global _TL
    n = int(tl.duration * fps)
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    tl.landscape = aspect == "16:9"       # wide videos are drawn natively at 1920x1080, not cut out of a vertical frame
    fw, fh = tl.size
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{fw}x{fh}",
         "-r", str(fps), "-i", "-", *([] if tl.landscape else frame_filter(aspect)), "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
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
