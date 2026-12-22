"""Quick sanity checks on a rendered video, so a broken render is flagged instead of discovered after publishing.

It looks for: a missing or tiny file, no picture or no sound track, a length far from what was planned, a silent mix, and a
picture that is blank in every sample. It cannot judge quality, only obvious breakage.
"""
from __future__ import annotations

import io
import json
import re
import subprocess
from pathlib import Path

MIN_BYTES = 100_000
MIN_SECONDS = 8
LENGTH_TOLERANCE = 0.25      # the rendered length may differ from the planned one by this fraction
SILENT_DB = -50.0            # a mean level below this is effectively no sound


def _probe(video: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(video)],
                       capture_output=True, text=True, timeout=60)
    return json.loads(r.stdout or "{}")


def _mean_volume(video: Path) -> float | None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    m = re.search(r"mean_volume:\s*(-?[\d.]+|-inf)\s*dB", r.stderr)
    if not m:
        return None
    return -120.0 if m.group(1) == "-inf" else float(m.group(1))


def _frame_spread(video: Path, at: float) -> float | None:
    """Standard deviation of pixel brightness in one small frame: near 0 means a flat (blank or black) picture."""
    from PIL import Image
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=96:96", "-f", "image2pipe",
                        "-vcodec", "png", "-"], capture_output=True, timeout=60)
    if not r.stdout:
        return None
    return float(np.asarray(Image.open(io.BytesIO(r.stdout)).convert("L"), dtype="float32").std())


def check(video: Path, expected_seconds: float = 0, expect_audio: bool = True) -> list[str]:
    """Plain-language problems found in the video. Empty list means nothing obviously wrong."""
    if not video.exists() or video.stat().st_size < MIN_BYTES:
        return ["The video file is missing or almost empty. The render probably failed."]
    issues: list[str] = []
    try:
        info = _probe(video)
    except Exception:
        return ["The video file cannot be read. The render probably failed."]
    kinds = [s.get("codec_type") for s in info.get("streams", [])]
    dur = float(info.get("format", {}).get("duration") or 0)
    if "video" not in kinds:
        return ["The file has no picture."]
    if "audio" not in kinds:
        if expect_audio:
            issues.append("There is no audio track.")
    elif expect_audio:
        try:
            vol = _mean_volume(video)
            if vol is not None and vol < SILENT_DB:
                issues.append("The sound is silent or almost silent. Check the voice setting and render again.")
        except Exception:
            pass
    if dur and dur < MIN_SECONDS:
        issues.append(f"The video is only {dur:.0f} seconds long.")
    if expected_seconds and dur and abs(dur - expected_seconds) / expected_seconds > LENGTH_TOLERANCE:
        issues.append(f"The video is {dur:.0f}s but about {expected_seconds:.0f}s was planned. Part of it may be missing.")
    if dur:
        try:
            spreads = [_frame_spread(video, dur * f) for f in (0.25, 0.5, 0.75)]
            seen = [x for x in spreads if x is not None]
            if seen and max(seen) < 3.0:
                issues.append("The picture looks blank (flat colour) in every sample.")
        except Exception:
            pass
    return issues
