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
    nums = [int(f.name.split("-")[0]) for f in all_shorts(out_dir) if f.name.split("-")[0].isdigit()]
    n = max(nums, default=0) + 1      # not len()+1: after a delete that would reuse a number still in use
    f = out_dir / f"{n:03d}-{slug}"
    f.mkdir(parents=True, exist_ok=True)
    return f


# ------------------------------------------------------------------ build
def build(spec: ShortSpec, folder: Path, cfg: dict, tts_name: str | None = None, log=print) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    from . import brand
    brand.apply(cfg)           # this channel's colours, logo and handle
    spec.save(folder / "spec.json")
    started = time.time()
    vc = cfg["video"]
    from .render.draw import set_family
    set_family(vc.get("font"))
    tts = get_provider(cfg, tts_name)
    adir = folder / "audio"
    adir.mkdir(exist_ok=True)

    # 1. voice, scene by scene or from one custom recording
    slots, words, clips = [], [], []
    cursor = LEAD_IN
    custom_voice = spec.voice.file if spec.voice.file else None
    if custom_voice:
        from .config import ROOT
        source = Path(custom_voice) if Path(custom_voice).is_absolute() else ROOT / custom_voice
        if not source.is_file():
            raise RuntimeError(f"Custom voice file not found: {source}")
        voice = folder / "voice.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source), "-ar", "48000", "-ac", "1", str(voice)], check=True)
        data, sr = sf.read(str(voice), dtype="float32")
        voice_duration = len(data) / sr
        log(f"  voice: your recording ({voice_duration:.1f}s)")
        from .voice_sync import scene_durations
        from .tts import estimate_words
        lengths = scene_durations(voice, voice_duration, [plain(sc.narration) for sc in spec.scenes], log)
        cursor = LEAD_IN
        for i, sc in enumerate(spec.scenes):
            scene_duration = lengths[i]
            caption_text = sc.caption or sc.narration
            caption_timing = estimate_words(plain(caption_text), scene_duration)
            words += build_words(caption_text, caption_timing, cursor, i)
            slots.append(Slot(cursor, cursor + scene_duration, sc.visual))
            cursor += scene_duration
            log(f"    scene {i + 1}/{len(spec.scenes)}: {scene_duration:.1f}s")
        duration = max(cursor, voice_duration + LEAD_IN) + vc["tail"]
    else:
        log(f"  voice: {tts.name}")
        for i, sc in enumerate(spec.scenes):
            raw = adir / f"scene_{i:02d}.raw.wav"
            sp = tts.synthesize(plain(sc.narration), raw)
            wav = adir / f"scene_{i:02d}.wav"
            to_wav(raw, wav)
            raw.unlink(missing_ok=True)
            clips.append((cursor, wav))
            caption_text = sc.caption or sc.narration
            caption_timing = sp.words
            if sc.caption:
                from .tts import estimate_words
                caption_timing = estimate_words(plain(caption_text), sp.duration)
            words += build_words(caption_text, caption_timing, cursor, i)
            slots.append(Slot(cursor, cursor + sp.duration + vc["scene_gap"], sc.visual))
            cursor += sp.duration + vc["scene_gap"]
            log(f"    scene {i + 1}/{len(spec.scenes)}: {sp.duration:.1f}s")
        duration = cursor + vc["tail"]
    duration = cursor + vc["tail"]
    slots[0].start = 0.0
    for a, b in zip(slots, slots[1:]):
        a.end = b.start
    slots[-1].end = duration + 1

    # 2. one continuous voice track
    sr = 48000
    track = np.zeros(int(duration * sr) + sr, dtype=np.float32)
    from .sfx import mix_into
    mix_into(track, [sl.start for sl in slots], cfg)
    if custom_voice:
        voice_data, _ = sf.read(str(voice), dtype="float32")
        i0 = int(LEAD_IN * sr)
        track[i0:i0 + len(voice_data)] += voice_data[: len(track) - i0]
        sf.write(str(voice), track[: int(duration * sr)], sr)
    for start, wav in clips:
        data, _ = sf.read(str(wav), dtype="float32")
        i0 = int(start * sr)
        track[i0:i0 + len(data)] += data[: len(track) - i0]
    if not custom_voice:
        voice = folder / "voice.wav"
        sf.write(str(voice), track[: int(duration * sr)], sr)

    # 3. frames
    from PIL import ImageDraw
    from .render.draw import background
    pages = paginate(words, ImageDraw.Draw(background().copy()))
    tl = Timeline(spec, slots, pages, duration)
    log(f"  video: {duration:.1f}s, {len(spec.scenes)} scenes")
    silent = folder / "video_silent.mp4"
    aspect = vc.get("aspect", "9:16")
    tl.landscape = aspect == "16:9"
    render(tl, silent, fps=vc["fps"], crf=vc["crf"], preset=vc["preset"], log=log, aspect=aspect)
    if spec.presenter.file:  # a clip of you talking, looped over the whole video
        from .config import ROOT as _root
        clip = Path(spec.presenter.file) if Path(spec.presenter.file).is_absolute() else _root / spec.presenter.file
        if clip.is_file():
            from .render.presenter import add_presenter, add_reactive_photo, is_image
            with_you = folder / "video_presenter.mp4"
            if is_image(clip):  # a photo: it reacts to the narration's loudness
                log("  adding your photo (reacts to the voice)")
                add_reactive_photo(silent, clip, voice, with_you, aspect, vc["fps"], duration,
                                   spec.presenter.position, spec.presenter.size, spec.presenter.shape)
            else:
                log("  adding your talking clip")
                add_presenter(silent, clip, with_you, aspect, spec.presenter.position, spec.presenter.size, spec.presenter.shape)
            with_you.replace(silent)
        else:
            log(f"  talking clip not found, skipped: {clip}")
    from .thumbnails import fit_aspect
    frame_thumb = fit_aspect(tl.frame(min(1.6, duration / 2)).convert("RGB"), aspect)
    frame_thumb.save(folder / "thumbnail.auto.jpg", quality=90)
    if not read_status(folder).get("thumbnail_custom"):  # a thumbnail you picked or uploaded survives re-rendering
        frame_thumb.save(folder / "thumbnail.jpg", quality=90)

    # 4. mix + mux
    final = folder / f"{spec.slug()}.mp4"
    log("  mixing audio")
    mux(silent, voice, final, cfg, spec)
    silent.unlink(missing_ok=True)
    write_metadata(spec, folder, shorts=aspect == "9:16")
    write_status(folder, status="rendered", aspect=aspect, video=final.name, duration=round(duration, 1), render_seconds=round(time.time() - started, 1), tts="Your voice" if custom_voice else tts.name)
    try:
        from . import health
        issues = health.check(final, expected_seconds=duration, expect_audio=(tts.name != "silent"))
        write_status(folder, health_checked=True, health_issues=issues)
        for i in issues:
            log(f"  WARNING: {i}")
    except Exception as exc:  # a failing check must never fail the render
        log(f"  (health check skipped: {exc})")
    log(f"  done: {final}")
    return final


def mux(video: Path, voice: Path, out: Path, cfg: dict, spec: ShortSpec | None = None) -> None:
    from .config import ROOT
    music = spec.audio.file if spec and spec.audio.file else cfg["music"].get("file") or ""
    mpath = Path(music) if Path(music).is_absolute() else ROOT / music
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(voice)]
    if music and mpath.is_file():
        vol = float(spec.audio.volume) if spec and spec.audio.file else float(cfg["music"].get("volume", 0.1))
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


def write_metadata(spec: ShortSpec, folder: Path, shorts: bool = True) -> None:
    tags = [t.lstrip("#").strip() for t in spec.tags if t.strip()]
    desc = spec.description.strip()
    hashtags = " ".join("#" + t.replace(" ", "") for t in tags[:5])
    if shorts and "#shorts" not in desc.lower():  # square and wide videos are regular uploads, not Shorts
        desc += "\n\n#shorts"
    meta = {"title": spec.title[:100], "description": f"{desc}\n{hashtags}".strip(),
            "tags": tags, "pinned_comment": spec.pinned_comment or ""}
    (folder / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
