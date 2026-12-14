"""spec.json -> voice -> timed captions -> frames -> final mp4 (+ metadata for upload)."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .render.captions import build_words, paginate
from .render.video import Slot, Timeline, render
from .spec import ShortSpec, plain
from .tts import get_provider, to_wav

LEAD_IN = 0.25


# ------------------------------------------------------------------ status
def read_status(folder: Path) -> dict:
    p = folder / "status.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"status": "draft"}


def write_status(folder: Path, **upd) -> dict:
    st = read_status(folder)
    st.update(upd)
    st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (folder / "status.json").write_text(json.dumps(st, indent=2), encoding="utf-8")
    return st


def all_shorts(out_dir: Path) -> list[Path]:
    return sorted(p for p in out_dir.iterdir() if (p / "spec.json").exists()) if out_dir.exists() else []


def new_folder(out_dir: Path, slug: str) -> Path:
    n = len(all_shorts(out_dir)) + 1
    f = out_dir / f"{n:03d}-{slug}"
    f.mkdir(parents=True, exist_ok=True)
    return f


# ------------------------------------------------------------------ build
def build(spec: ShortSpec, folder: Path, cfg: dict, tts_name: str | None = None, log=print) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    spec.save(folder / "spec.json")
    vc = cfg["video"]
    tts = get_provider(cfg, tts_name)
    adir = folder / "audio"
    adir.mkdir(exist_ok=True)

    # 1. voice, scene by scene
    log(f"  voice: {tts.name}")
    slots, words, clips = [], [], []
    cursor = LEAD_IN
    for i, sc in enumerate(spec.scenes):
        raw = adir / f"scene_{i:02d}.raw.wav"
        sp = tts.synthesize(plain(sc.narration), raw)
        wav = adir / f"scene_{i:02d}.wav"
        to_wav(raw, wav)
        raw.unlink(missing_ok=True)
        clips.append((cursor, wav))
        words += build_words(sc.narration, sp.words, cursor, i)
        slots.append(Slot(cursor, cursor + sp.duration + vc["scene_gap"], sc.visual))
        cursor += sp.duration + vc["scene_gap"]
        log(f"    scene {i + 1}/{len(spec.scenes)}: {sp.duration:.1f}s")
    duration = cursor + vc["tail"]
    slots[0].start = 0.0
    for a, b in zip(slots, slots[1:]):
        a.end = b.start
    slots[-1].end = duration + 1

    # 2. one continuous voice track
    sr = 48000
    track = np.zeros(int(duration * sr) + sr, dtype=np.float32)
    for start, wav in clips:
        data, _ = sf.read(str(wav), dtype="float32")
        i0 = int(start * sr)
        track[i0:i0 + len(data)] += data[: len(track) - i0]
    voice = folder / "voice.wav"
    sf.write(str(voice), track[: int(duration * sr)], sr)

    # 3. frames
    from PIL import ImageDraw
    from .render.draw import background
    pages = paginate(words, ImageDraw.Draw(background().copy()))
    tl = Timeline(spec, slots, pages, duration)
    log(f"  video: {duration:.1f}s, {len(spec.scenes)} scenes")
    silent = folder / "video_silent.mp4"
    render(tl, silent, fps=vc["fps"], crf=vc["crf"], preset=vc["preset"], log=log)
    tl.frame(min(1.6, duration / 2)).convert("RGB").save(folder / "thumbnail.jpg", quality=90)

    # 4. mix + mux
    final = folder / f"{spec.slug()}.mp4"
    mux(silent, voice, final, cfg)
    silent.unlink(missing_ok=True)
    write_metadata(spec, folder)
    write_status(folder, status="rendered", video=final.name, duration=round(duration, 1), tts=tts.name)
    log(f"  done: {final}")
    return final


def mux(video: Path, voice: Path, out: Path, cfg: dict) -> None:
    from .config import ROOT
    music = cfg["music"].get("file") or ""
    mpath = Path(music) if Path(music).is_absolute() else ROOT / music
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(voice)]
    if music and mpath.is_file():
        vol = float(cfg["music"].get("volume", 0.1))
        cmd += ["-stream_loop", "-1", "-i", str(mpath), "-filter_complex",
                f"[2:a]volume={vol}[m];[1:a]asplit[v1][v2];"
                "[m][v2]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=350[md];"
                "[v1][md]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]",
                "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-filter_complex", "[1:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]", "-map", "0:v", "-map", "[a]"]
    cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest",
            "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)


def write_metadata(spec: ShortSpec, folder: Path) -> None:
    tags = [t.lstrip("#").strip() for t in spec.tags if t.strip()]
    desc = spec.description.strip()
    hashtags = " ".join("#" + t.replace(" ", "") for t in tags[:5])
    if "#shorts" not in desc.lower():
        desc += "\n\n#shorts"
    meta = {"title": spec.title[:100], "description": f"{desc}\n{hashtags}".strip(),
            "tags": tags, "pinned_comment": spec.pinned_comment or ""}
    (folder / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
