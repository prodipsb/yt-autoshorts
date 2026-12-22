"""Put a short clip of yourself talking over the video, as a round picture-in-picture bubble.

The clip is muted and loops for the whole video; the narration (your cloned voice or a recording) stays the only sound.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from .video import ASPECTS

SIZES = {"small": 0.22, "medium": 0.30, "large": 0.40}  # share of the frame's shorter side
MARGIN = 40


def _masks(d: int, shape: str, work: Path) -> tuple[Path, Path]:
    """A black/white mask (what shows) and a transparent ring (the white outline) at d x d pixels."""
    k, ring = 4, max(4, d // 50)
    mask = Image.new("L", (d * k, d * k), 0)
    edge = Image.new("RGBA", (d * k, d * k), (0, 0, 0, 0))
    box = [0, 0, d * k - 1, d * k - 1]
    if shape == "circle":
        ImageDraw.Draw(mask).ellipse(box, fill=255)
        ImageDraw.Draw(edge).ellipse(box, outline=(255, 255, 255, 255), width=ring * k)
    else:
        r = d * k // 8
        ImageDraw.Draw(mask).rounded_rectangle(box, r, fill=255)
        ImageDraw.Draw(edge).rounded_rectangle(box, r, outline=(255, 255, 255, 255), width=ring * k)
    m, e = work / "presenter_mask.png", work / "presenter_ring.png"
    mask.resize((d, d), Image.LANCZOS).save(m)
    edge.resize((d, d), Image.LANCZOS).save(e)
    return m, e


def position_xy(position: str, frame_w: int, frame_h: int, d: int) -> tuple[int, int]:
    right = "right" in position
    top = position.startswith("top")
    x = frame_w - d - MARGIN if right else MARGIN
    y = MARGIN + 150 if top else frame_h - d - 90  # the top keeps clear of the series pill and headline
    return x, y


def add_presenter(video: Path, clip: Path, out: Path, aspect: str, position: str = "bottom-right",
                  size: str = "medium", shape: str = "circle") -> Path:
    w, h = ASPECTS.get(aspect, ASPECTS["9:16"])
    d = int(min(w, h) * SIZES.get(size, SIZES["medium"])) // 2 * 2
    x, y = position_xy(position, w, h, d)
    mask, ring = _masks(d, shape, out.parent)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-stream_loop", "-1", "-i", str(clip),
             "-loop", "1", "-i", str(mask), "-loop", "1", "-i", str(ring),
             "-filter_complex",
             f"[1:v]crop='min(iw,ih)':'min(iw,ih)',scale={d}:{d},format=rgba[c];"
             f"[2:v]format=gray[m];[c][m]alphamerge[cm];[cm][3:v]overlay=0:0[p];"
             f"[0:v][p]overlay={x}:{y}:shortest=1,format=yuv420p[v]",
             "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(out)],
            check=True)
    finally:
        mask.unlink(missing_ok=True)
        ring.unlink(missing_ok=True)
    return out


# ---------------------------------------------------------------- voice-reactive photo
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


def is_image(path: str | Path) -> bool:
    return Path(path).suffix.lower() in IMAGE_SUFFIXES


def voice_levels(wav: Path, fps: int, frames: int) -> list[float]:
    """How loud the narration is at every video frame, 0 (quiet) to 1 (loud), smoothed so the bubble breathes."""
    import numpy as np
    import soundfile as sf

    data, sr = sf.read(str(wav), dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    win = max(1, int(sr / fps * 1.6))
    out = []
    for i in range(frames):
        mid = int((i + 0.5) / fps * sr)
        seg = data[max(0, mid - win // 2): mid + win // 2]
        rms = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
        db = 20 * np.log10(rms + 1e-6)
        out.append(float(np.clip((db + 42) / 24, 0.0, 1.0)))
    smooth, cur = [], 0.0
    for v in out:  # quick to rise with a word, slow to settle between words
        cur += (v - cur) * (0.55 if v > cur else 0.18)
        smooth.append(cur)
    return smooth


def _bubble_frames(photo: Path, d: int, pad: int, shape: str, levels: list[float]):
    k = 2  # draw at double size, then shrink, so the edges are smooth
    c = d + 2 * pad
    img = Image.open(photo).convert("RGB")
    s = min(img.size)
    img = img.crop(((img.width - s) // 2, (img.height - s) // 2, (img.width + s) // 2, (img.height + s) // 2))
    big = int(d * k * 1.14)
    img = img.resize((big, big), Image.LANCZOS)
    mask = Image.new("L", (d * k, d * k), 0)
    box = [0, 0, d * k - 1, d * k - 1]
    if shape == "circle":
        ImageDraw.Draw(mask).ellipse(box, fill=255)
    else:
        ImageDraw.Draw(mask).rounded_rectangle(box, d * k // 8, fill=255)
    ring_w = max(4, d // 50) * k
    for e in levels:
        zoom = 1.0 + 0.10 * e  # leans in a little on louder words
        cw = int(big / zoom)
        x0 = (big - cw) // 2
        face = img.crop((x0, x0, x0 + cw, x0 + cw)).resize((d * k, d * k), Image.BILINEAR)
        canvas = Image.new("RGBA", (c * k, c * k), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        mid = c * k // 2
        for n in range(2):  # soft rings that spread out and fade with the voice
            r = d * k // 2 + (8 + n * 14) * k + int(e * pad * k * 0.32 * (1 + n * 0.5))
            a = int(e * (200 - n * 90))
            if a > 6:
                if shape == "circle":
                    draw.ellipse([mid - r, mid - r, mid + r, mid + r], outline=(255, 255, 255, a), width=3 * k)
                else:
                    draw.rounded_rectangle([mid - r, mid - r, mid + r, mid + r], r // 4, outline=(255, 255, 255, a), width=3 * k)
        canvas.paste(face, (pad * k, pad * k), mask)
        if shape == "circle":
            draw.ellipse([pad * k, pad * k, (pad + d) * k - 1, (pad + d) * k - 1], outline=(255, 255, 255, 255), width=ring_w)
        else:
            draw.rounded_rectangle([pad * k, pad * k, (pad + d) * k - 1, (pad + d) * k - 1], d * k // 8, outline=(255, 255, 255, 255), width=ring_w)
        yield canvas.resize((c, c), Image.LANCZOS).tobytes()


def add_reactive_photo(video: Path, photo: Path, voice: Path, out: Path, aspect: str, fps: int, duration: float,
                       position: str = "bottom-right", size: str = "medium", shape: str = "circle") -> Path:
    """Your photo in a bubble whose ring pulses and photo leans in with the narration's loudness."""
    w, h = ASPECTS.get(aspect, ASPECTS["9:16"])
    d = int(min(w, h) * SIZES.get(size, SIZES["medium"])) // 2 * 2
    pad = int(d * 0.16) // 2 * 2
    x, y = position_xy(position, w, h, d)
    frames = int(duration * fps) + 2
    levels = voice_levels(voice, fps, frames)
    c = d + 2 * pad
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{c}x{c}",
         "-r", str(fps), "-i", "-", "-filter_complex",
         f"[0:v][1:v]overlay={x - pad}:{y - pad}:shortest=1,format=yuv420p[v]",
         "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(out)],
        stdin=subprocess.PIPE)
    try:
        for frame in _bubble_frames(photo, d, pad, shape, levels):
            p.stdin.write(frame)
    except BrokenPipeError:  # ffmpeg stopped early, its exit code says why
        pass
    finally:
        try:
            p.stdin.close()
        except BrokenPipeError:
            pass
    if p.wait() != 0:
        raise RuntimeError("Could not add your photo bubble to the video")
    return out
