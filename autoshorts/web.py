from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from flask import Flask, abort, redirect, jsonify, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

from . import brand
from . import config as C
from .checks import fact_mode, hook_mode
from .auth import init_auth, password_configured
from .pipeline import all_shorts, new_folder, read_status, write_status
from .spec import ShortSpec, slugify


app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
init_auth(app)

jobs: dict[str, dict] = {}
scheduler_last_run: dict[str, str] = {}
STARTED_AT = time.time()


def current_channel_id() -> str:
    return C.load_channel_registry().get("active_channel_id", "default")


def channel_config(channel_id: str | None = None) -> C.Config:
    return C.load_for_channel(channel_id or current_channel_id())


def root() -> Path:
    return C.ROOT


def save_config(updates: dict) -> dict:
    registry = C.load_channel_registry()
    active_id = registry.get("active_channel_id", "default")
    for profile in registry.get("channels", []):
        if profile["id"] == active_id:
            settings = profile.setdefault("settings", dict(C.load()))

            def merge_profile(base: dict, over: dict):
                for key, value in over.items():
                    if isinstance(value, dict) and isinstance(base.get(key), dict):
                        merge_profile(base[key], value)
                    else:
                        base[key] = value
                return base

            merge_profile(settings, updates)
            C.save_channel_registry(registry)

    config_path = root() / "config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    def merge(base: dict, over: dict):
        for key, value in over.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                merge(base[key], value)
            else:
                base[key] = value
        return base

    merge(config, updates)
    config_path.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return config


def set_writer_provider(provider: str) -> None:
    if provider not in ("ollama", "anthropic"):
        raise ValueError("Writer provider must be ollama or anthropic")
    config_path = root() / "config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    config.setdefault("writer", {})["provider"] = provider
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    registry = C.load_channel_registry()
    active_id = registry.get("active_channel_id", "default")
    for profile in registry.get("channels", []):
        if profile["id"] == active_id:
            profile.setdefault("settings", {}).setdefault("writer", {})["provider"] = provider
            C.save_channel_registry(registry)
            break


def cli_args(*args: str) -> list[str]:
    exe = root() / ".venv" / "bin" / "python"
    return [str(exe if exe.exists() else os.environ.get("PYTHON", "python")), "-m", "autoshorts", *args]


def run_job(command: list[str]) -> str:
    job_id = uuid.uuid4().hex[:10]
    jobs[job_id] = {"id": job_id, "status": "running", "output": "", "started": time.time()}

    def worker():
        process = subprocess.Popen(
            command,
            cwd=root(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        output = []
        assert process.stdout
        for line in process.stdout:
            output.append(line)
            jobs[job_id]["output"] = "".join(output)[-12000:]
        process.wait()
        jobs[job_id]["status"] = "complete" if process.returncode == 0 else "failed"
        jobs[job_id]["exit_code"] = process.returncode
        jobs[job_id]["finished"] = time.time()

    threading.Thread(target=worker, daemon=True).start()
    return job_id


def load_queue(cfg: C.Config) -> list[dict]:
    topics_file = cfg.path("topics_file") if cfg.get("topics_file") else root() / "topics.yaml"
    topics = []
    if topics_file.exists():
        import yaml
        data = yaml.safe_load(topics_file.read_text(encoding="utf-8")) or {}
        topics = data.get("topics", [])
    used = {read_status(folder).get("topic") for folder in all_shorts(cfg.out_dir)}
    return [item for item in topics if item.get("topic") not in used]


def shorts_data(cfg: C.Config) -> list[dict]:
    rows = []
    for folder in reversed(all_shorts(cfg.out_dir)):
        status = read_status(folder)
        spec_path = folder / "spec.json"
        meta_path = folder / "metadata.json"
        spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}
        metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        video_name = status.get("video")
        thumbnail = folder / "thumbnail.jpg"
        rows.append({
            "name": folder.name,
            "folder": str(folder),
            "title": metadata.get("title") or spec.get("title") or status.get("topic") or folder.name,
            "status": status.get("status", "draft"),
            "duration": status.get("duration"),
            "updated": status.get("updated", ""),
            "tts": status.get("tts", ""),
            "topic": status.get("topic", ""),
            "video": video_name,
            "video_url": f"/media/{folder.name}/{video_name}" if video_name else None,
            "thumbnail_url": f"/media/{folder.name}/thumbnail.jpg" if thumbnail.exists() else None,
            "publish_at": status.get("publish_at"),
            "youtube_url": status.get("youtube_url"),
            "scene_count": len(spec.get("scenes", [])),
            "check_issues": len(status.get("check_issues") or []),
            "health_issues": status.get("health_issues") or [],
            "aspect": status.get("aspect", "9:16"),
        })
    return rows


@app.get("/api/channels")
def api_channels():
    registry = C.load_channel_registry()
    channels = []
    for profile in registry.get("channels", []):
        cfg = C.load_for_channel(profile["id"])
        token = cfg.path("youtube", "token_file")
        channels.append({
            "id": profile["id"], "name": profile.get("name", "Channel"),
            "gmail": profile.get("gmail", ""),
            "youtube_channel_id": profile.get("youtube_channel_id", ""),
            "youtube_channel_name": profile.get("youtube_channel_name", ""),
            "connected": token.exists(),
            "output_dir": profile.get("output_dir", "output"),
            "active": profile["id"] == registry.get("active_channel_id"),
        })
    return jsonify({"active_channel_id": registry.get("active_channel_id"), "channels": channels})


STATS_TTL = 24 * 3600


def _cached_channel_stats(cfg) -> dict:
    """The channel numbers, from the cache file when it is under 24 hours old, else fetched from YouTube once and saved."""
    token = cfg.path("youtube", "token_file")
    if not token.exists():
        return {"connected": False}
    cache = token.parent / f"channel_stats_{current_channel_id()}.json"
    saved = None
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    now = time.time()
    # a cache written before the 50-upload list existed is refreshed once, so the insights have something to work with
    if saved and now - saved.get("fetched", 0) < STATS_TTL and "uploads" in saved.get("channel", {}):
        return {**saved, "connected": True, "cached": True, "next_refresh": saved["fetched"] + STATS_TTL}
    try:
        from .youtube import channel_stats
        data = channel_stats(cfg)
    except Exception as exc:  # quota, expired login, offline: keep showing the last good numbers
        if saved:
            return {**saved, "connected": True, "cached": True, "stale": True, "error": str(exc), "next_refresh": now + 600}
        return {"connected": True, "error": str(exc)}
    saved = {"fetched": now, "channel": data}
    try:
        cache.write_text(json.dumps(saved), encoding="utf-8")
    except OSError:
        pass
    return {**saved, "connected": True, "cached": False, "next_refresh": now + STATS_TTL}


@app.get("/api/channel-stats")
def api_channel_stats():
    """Channel numbers from YouTube, fetched at most once every 24 hours and kept in a cache file; page loads only read the file."""
    d = _cached_channel_stats(channel_config())
    if d.get("channel"):
        d = {**d, "channel": {k: v for k, v in d["channel"].items() if k != "uploads"}}    # the card does not need the 50-video list
    return jsonify(d)


def channel_insights(cfg) -> dict:
    """What is working on this channel, from the cached uploads joined with this studio's own records."""
    from . import insights
    stats = _cached_channel_stats(cfg)
    uploads = (stats.get("channel") or {}).get("uploads")
    if not stats.get("connected"):
        return {"ready": False, "reason": "YouTube is not connected, so there is no performance data yet."}
    if uploads is None:
        return {"ready": False, "reason": stats.get("error") or "No channel data yet."}
    local = insights.local_index(read_status(f) for f in all_shorts(cfg.out_dir))
    a = insights.analyse(uploads, local)
    a["fetched"] = stats.get("fetched")
    return a


@app.get("/api/insights")
def api_insights():
    return jsonify(channel_insights(channel_config()))


@app.post("/api/channels")
def api_add_channel():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    if not name:
        return jsonify({"error": "Channel name is required"}), 400
    registry = C.load_channel_registry()
    existing = registry.get("channels", [])
    channel_id = str(payload.get("id", "")).strip().lower() or "channel-" + str(uuid.uuid4().hex[:8])
    channel_id = channel_id.replace(" ", "-")
    if any(profile["id"] == channel_id for profile in existing):
        return jsonify({"error": "Channel ID already exists"}), 400
    base = dict(C.load())
    profile = {
        "id": channel_id, "name": name, "gmail": str(payload.get("gmail", "")).strip(),
        "youtube_channel_id": str(payload.get("youtube_channel_id", "")).strip(),
        "youtube_channel_name": str(payload.get("youtube_channel_name", name)).strip(),
        "client_secrets": f"secrets/{channel_id}.json",
        "token_file": f"tokens/{channel_id}.json",
        "output_dir": f"output/{channel_id}",
        "topics_file": f"topics/{channel_id}.yaml",
        "settings": base,
    }
    existing.append(profile)
    registry["channels"] = existing
    registry["active_channel_id"] = channel_id
    C.save_channel_registry(registry)
    (root() / "secrets").mkdir(parents=True, exist_ok=True)
    (root() / "tokens").mkdir(parents=True, exist_ok=True)
    (root() / profile["output_dir"]).mkdir(parents=True, exist_ok=True)
    return jsonify({"saved": True, "channel": profile})


@app.post("/api/channels/<channel_id>/activate")
def api_activate_channel(channel_id: str):
    registry = C.load_channel_registry()
    if not any(profile["id"] == channel_id for profile in registry.get("channels", [])):
        return jsonify({"error": "Channel not found"}), 404
    registry["active_channel_id"] = channel_id
    C.save_channel_registry(registry)
    return jsonify({"saved": True, "active_channel_id": channel_id})


@app.delete("/api/channels/<channel_id>")
def api_delete_channel(channel_id: str):
    registry = C.load_channel_registry()
    profiles = registry.get("channels", [])
    if len(profiles) <= 1:
        return jsonify({"error": "Keep at least one channel profile"}), 400
    remaining = [profile for profile in profiles if profile["id"] != channel_id]
    if len(remaining) == len(profiles):
        return jsonify({"error": "Channel not found"}), 404
    registry["channels"] = remaining
    if registry.get("active_channel_id") == channel_id:
        registry["active_channel_id"] = remaining[0]["id"]
    C.save_channel_registry(registry)
    return jsonify({"saved": True})


VIEWS = ("dashboard", "library", "queue", "analytics", "schedule", "settings")


def _render_app():
    cfg = channel_config()
    return render_template(
        "dashboard.html",
        channel_name=cfg["channel"].get("name", "My Tech Shorts"),
        channel_series=cfg["channel"].get("series_prefix", "INTERVIEW QUESTION"),
    )


@app.get("/")
def index():
    return redirect("/dashboard")


@app.get("/<view>")
@app.get("/<view>/<sub>")
def view_page(view: str, sub: str = ""):
    """Every UI route serves the same shell; the client picks the view from the path, so reload keeps you here."""
    if view not in VIEWS:
        abort(404)
    return _render_app()


@app.get("/api/data")
def api_data():
    cfg = channel_config()
    shorts = shorts_data(cfg)
    queue = load_queue(cfg)
    counts = {status: sum(1 for item in shorts if item["status"] == status) for status in ("draft", "rendered", "approved", "uploaded", "rejected")}
    return jsonify({
        "shorts": shorts,
        "queue": queue,
        "counts": counts,
        "config": {
            "channel": cfg["channel"],
            "writer": cfg["writer"],
            "tts": cfg["tts"],
            "video": cfg["video"],
            "music": cfg["music"],
            "automation": cfg["automation"],
            "youtube": {
                "timezone": cfg["youtube"].get("timezone", "UTC"),
                "publish_times": cfg["youtube"].get("publish_times", []),
                "privacy": cfg["youtube"].get("privacy", "private"),
                "category_id": cfg["youtube"].get("category_id", "28"),
                "channel_name": cfg["youtube"].get("channel_name", ""),
                "channel_id": cfg["youtube"].get("channel_id", ""),
                "made_for_kids": cfg["youtube"].get("made_for_kids", False),
            },
            "writer_provider": cfg["writer"].get("provider", "anthropic"),
            "writer_model": cfg["writer"].get("ollama", {}).get("model", "llama3.1:latest") if cfg["writer"].get("provider") == "ollama" else cfg["writer"].get("anthropic", {}).get("model", "claude-opus-5-5"),
            "provider": cfg["tts"].get("provider", "kokoro"),
            "voice": cfg["tts"].get("kokoro", {}).get("voice", ""),
            "review": cfg.get("review", True),
            "timezone": cfg["youtube"].get("timezone", "UTC"),
            "publish_times": cfg["youtube"].get("publish_times", []),
        },
    })


def find_short(ref: str):
    for folder in all_shorts(channel_config().out_dir):
        if folder.name == ref or folder.name.startswith(ref) or ref.lower() in folder.name.lower():
            return folder
    return None


def probe_video_duration(video_path: Path) -> float:
    try:
        result = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)
        ], capture_output=True, text=True, check=True)
        return round(float(result.stdout.strip()), 1)
    except Exception:
        return 0.0


@app.post("/api/upload-video")
def api_upload_external_video():
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "Video file is required"}), 400
    filename = secure_filename(upload.filename or "")
    if not filename.lower().endswith(".mp4"):
        return jsonify({"error": "Upload an MP4 video file"}), 400

    cfg = channel_config()
    title = str(request.form.get("title", "")).strip()[:100]
    description = str(request.form.get("description", "")).strip()
    tags = [tag.strip().lstrip("#") for tag in str(request.form.get("tags", "")).split(",") if tag.strip()]
    pinned_comment = str(request.form.get("pinned_comment", "")).strip()
    publish_mode = str(request.form.get("publish_mode", "draft")).strip().lower()

    if not title:
        title = Path(filename).stem.replace("-", " ").replace("_", " ").title()
    if not description:
        description = f"{title}\n\n#shorts"

    folder = new_folder(cfg.out_dir, slugify(title))
    video = folder / filename
    upload.save(video)
    duration = probe_video_duration(video)

    thumbnail = folder / "thumbnail.jpg"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(video),
        "-ss", "1", "-frames:v", "1", str(thumbnail)
    ], check=False)

    hashtags = " ".join("#" + tag.replace(" ", "") for tag in tags[:5])
    full_description = description if "#shorts" in description.lower() else f"{description}\n\n#shorts"
    if hashtags:
        full_description = f"{full_description}\n{hashtags}".strip()
    metadata = {
        "title": title[:100], "description": full_description,
        "tags": tags[:20], "pinned_comment": pinned_comment,
    }
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    spec = ShortSpec(title=title[:100], description=full_description, tags=tags[:20],
                     series="UPLOADED SHORT", headline=title[:28],
                     scenes=[{"narration": "", "visual": {"type": "title", "title": title[:100], "subtitle": "Uploaded video"}}])
    spec.save(folder / "spec.json")
    write_status(folder, status="approved" if publish_mode != "draft" else "draft",
                video=video.name, duration=duration, tts="Uploaded video", topic=title)

    job_id = None
    if publish_mode == "publish-now":
        job_id = run_job(cli_args("upload", folder.name, "--now"))
    elif publish_mode == "publish-next":
        job_id = run_job(cli_args("upload", folder.name))

    return jsonify({"saved": True, "folder": folder.name, "video_url": f"/media/{folder.name}/{video.name}", "job_id": job_id})


TRASH_DAYS = 7


def _trash_dir(out_dir: Path) -> Path:
    return out_dir / ".trash"


def _purge_trash(out_dir: Path) -> None:
    """Remove trash entries older than TRASH_DAYS. Only touches direct children of the trash folder."""
    import shutil
    trash = _trash_dir(out_dir)
    if not trash.is_dir():
        return
    for entry in trash.iterdir():
        try:
            when = int(entry.name.rsplit("__", 1)[1])
        except (IndexError, ValueError):
            continue
        if entry.is_dir() and not entry.is_symlink() and time.time() - when > TRASH_DAYS * 86400:
            shutil.rmtree(entry, ignore_errors=True)


def _trash_entry(ref: str):
    """The trash folder named exactly `ref`, or None. Never a fuzzy match, never a path."""
    out_dir = channel_config().out_dir.resolve()
    trash = _trash_dir(out_dir)
    if not ref or ref != Path(ref).name or "__" not in ref:
        return None, out_dir
    entry = trash / ref
    if entry.is_dir() and not entry.is_symlink() and entry.resolve().parent == trash.resolve():
        return entry, out_dir
    return None, out_dir


@app.delete("/api/shorts/<ref>")
def api_delete_short(ref: str):
    """Move one generated video's folder to the Trash (kept 7 days, restorable). Exact folder name only, never a fuzzy match."""
    import shutil
    out_dir = channel_config().out_dir.resolve()
    folder = next((f for f in all_shorts(out_dir) if f.name == ref), None)
    if folder is None or folder.is_symlink() or folder.resolve().parent != out_dir:
        return jsonify({"error": "Video not found"}), 404
    if any(j.get("status") == "running" for j in jobs.values()):
        return jsonify({"error": "A job is running right now. Wait for it to finish, then delete."}), 409
    was = read_status(folder).get("status", "draft")
    trash = _trash_dir(out_dir)
    trash.mkdir(exist_ok=True)
    _purge_trash(out_dir)
    entry = f"{folder.name}__{int(time.time())}"
    try:
        shutil.move(str(folder), str(trash / entry))
    except OSError as exc:
        return jsonify({"error": f"Could not delete: {exc}"}), 500
    return jsonify({"deleted": ref, "was": was, "trash_id": entry, "days": TRASH_DAYS})


def _dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


@app.get("/api/trash")
def api_trash():
    out_dir = channel_config().out_dir.resolve()
    _purge_trash(out_dir)
    trash = _trash_dir(out_dir)
    items = []
    for entry in sorted(trash.iterdir(), reverse=True) if trash.is_dir() else []:
        if not entry.is_dir() or entry.is_symlink() or "__" not in entry.name:
            continue
        name, _, ts = entry.name.rpartition("__")
        try:
            when = int(ts)
        except ValueError:
            continue
        try:
            meta = json.loads((entry / "metadata.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        items.append({"id": entry.name, "name": name, "title": meta.get("title") or name, "deleted": when,
                      "days_left": max(0, TRASH_DAYS - int((time.time() - when) // 86400)), "mb": round(_dir_size(entry) / 1e6, 1),
                      "status": read_status(entry).get("status", "draft")})
    return jsonify({"items": items, "days": TRASH_DAYS})


@app.post("/api/trash/<ref>/restore")
def api_trash_restore(ref: str):
    import shutil
    entry, out_dir = _trash_entry(ref)
    if entry is None:
        return jsonify({"error": "That item is no longer in the Trash"}), 404
    target = out_dir / ref.rpartition("__")[0]
    if target.exists():
        return jsonify({"error": f"A video named {target.name} already exists"}), 409
    shutil.move(str(entry), str(target))
    return jsonify({"restored": target.name})


@app.delete("/api/trash/<ref>")
def api_trash_delete(ref: str):
    """Delete one Trash item for good."""
    import shutil
    entry, _ = _trash_entry(ref)
    if entry is None:
        return jsonify({"error": "That item is no longer in the Trash"}), 404
    shutil.rmtree(entry)
    return jsonify({"deleted": ref})


@app.post("/api/health/scan")
def api_health_scan():
    """Check every rendered video that has not been checked yet (videos made before this feature existed)."""
    from . import health
    cfg = channel_config()
    checked = flagged = 0
    for folder in all_shorts(cfg.out_dir):
        st = read_status(folder)
        video = st.get("video")
        if not video or st.get("health_checked"):
            continue
        issues = health.check(folder / video, float(st.get("duration") or 0), expect_audio=st.get("tts") != "silent")
        write_status(folder, health_checked=True, health_issues=issues)
        checked += 1
        flagged += bool(issues)
    return jsonify({"checked": checked, "flagged": flagged})


@app.post("/api/shorts/<ref>/health")
def api_short_health(ref: str):
    """Check one video again (after re-rendering or fixing it)."""
    from . import health
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    st = read_status(folder)
    if not st.get("video"):
        return jsonify({"error": "Render this video first"}), 400
    issues = health.check(folder / st["video"], float(st.get("duration") or 0), expect_audio=st.get("tts") != "silent")
    write_status(folder, health_checked=True, health_issues=issues)
    return jsonify({"issues": issues})


@app.get("/api/shorts/<ref>/spec")
def api_get_short_spec(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    spec_path = folder / "spec.json"
    if not spec_path.exists():
        return jsonify({"error": "Short specification not found"}), 404
    try:
        spec = ShortSpec.model_validate(json.loads(spec_path.read_text(encoding="utf-8")))
    except Exception as exc:
        return jsonify({"error": f"Invalid Short specification: {exc}"}), 400
    return jsonify(json.loads(spec.model_dump_json(exclude_none=False)))


@app.post("/api/shorts/<ref>/background")
def api_upload_short_background(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "Background image is required"}), 400
    filename = secure_filename(upload.filename or "")
    suffix = Path(filename).suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".webp"):
        return jsonify({"error": "Upload JPG, PNG, or WebP image"}), 400
    scene = max(0, int(request.form.get("scene", "0") or 0))
    assets_dir = folder / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    destination = assets_dir / f"scene_{scene + 1:02d}{suffix}"
    upload.save(destination)
    relative = destination.relative_to(root()).as_posix()
    return jsonify({"saved": True, "file": relative, "filename": destination.name})


@app.post("/api/shorts/<ref>/voice")
def api_upload_short_voice(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "Voice recording is required"}), 400
    filename = secure_filename(upload.filename or "")
    suffix = Path(filename).suffix.lower()
    if suffix not in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".webm"):
        return jsonify({"error": "Upload MP3, WAV, M4A, AAC, OGG, or WebM voice audio"}), 400
    audio_dir = folder / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    destination = audio_dir / f"voice{suffix}"
    upload.save(destination)
    relative = destination.relative_to(root()).as_posix()
    return jsonify({"saved": True, "file": relative, "filename": destination.name})


@app.post("/api/shorts/<ref>/presenter")
def api_upload_short_presenter(ref: str):
    """A short clip of you talking, shown as a looping bubble over the video."""
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "A video clip is required"}), 400
    suffix = Path(secure_filename(upload.filename or "")).suffix.lower()
    if suffix not in (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".jpg", ".jpeg", ".png", ".webp"):
        return jsonify({"error": "Upload a photo (JPG, PNG, WebP) or a clip (MP4, MOV, WebM)"}), 400
    target_dir = folder / "presenter"
    target_dir.mkdir(parents=True, exist_ok=True)
    for old_file in target_dir.glob("you.*"):
        old_file.unlink(missing_ok=True)
    destination = target_dir / f"you{suffix}"
    upload.save(destination)
    if suffix in (".jpg", ".jpeg", ".png", ".webp"):  # a photo: the bubble reacts to the narration
        try:
            from PIL import Image
            with Image.open(destination) as im:
                if min(im.size) < 300:
                    raise ValueError("small")
        except Exception:
            destination.unlink(missing_ok=True)
            return jsonify({"error": "That photo could not be read or is too small. Use one at least 300 px wide."}), 400
        relative = destination.relative_to(root()).as_posix()
        return jsonify({"saved": True, "file": relative, "filename": destination.name, "kind": "photo"})
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                            "-of", "json", str(destination)], capture_output=True, text=True)
    try:
        info = json.loads(probe.stdout)
        seconds = float(info["format"]["duration"])
        info["streams"][0]["width"]
    except Exception:
        destination.unlink(missing_ok=True)
        return jsonify({"error": "That file has no readable video. Upload a clip with you on camera."}), 400
    if seconds > 60:
        destination.unlink(missing_ok=True)
        return jsonify({"error": "Keep the clip under 60 seconds. 5-15 seconds is enough, it loops."}), 400
    relative = destination.relative_to(root()).as_posix()
    return jsonify({"saved": True, "file": relative, "filename": destination.name, "seconds": round(seconds, 1), "kind": "clip"})


@app.post("/api/shorts/<ref>/audio")
def api_upload_short_audio(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "Audio file is required"}), 400
    filename = secure_filename(upload.filename or "")
    suffix = Path(filename).suffix.lower()
    if suffix not in (".mp3", ".wav", ".m4a", ".aac", ".ogg"):
        return jsonify({"error": "Upload MP3, WAV, M4A, AAC, or OGG audio"}), 400
    audio_dir = folder / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    destination = audio_dir / f"custom{suffix}"
    upload.save(destination)
    relative = destination.relative_to(root()).as_posix()
    return jsonify({"saved": True, "file": relative, "filename": destination.name})


@app.put("/api/shorts/<ref>/spec")
def api_save_short_spec(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "JSON specification is required"}), 400
    try:
        spec = ShortSpec.model_validate(payload)
    except Exception as exc:
        return jsonify({"error": f"Invalid Short specification: {exc}"}), 400
    try:
        before = [sc.narration for sc in ShortSpec.load(folder / "spec.json").scenes]
    except Exception:
        before = None
    spec.save(folder / "spec.json")
    if before is not None and before != [sc.narration for sc in spec.scenes] and read_status(folder).get("checked") is not None:
        write_status(folder, checked=None, check_issues=[], check_stale=True)     # the wording changed: the old check no longer applies
    return jsonify({"saved": True, "folder": folder.name})


@app.post("/api/shorts/<ref>/hook")
def api_short_hook(ref: str):
    """Score the opening line as it stands in the editor; with generate=true also ask the writer for stronger ones."""
    from . import hooks
    from .checks import hook_mode
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    p = request.get_json(silent=True) or {}
    narration = str(p.get("narration", ""))[:600]
    cfg = channel_config()
    st = read_status(folder)
    out = {"mode": hook_mode(cfg), **hooks.score(narration), "threshold": hooks.THRESHOLD, "ideas": []}
    if st.get("hook_for") == narration and st.get("hook_ideas"):
        out["ideas"] = st["hook_ideas"]
    if p.get("generate"):
        try:
            spec = ShortSpec.load(folder / "spec.json")
            ideas = hooks.improve(cfg, st.get("topic", ""), [s.narration for s in spec.scenes], narration,
                                  provider=p.get("writer_provider") or cfg["writer"].get("provider", "ollama"))
        except Exception as exc:
            return jsonify({"error": str(exc)[:300]}), 500
        write_status(folder, hook_ideas=ideas, hook_for=narration)
        out["ideas"] = ideas
        out["none_better"] = not ideas
    return jsonify(out)


@app.get("/api/shorts/<ref>/check")
def api_short_check(ref: str):
    from .checks import fact_mode
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    st = read_status(folder)
    return jsonify({"mode": fact_mode(channel_config()), "checked": st.get("checked"), "issues": st.get("check_issues", []),
                    "stale": bool(st.get("check_stale")), "error": st.get("check_error", "")})


def _meta_path(folder: Path) -> Path:
    return folder / "metadata.json"


def _seo_context(ref: str):
    folder = find_short(ref)
    if not folder:
        return None, {}
    st = read_status(folder)
    return folder, {"topic": st.get("topic", ""), "long_form": st.get("aspect", "9:16") != "9:16", "seconds": float(st.get("duration") or 0)}


@app.post("/api/shorts/<ref>/seo")
def api_seo_audit(ref: str):
    """Checklist score for the title, description and tags as they are being edited in the publish dialog."""
    from . import seo
    folder, ctx = _seo_context(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    p = request.get_json(silent=True) or {}
    tags = [str(t) for t in (p.get("tags") or [])][:60]
    return jsonify(seo.audit(str(p.get("title", ""))[:300], str(p.get("description", ""))[:6000], tags, **ctx))


@app.post("/api/shorts/<ref>/seo/titles")
def api_seo_titles(ref: str):
    from . import seo
    folder, ctx = _seo_context(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    p = request.get_json(silent=True) or {}
    cfg = channel_config()
    try:
        titles = seo.title_ideas(cfg, str(p.get("title", ""))[:200], ctx["topic"], str(p.get("description", "")), ctx["long_form"],
                                 provider=p.get("writer_provider") or cfg["writer"].get("provider", "ollama"))
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 500
    return jsonify({"titles": titles})


@app.get("/api/shorts/<ref>/publish-info")
def api_publish_info(ref: str):
    """Everything the publish dialog shows: editable metadata, thumbnail, and scheduling defaults."""
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    cfg = channel_config()
    status = read_status(folder)
    meta = json.loads(_meta_path(folder).read_text(encoding="utf-8")) if _meta_path(folder).exists() else {}
    if not status.get("video"):
        return jsonify({"error": "Render this Short before publishing."}), 400
    from .youtube import next_slot
    taken = [read_status(f)["publish_at"] for f in all_shorts(cfg.out_dir) if read_status(f).get("publish_at")]
    try:
        suggested = next_slot(cfg, taken).strftime("%Y-%m-%dT%H:%M")
    except Exception:
        suggested = ""
    return jsonify({
        "name": folder.name,
        "status": status.get("status"),
        "video_url": f"/media/{folder.name}/{status['video']}",
        "thumbnail_url": _thumb_url(folder),
        "title": meta.get("title", ""),
        "description": meta.get("description", ""),
        "tags": meta.get("tags", []),
        "pinned_comment": meta.get("pinned_comment", ""),
        "timezone": cfg["youtube"].get("timezone", "UTC"),
        "suggested_time": suggested,
        "default_privacy": cfg["youtube"].get("privacy", "private"),
        "made_for_kids": bool(cfg["youtube"].get("made_for_kids", False)),
        "channel": cfg["youtube"].get("channel_name") or cfg["channel"].get("name", ""),
        "youtube_url": status.get("youtube_url"),
    })


def _thumb_url(folder: Path, rel: str = "thumbnail.jpg") -> str | None:
    f = folder / rel
    return f"/media/{folder.name}/{rel}?v={int(f.stat().st_mtime)}" if f.exists() else None


def _thumb_state(folder: Path) -> dict:
    from .thumbnails import OPTIONS
    options = [{"id": "frame", "label": "Video frame", "url": _thumb_url(folder, "thumbnail.auto.jpg")}] if (folder / "thumbnail.auto.jpg").exists() else []
    options += [{"id": k, "label": label, "url": _thumb_url(folder, f"thumbs/{k}.jpg")} for k, label in OPTIONS.items() if (folder / "thumbs" / f"{k}.jpg").exists()]
    try:
        from .thumbnails import rank
        scores = rank(ShortSpec.load(folder / "spec.json"))
        for o in options:
            o["score"] = scores.get(o["id"])
        best = max((o for o in options if o.get("score") is not None), key=lambda o: o["score"], default=None)
        if best:
            best["recommended"] = True
    except Exception:
        pass
    status = read_status(folder)
    return {"current": _thumb_url(folder), "custom": bool(status.get("thumbnail_custom")), "options": options, "aspect": status.get("aspect", "9:16"),
            "published": bool(status.get("youtube_id")), "youtube_url": status.get("youtube_url")}


@app.get("/api/shorts/<ref>/thumbnails")
def api_thumbnails(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    from .thumbnails import generate
    if (folder / "spec.json").exists() and not (folder / "thumbs" / "split.jpg").exists():
        generate(folder, channel_config()["video"].get("font"), channel_config())
    return jsonify(_thumb_state(folder))


@app.post("/api/shorts/<ref>/thumbnails/generate")
def api_generate_thumbnails(ref: str):
    """Rebuild the two suggested covers from the current headline, series and first scene."""
    folder = find_short(ref)
    if not folder or not (folder / "spec.json").exists():
        return jsonify({"error": "Short not found"}), 404
    from .thumbnails import generate
    generate(folder, channel_config()["video"].get("font"), channel_config())
    return jsonify(_thumb_state(folder))


@app.post("/api/shorts/<ref>/thumbnail/youtube")
def api_push_thumbnail(ref: str):
    """Send the current thumbnail to a video that is already published."""
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    vid = read_status(folder).get("youtube_id")
    if not vid:
        return jsonify({"error": "This Short has not been uploaded to YouTube yet."}), 400
    image = folder / "thumbnail.jpg"
    if not image.exists():
        return jsonify({"error": "This Short has no thumbnail yet."}), 400
    if image.stat().st_size > 2 * 1024 * 1024:
        return jsonify({"error": "The thumbnail is over YouTube's 2 MB limit. Pick or upload a smaller image."}), 400
    from .youtube import set_thumbnail
    try:
        set_thumbnail(channel_config(), vid, image)
    except Exception as exc:
        return jsonify({"error": f"YouTube rejected the thumbnail: {str(exc)[:200]}"}), 400
    return jsonify({"updated": True, "youtube_url": read_status(folder).get("youtube_url")})


@app.post("/api/shorts/<ref>/thumbnail")
def api_set_thumbnail(ref: str):
    """Set the thumbnail: form field 'choose' (frame|bold|spotlight) or an uploaded 'file' (JPEG/PNG/WebP, shrunk to 2 MB)."""
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    thumb = folder / "thumbnail.jpg"
    from .thumbnails import ensure_original
    ensure_original(folder)
    choose = request.form.get("choose") or ("frame" if request.form.get("restore") else "")
    if choose:
        source = folder / "thumbnail.auto.jpg" if choose == "frame" else folder / "thumbs" / f"{secure_filename(choose)}.jpg"
        if not source.exists():
            return jsonify({"error": "That thumbnail is not available"}), 400
        thumb.write_bytes(source.read_bytes())
        write_status(folder, thumbnail_custom=choose != "frame", thumbnail_choice=choose)
        return jsonify(_thumb_state(folder))
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Choose an image"}), 400
    from PIL import Image
    try:
        img = Image.open(file.stream).convert("RGB")
    except Exception:
        return jsonify({"error": "That file is not a readable image"}), 400
    img.thumbnail((1920, 1920))
    quality = 92
    while True:
        img.save(thumb, "JPEG", quality=quality)
        if thumb.stat().st_size <= 2 * 1024 * 1024 or quality <= 50:
            break
        quality -= 10
    write_status(folder, thumbnail_custom=True, thumbnail_choice="upload")
    return jsonify(_thumb_state(folder))


@app.post("/api/shorts/<ref>/publish")
def api_publish_short(ref: str):
    """Save the edited metadata, then upload: mode is 'now' (public), 'private', or 'schedule'."""
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    status = read_status(folder)
    if status.get("status") not in ("rendered", "approved"):
        return jsonify({"error": f"Only rendered or approved Shorts can be published (this one is '{status.get('status')}')."}), 400
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title", "")).strip()
    if not title:
        return jsonify({"error": "Title is required"}), 400
    if len(title) > 100:
        return jsonify({"error": "Title must be 100 characters or fewer"}), 400
    description = str(payload.get("description", ""))
    if len(description.encode("utf-8")) > 5000:
        return jsonify({"error": "Description is too long (5000 bytes max)"}), 400
    tags = [str(t).lstrip("#").strip() for t in payload.get("tags", []) if str(t).strip()]
    if sum(len(t) + 1 for t in tags) > 500:
        return jsonify({"error": "Tags are too long (500 characters total)"}), 400
    mode = payload.get("mode")
    args = ["upload", folder.name, "--force"]
    if mode == "now":
        args += ["--privacy", "public"]
    elif mode == "private":
        args += ["--privacy", "private"]
    elif mode == "schedule":
        cfg = channel_config()
        tz = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
        try:
            when = dt.datetime.fromisoformat(str(payload.get("publish_at", ""))).replace(tzinfo=tz)
        except ValueError:
            return jsonify({"error": "Pick a valid publish date and time"}), 400
        if when < dt.datetime.now(tz) + dt.timedelta(minutes=15):
            return jsonify({"error": "Scheduled time must be at least 15 minutes from now"}), 400
        args += ["--at", when.strftime("%Y-%m-%d %H:%M")]
    else:
        return jsonify({"error": "Choose how to publish: now, private or schedule"}), 400
    meta = json.loads(_meta_path(folder).read_text(encoding="utf-8")) if _meta_path(folder).exists() else {}
    meta.update({"title": title, "description": description, "tags": tags,
                 "pinned_comment": str(payload.get("pinned_comment", "")).strip()})
    _meta_path(folder).write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return jsonify({"job_id": run_job(cli_args(*args))})


@app.post("/api/action")
def api_action():
    payload = request.get_json(silent=True) or {}
    action = payload.get("action")
    ref = str(payload.get("ref", "")).strip()

    commands = {
        "approve": ["approve", ref],
        "reject": ["reject", ref],
        "render": ["render", ref],
        "check": ["check", ref],
        "preview": ["preview", ref],
        "publish": ["publish"],
        "youtube_login": ["youtube-login"],
    }
    if action not in commands:
        return jsonify({"error": "Unknown action"}), 400
    if action in ("approve", "reject", "render", "preview", "check") and not ref:
        return jsonify({"error": "Missing Short reference"}), 400

    args = commands[action]
    if action == "render":
        if payload.get("force"):
            args.append("--force")
        if payload.get("tts"):
            args.extend(["--tts", str(payload["tts"])])
        extra, error = _music_args(payload)
        if error:
            return jsonify({"error": error}), 400
        args.extend(extra)
    if action == "reject" and payload.get("reason"):
        args.extend(["--reason", str(payload["reason"])])
    job_id = run_job(cli_args(*args))
    return jsonify({"job_id": job_id})


def _music_args(payload: dict) -> tuple[list[str], str | None]:
    """CLI flags for a per-run music and frame-shape choice, or an error message."""
    args: list[str] = []
    if payload.get("aspect"):
        if payload["aspect"] not in ("9:16", "1:1", "16:9"):
            return [], "Unknown aspect ratio"
        args += ["--aspect", payload["aspect"]]
    music = str(payload.get("music") or "")
    if music.lower() == "none":
        args += ["--music", "none"]
    elif music:
        track = C.ASSETS / "music" / secure_filename(music)
        if not track.is_file():
            return [], "That music track was not found"
        args += ["--music", str(track)]
    if payload.get("music_volume") not in (None, ""):
        try:
            args += ["--music-volume", str(max(0.0, min(float(payload["music_volume"]), 1.0)))]
        except (TypeError, ValueError):
            return [], "Music volume must be a number"
    return args, None


@app.post("/api/create")
def api_create():
    cfg = channel_config()
    payload = request.get_json(silent=True) or {}
    topic = str(payload.get("topic", "")).strip()
    script = str(payload.get("script", "")).strip()
    if script:
        words = len(script.split())
        if words < 15:
            return jsonify({"error": "Your script is too short. Paste at least a couple of sentences."}), 400
        if len(script) > 12000:
            return jsonify({"error": "Your script is too long (12,000 characters max)."}), 400
        topic = topic or " ".join(script.split()[:10]).rstrip(".,;:!?")
    if not topic:
        return jsonify({"error": "Topic is required"}), 400
    writer_provider = payload.get("writer_provider")
    if writer_provider:
        set_writer_provider(writer_provider)
        cfg = channel_config()
    else:
        writer_provider = cfg["writer"].get("provider", "anthropic")
    if writer_provider == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
        return jsonify({"error": "Claude is not configured. Add ANTHROPIC_API_KEY to .env, then restart the Studio."}), 400
    write_only = bool(payload.get("write_only"))  # script first, so it can be reviewed before rendering
    args = ["write" if write_only else "make", topic]
    if script:
        cache = root() / ".script-cache"
        cache.mkdir(exist_ok=True)
        for old in cache.glob("*.txt"):  # pasted scripts are only needed while the job runs
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink(missing_ok=True)
        script_file = cache / f"{uuid.uuid4().hex[:10]}.txt"
        script_file.write_text(script, encoding="utf-8")
        args.extend(["--script-file", str(script_file)])
    if payload.get("notes"):
        args.extend(["--notes", str(payload["notes"])])
    if payload.get("next"):
        args.extend(["--next", str(payload["next"])])
    if payload.get("tts") and not write_only:
        args.extend(["--tts", str(payload["tts"])])
    from .formats import FORMATS
    if payload.get("format") in FORMATS:
        args.extend(["--format", payload["format"]])
    if payload.get("seconds"):
        try:
            args.extend(["--seconds", str(max(10, min(int(payload["seconds"]), 900)))])
        except (TypeError, ValueError):
            return jsonify({"error": "Target length must be a number of seconds"}), 400
    if not write_only:
        extra, error = _music_args(payload)
        if error:
            return jsonify({"error": error}), 400
        args.extend(extra)
    job_id = run_job(cli_args(*args))
    return jsonify({"job_id": job_id})


PRESET_KEYS = {"aspect", "writer", "format", "tts", "seconds", "music", "volume", "review"}


def _presets_file() -> Path:
    return root() / "presets.json"


def _load_presets() -> dict:
    f = _presets_file()
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except ValueError:
        return {}


@app.get("/api/presets")
def api_presets():
    return jsonify(_load_presets().get(current_channel_id(), {}))


@app.post("/api/presets")
def api_save_preset():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()[:40]
    if not name:
        return jsonify({"error": "Give the preset a name"}), 400
    values = {k: v for k, v in (payload.get("values") or {}).items() if k in PRESET_KEYS and isinstance(v, (str, int, float, bool))}
    data = _load_presets()
    data.setdefault(current_channel_id(), {})[name] = values
    _presets_file().write_text(json.dumps(data, indent=2), encoding="utf-8")
    return jsonify(data[current_channel_id()])


@app.delete("/api/presets/<name>")
def api_delete_preset(name: str):
    data = _load_presets()
    data.get(current_channel_id(), {}).pop(name, None)
    _presets_file().write_text(json.dumps(data, indent=2), encoding="utf-8")
    return jsonify(data.get(current_channel_id(), {}))


VOICE_SAMPLE = "Hi there! This is how your Short will sound. Let's learn something new today."


@app.post("/api/voice-sample")
def api_voice_sample():
    """Synthesize one short line with the chosen provider (cached, so repeat plays cost nothing)."""
    import hashlib
    payload = request.get_json(silent=True) or {}
    cfg = channel_config()
    provider = str(payload.get("tts") or cfg["tts"].get("provider", "kokoro")).lower()
    if provider not in ("kokoro", "edge", "openai", "elevenlabs", "myvoice"):
        return jsonify({"error": "This voice option is silent, so there is nothing to play."}), 400
    key = hashlib.md5(json.dumps([provider, cfg["tts"].get(provider), cfg["tts"].get("my_voice") if provider == "myvoice" else None, cfg["tts"].get("speed"), VOICE_SAMPLE], sort_keys=True, default=str).encode()).hexdigest()[:12]
    cache = root() / ".voice-cache"
    cache.mkdir(exist_ok=True)
    out = cache / f"{provider}-{key}.mp3"
    if not out.exists():
        from .tts import get_provider, to_wav
        try:
            wav = cache / f"{provider}-{key}.wav"
            raw = cache / f"{provider}-{key}.raw.wav"
            get_provider(cfg, provider).synthesize(VOICE_SAMPLE, raw)
            to_wav(raw, wav)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", "96k", str(out)], check=True)
            raw.unlink(missing_ok=True)
            wav.unlink(missing_ok=True)
        except Exception as exc:
            return jsonify({"error": f"Could not make a {provider} sample: {str(exc)[:160]}"}), 500
    return jsonify({"url": f"/api/voice-sample/{out.name}"})


@app.get("/api/voice-sample/<path:filename>")
def api_voice_sample_file(filename: str):
    return send_from_directory(root() / ".voice-cache", filename)


# $ per million tokens (input, output). Models not listed get no dollar estimate.
MODEL_PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-sonnet-5-5": (2.0, 10.0),
                "claude-sonnet-5": (2.0, 10.0), "claude-fable-5-2": (8.0, 40.0), "claude-haiku-5-5": (0.10, 0.50)}


def _median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else None


@app.get("/api/estimate")
def api_estimate():
    """Rough time and cost of one run, from this channel's own past runs when there are any."""
    cfg = channel_config()
    seconds = max(10, min(request.args.get("seconds", type=int) or int(cfg["writer"].get("target_seconds", 45)), 900))
    writer = request.args.get("writer") or cfg["writer"].get("provider", "ollama")
    tts = request.args.get("tts") or cfg["tts"].get("provider", "kokoro")
    rows = [read_status(f) for f in all_shorts(cfg.out_dir)]
    ratios = [r["render_seconds"] / r["duration"] for r in rows if r.get("render_seconds") and r.get("duration")]
    writes = [r["write_seconds"] for r in rows if r.get("write_seconds") and r.get("writer") == writer]
    render_ratio = _median(ratios) or 1.5
    write_s = _median(writes) or (25 if writer == "anthropic" else 60)
    render_s = render_ratio * seconds
    out = {"write_s": round(write_s), "render_s": round(render_s), "total_s": round(write_s + render_s),
           "time_basis": {"renders": len(ratios), "writes": len(writes)}, "cost": None, "tts_note": None}
    if writer == "anthropic":
        model = cfg["writer"].get("anthropic", {}).get("model", cfg["writer"].get("model", "claude-opus-5-5"))
        hist = [r for r in rows if r.get("tokens_out") and r.get("target_seconds")]
        per_in = _median([r["tokens_in"] / r["target_seconds"] for r in hist]) if hist else None
        per_out = _median([r["tokens_out"] / r["target_seconds"] for r in hist]) if hist else None
        tin = (per_in or 90) * seconds  # defaults are a guess: prompt plus example script, structured output with thinking
        tout = (per_out or 110) * seconds
        price = MODEL_PRICES.get(model)
        out["cost"] = {"model": model, "tokens_in": round(tin), "tokens_out": round(tout), "usd": round((tin * price[0] + tout * price[1]) / 1e6, 3) if price else None,
                       "basis": len(hist)}
    mine = cfg["tts"].get("my_voice") or {}
    if tts == "myvoice" and mine.get("engine") == "local":
        out["render_s"] = round(render_s + seconds * 14 + 50)  # offline cloning on a CPU runs slower than real time
        out["total_s"] = round(write_s + out["render_s"])
        out["tts_note"] = {"provider": "your cloned voice", "local": True}
    elif tts in ("openai", "elevenlabs", "myvoice"):
        out["tts_note"] = {"provider": "ElevenLabs" if tts == "myvoice" else tts, "characters": round(seconds * 2.6 * 6)}
    return jsonify(out)


ELEVEN_API = "https://api.elevenlabs.io/v1"


def _my_voice_state(cfg) -> dict:
    mine = cfg["tts"].get("my_voice") or None
    from .tts import clone
    ready = bool(mine and (mine.get("voice_id") or (mine.get("engine") == "local" and Path(mine.get("sample") or "/nonexistent").is_file())))
    return {"voice": {"name": mine.get("name"), "engine": mine.get("engine") or "elevenlabs"} if ready else None,
            "key_configured": bool(os.environ.get("ELEVENLABS_API_KEY")), "local_installed": clone.available(),
            "is_default": cfg["tts"].get("provider") == "myvoice"}


def _eleven_error(resp) -> str:
    try:
        detail = resp.json().get("detail")
        return (detail.get("message") if isinstance(detail, dict) else str(detail))[:240]
    except Exception:
        return f"ElevenLabs answered {resp.status_code}"


@app.get("/api/my-voice")
def api_my_voice():
    return jsonify(_my_voice_state(channel_config()))


@app.post("/api/my-voice")
def api_create_my_voice():
    """Clone the speaker of an uploaded sample (ElevenLabs instant cloning) and keep the voice for every video."""
    import requests
    from .tts import clone
    engine = request.form.get("engine") or ("local" if clone.available() else "elevenlabs")
    key = os.environ.get("ELEVENLABS_API_KEY")
    if engine == "local":
        return _create_local_voice()
    if not key:
        return jsonify({"error": "Add ELEVENLABS_API_KEY to .env (a plan with voice cloning), then restart the Studio. Cloning is done by ElevenLabs."}), 400
    if request.form.get("consent") != "1":
        return jsonify({"error": "Confirm that this is your own voice, or that you have the speaker's permission."}), 400
    name = (request.form.get("name") or "My voice").strip()[:40] or "My voice"
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        return jsonify({"error": "Choose at least one audio sample."}), 400
    if len(files) > 5:
        return jsonify({"error": "Use at most 5 sample files."}), 400
    blobs = []
    for f in files:
        data = f.read()
        if len(data) > 10 * 1024 * 1024:
            return jsonify({"error": f"{f.filename} is over 10 MB. Use a shorter sample."}), 400
        blobs.append(("files", (secure_filename(f.filename) or "sample.mp3", data, f.mimetype or "audio/mpeg")))
    try:
        r = requests.post(f"{ELEVEN_API}/voices/add", headers={"xi-api-key": key}, files=blobs, timeout=180,
                          data={"name": f"{name} (Shorts Studio)", "description": "Created from the owner's own sample by Shorts Studio",
                                "remove_background_noise": "true"})
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach ElevenLabs: {str(exc)[:160]}"}), 502
    if not r.ok:
        return jsonify({"error": f"ElevenLabs could not clone this sample: {_eleven_error(r)}"}), 400
    voice_id = r.json().get("voice_id")
    if not voice_id:
        return jsonify({"error": "ElevenLabs did not return a voice."}), 502
    cfg = channel_config()
    old = (cfg["tts"].get("my_voice") or {}).get("voice_id")
    updates = {"tts": {"my_voice": {"voice_id": voice_id, "name": name, "engine": "elevenlabs", "sample": None}}}
    if request.form.get("make_default") == "1":
        updates["tts"].update(provider="myvoice", provider_before_myvoice=cfg["tts"].get("provider") if cfg["tts"].get("provider") != "myvoice" else cfg["tts"].get("provider_before_myvoice", "kokoro"))
    save_config(updates)
    if old and old != voice_id:  # replacing: the previous clone is removed from the account
        try:
            requests.delete(f"{ELEVEN_API}/voices/{old}", headers={"xi-api-key": key}, timeout=30)
        except requests.RequestException:
            pass
    return jsonify(_my_voice_state(channel_config()))


def _create_local_voice():
    """Keep a clean reference clip from the uploaded sample for the free offline cloning engine."""
    import subprocess
    from .tts import clone
    if not clone.available():
        return jsonify({"error": "The free cloning engine is not installed yet. Run: bash scripts/install-voice-clone.sh"}), 400
    if request.form.get("consent") != "1":
        return jsonify({"error": "Confirm that this is your own voice, or that you have the speaker's permission."}), 400
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        return jsonify({"error": "Choose at least one audio sample."}), 400
    name = (request.form.get("name") or "My voice").strip()[:40] or "My voice"
    clone.SAMPLE_DIR.mkdir(exist_ok=True)
    parts = []
    for i, f in enumerate(files[:5]):
        data = f.read()
        if len(data) > 25 * 1024 * 1024:
            return jsonify({"error": f"{f.filename} is too big. Use a sample under 25 MB."}), 400
        part = clone.SAMPLE_DIR / f"part{i}{Path(secure_filename(f.filename)).suffix or '.audio'}"
        part.write_bytes(data)
        parts.append(part)
    target = clone.SAMPLE_DIR / "sample.wav"
    inputs = [x for part in parts for x in ("-i", str(part))]
    chain = "".join(f"[{i}:a]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1,silenceremove=start_periods=1:start_threshold=-45dB,atrim=0:30,aresample=24000,pan=mono|c0=c0[a]"
    run = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", chain, "-map", "[a]", str(target)], capture_output=True, text=True)
    for part in parts:
        part.unlink(missing_ok=True)
    if run.returncode or not target.is_file():
        return jsonify({"error": "Could not read that audio. Try an MP3 or WAV file."}), 400
    length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(target)], capture_output=True, text=True).stdout or 0)
    if length < 5:
        target.unlink(missing_ok=True)
        return jsonify({"error": f"Only {length:.0f}s of speech found. Use at least 10 seconds (20 to 30 is best)."}), 400
    updates = {"tts": {"my_voice": {"engine": "local", "sample": str(target), "name": name, "voice_id": None}}}
    if request.form.get("make_default") == "1":
        before = channel_config()["tts"]
        updates["tts"].update(provider="myvoice", provider_before_myvoice=before.get("provider") if before.get("provider") != "myvoice" else before.get("provider_before_myvoice", "kokoro"))
    save_config(updates)
    return jsonify({**_my_voice_state(channel_config()), "sample_seconds": round(length)})


@app.post("/api/my-voice/default")
def api_my_voice_default():
    """Make the cloned voice the default for every video (or go back to the previous default)."""
    cfg = channel_config()
    if not _my_voice_state(cfg)["voice"]:
        return jsonify({"error": "Create your voice first."}), 400
    if (request.get_json(silent=True) or {}).get("enabled"):
        before = cfg["tts"].get("provider")
        save_config({"tts": {"provider": "myvoice", "provider_before_myvoice": before if before != "myvoice" else cfg["tts"].get("provider_before_myvoice", "kokoro")}})
    else:
        save_config({"tts": {"provider": cfg["tts"].get("provider_before_myvoice") or "kokoro"}})
    return jsonify(_my_voice_state(channel_config()))


@app.delete("/api/my-voice")
def api_delete_my_voice():
    """Forget the cloned voice and delete it from the ElevenLabs account."""
    import requests
    cfg = channel_config()
    mine = cfg["tts"].get("my_voice") or {}
    voice_id = mine.get("voice_id")
    if mine.get("sample"):
        Path(mine["sample"]).unlink(missing_ok=True)
    warning = None
    if voice_id and os.environ.get("ELEVENLABS_API_KEY"):
        try:
            r = requests.delete(f"{ELEVEN_API}/voices/{voice_id}", headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}, timeout=30)
            if not r.ok and r.status_code != 404:
                warning = f"The voice could not be deleted from ElevenLabs ({_eleven_error(r)}). Remove it there manually."
        except requests.RequestException:
            warning = "Could not reach ElevenLabs to delete the voice. Remove it there manually."
    updates = {"tts": {"my_voice": {"voice_id": None, "sample": None, "name": None, "engine": None}}}
    if cfg["tts"].get("provider") == "myvoice":
        updates["tts"]["provider"] = cfg["tts"].get("provider_before_myvoice") or "kokoro"
    save_config(updates)
    return jsonify({**_my_voice_state(channel_config()), "warning": warning})


@app.get("/api/create-options")
def api_create_options():
    """Choices for the generate dialog: formats, background tracks."""
    from .formats import ORDER
    tracks = sorted(p.name for p in (C.ASSETS / "music").glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg"))
    return jsonify({"formats": ORDER, "music": [{"file": t, "name": Path(t).stem.replace("-", " ").title()} for t in tracks]})


@app.get("/api/music/<path:filename>")
def api_music_file(filename: str):
    return send_from_directory(C.ASSETS / "music", filename)


@app.post("/api/run")
def api_run():
    cfg = channel_config()
    payload = request.get_json(silent=True) or {}
    writer_provider = payload.get("writer_provider") or cfg["writer"].get("provider", "anthropic")
    if writer_provider:
        set_writer_provider(writer_provider)
    if writer_provider == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
        return jsonify({"error": "Claude is not configured. Add ANTHROPIC_API_KEY to .env, then restart the Studio."}), 400
    count = max(1, min(int(payload.get("count", 1) or 1), 10))
    args = ["run", "--count", str(count)]
    if payload.get("tts"):
        args.extend(["--tts", str(payload["tts"])])
    job_id = run_job(cli_args(*args))
    return jsonify({"job_id": job_id})


@app.get("/api/jobs/<job_id>")
def api_job(job_id: str):
    if job_id not in jobs:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(jobs[job_id])


@app.get("/api/settings")
def api_settings():
    cfg = channel_config()
    secrets = {
        "anthropic_configured": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "openai_configured": bool(os.environ.get("OPENAI_API_KEY")),
        "elevenlabs_configured": bool(os.environ.get("ELEVENLABS_API_KEY")),
    }
    youtube = cfg.path("youtube", "token_file")
    client_secrets = cfg.path("youtube", "client_secrets")
    return jsonify({
        "channel": cfg["channel"], "writer": cfg["writer"], "tts": cfg["tts"],
        "video": cfg["video"], "music": cfg["music"], "automation": cfg["automation"],
        "brand": brand.settings(cfg), "checks": {"fact_check": fact_mode(cfg), "hook": hook_mode(cfg)},
        "youtube": {
            "channel_name": cfg["youtube"].get("channel_name", ""),
            "channel_id": cfg["youtube"].get("channel_id", ""),
            "timezone": cfg["youtube"].get("timezone", "UTC"),
            "publish_times": cfg["youtube"].get("publish_times", []),
            "privacy": cfg["youtube"].get("privacy", "private"),
            "category_id": cfg["youtube"].get("category_id", "28"),
            "made_for_kids": cfg["youtube"].get("made_for_kids", False),
            "connected": youtube.exists(), "client_configured": client_secrets.exists(),
        }, "secrets": secrets,
    })


@app.post("/api/settings")
def api_save_settings():
    updates = request.get_json(silent=True) or {}
    registry = C.load_channel_registry()
    active_id = registry.get("active_channel_id", "default")
    for profile in registry.get("channels", []):
        if profile["id"] == active_id:
            if updates.get("channel", {}).get("name"):
                profile["name"] = updates["channel"]["name"]
            if updates.get("youtube"):
                profile["youtube_channel_name"] = updates["youtube"].get("channel_name", profile.get("youtube_channel_name", ""))
                profile["youtube_channel_id"] = updates["youtube"].get("channel_id", profile.get("youtube_channel_id", ""))
            C.save_channel_registry(registry)
            break
    save_config(updates)
    return jsonify({"saved": True})


@app.get("/api/queue")
def api_queue():
    cfg = channel_config()
    topics_file = cfg.path("topics_file") if cfg.get("topics_file") else root() / "topics.yaml"
    topics_file.parent.mkdir(parents=True, exist_ok=True)
    all_topics = yaml.safe_load(topics_file.read_text(encoding="utf-8")) if topics_file.exists() else {"topics": []}
    return jsonify({"queue": load_queue(cfg), "all_topics": all_topics})


@app.post("/api/queue")
def api_add_queue():
    payload = request.get_json(silent=True) or {}
    topic = str(payload.get("topic", "")).strip()
    if not topic:
        return jsonify({"error": "Topic is required"}), 400
    cfg = channel_config()
    path = cfg.path("topics_file") if cfg.get("topics_file") else root() / "topics.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = data or {"topics": []}
    data.setdefault("topics", []).append({"topic": topic, **({"notes": str(payload["notes"])} if payload.get("notes") else {})})
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return jsonify({"saved": True})


@app.post("/api/queue/suggest")
def api_suggest_topics():
    """Ask the writer for new topic ideas (not saved until the user adds them)."""
    cfg = channel_config()
    payload = request.get_json(silent=True) or {}
    count = max(1, min(int(payload.get("count") or 5), 10))
    provider = payload.get("writer_provider") or cfg["writer"].get("provider", "ollama")
    path = cfg.path("topics_file") if cfg.get("topics_file") else root() / "topics.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    existing = [t.get("topic", "") if isinstance(t, dict) else str(t) for t in (data or {}).get("topics", [])]
    existing += [read_status(f).get("topic", "") for f in all_shorts(cfg.out_dir)]
    existing += [s["title"] for s in shorts_data(cfg)]
    from . import insights as ins
    from .writer import suggest_topics
    analysis = channel_insights(cfg) if payload.get("use_data", True) else {"ready": False, "reason": "Channel data was switched off."}
    try:
        ideas = suggest_topics(cfg, count, [e for e in dict.fromkeys(existing) if e], str(payload.get("theme", "")).strip()[:200], provider,
                               performance=ins.brief(analysis))
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 500
    return jsonify({"suggestions": ideas, "provider": provider, "data_used": bool(analysis.get("ready")), "data_note": analysis.get("reason", "")})


@app.delete("/api/queue/<int:index>")
def api_delete_queue(index: int):
    cfg = channel_config()
    path = cfg.path("topics_file") if cfg.get("topics_file") else root() / "topics.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {"topics": []}
    items = data.get("topics", [])
    if index < 0 or index >= len(items):
        return jsonify({"error": "Topic not found"}), 404
    items.pop(index)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return jsonify({"saved": True})


@app.post("/api/youtube-login")
def api_youtube_login():
    cfg = channel_config()
    token = cfg.path("youtube", "token_file")
    token.unlink(missing_ok=True)
    secrets = cfg.path("youtube", "client_secrets")
    if not secrets.exists():
        return jsonify({
            "error": "Missing this channel's OAuth JSON. Upload a Google Desktop OAuth client JSON in YouTube settings first.",
            "setup_required": True,
        }), 400
    job_id = run_job(cli_args("youtube-login"))
    return jsonify({"job_id": job_id})


@app.post("/api/youtube/oauth-file")
def api_upload_youtube_oauth():
    upload = request.files.get("file")
    if not upload:
        return jsonify({"error": "OAuth JSON file is required"}), 400
    if not upload.filename.lower().endswith(".json"):
        return jsonify({"error": "Select a JSON file downloaded from Google Cloud"}), 400

    try:
        data = json.loads(upload.read().decode("utf-8"))
        client = data.get("installed") or data.get("web")
        if not client:
            raise ValueError("not OAuth client JSON")
        if not client.get("client_id") or not client.get("client_secret"):
            raise ValueError("missing OAuth credentials")
        if data.get("installed") is None:
            raise ValueError("create a Desktop app OAuth client, not Web application")
    except Exception:
        return jsonify({"error": "Invalid file. Download OAuth client JSON for an Installed/Desktop application."}), 400

    cfg = channel_config()
    destination = cfg.path("youtube", "client_secrets")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return jsonify({"saved": True, "filename": destination.name})


@app.get("/api/analytics")
def api_analytics():
    cfg = channel_config()
    shorts = shorts_data(cfg)
    status_counts = {status: sum(1 for item in shorts if item["status"] == status) for status in ("draft", "rendered", "approved", "uploaded", "rejected")}
    total_duration = sum(float(item.get("duration") or 0) for item in shorts)
    return jsonify({
        "total_shorts": len(shorts), "total_duration": round(total_duration, 1),
        "uploaded": status_counts["uploaded"], "approved": status_counts["approved"],
        "rendered": status_counts["rendered"], "status_counts": status_counts,
        "queue_remaining": len(load_queue(cfg)), "recent": shorts[:8],
    })


@app.get("/api/schedule-status")
def api_schedule_status():
    """When the automation runs next, mirroring scheduler_loop: once a day, on the exact minute, in the channel's time zone."""
    cfg = channel_config()
    automation = cfg.get("automation", {})
    tz = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
    now = dt.datetime.now(tz)
    out = {"enabled": bool(automation.get("enabled")), "count": int(automation.get("count", 1)),
           "time": str(automation.get("schedule_time", "09:00")), "timezone": str(tz), "now": now.timestamp(),
           "studio_started": STARTED_AT}
    try:
        at = dt.time.fromisoformat(out["time"])
    except ValueError:
        return jsonify({**out, "enabled": False, "error": "Invalid time"})
    ran_today = scheduler_last_run.get(current_channel_id()) == f"{current_channel_id()}:{now.strftime('%Y-%m-%d')}"
    today = dt.datetime.combine(now.date(), dt.time(at.hour, at.minute), tzinfo=tz)
    nxt = today
    if ran_today or now.replace(second=0, microsecond=0) > today:
        nxt = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time(at.hour, at.minute), tzinfo=tz)
    out.update(next_run=nxt.timestamp(), next_label=nxt.strftime("%a %d %b, %H:%M"), ran_today=ran_today)
    return jsonify(out)


def scheduler_loop():
    while True:
        try:
            registry = C.load_channel_registry()
            for profile in registry.get("channels", []):
                channel_id = profile["id"]
                cfg = C.load_for_channel(channel_id)
                automation = cfg.get("automation", {})
                if not automation.get("enabled"):
                    continue
                timezone = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
                now = dt.datetime.now(timezone)
                scheduled = dt.time.fromisoformat(str(automation.get("schedule_time", "09:00")))
                key = f"{channel_id}:{now.strftime('%Y-%m-%d')}"
                if now.strftime("%H:%M") == scheduled.strftime("%H:%M") and scheduler_last_run.get(channel_id) != key:
                    registry["active_channel_id"] = channel_id
                    C.save_channel_registry(registry)
                    scheduler_last_run[channel_id] = key
                    count = max(1, min(int(automation.get("count", 1)), 10))
                    args = ["run", "--count", str(count)]
                    if automation.get("auto_publish"):
                        save_config({"review": False})
                    run_job(cli_args(*args))
        except Exception:
            pass
        time.sleep(30)


threading.Thread(target=scheduler_loop, daemon=True, name="autoshorts-scheduler").start()


def _logo_file() -> Path:
    return C.ASSETS / "brand" / f"{current_channel_id()}-logo.png"


@app.get("/brand-logo")
def brand_logo():
    f = _logo_file()
    if not f.exists():
        abort(404)
    return send_from_directory(f.parent, f.name, max_age=0)


@app.post("/api/brand/logo")
def api_brand_logo_upload():
    from PIL import Image
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Choose an image"}), 400
    data = file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        return jsonify({"error": "Logo must be 2 MB or smaller"}), 400
    try:
        import io
        im = Image.open(io.BytesIO(data))
        im.load()
        im = im.convert("RGBA")
    except Exception:
        return jsonify({"error": "That file is not a readable PNG, JPG or WebP image"}), 400
    im.thumbnail((600, 600))
    f = _logo_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    im.save(f, "PNG")
    save_config({"brand": {"logo": str(f.relative_to(C.ROOT))}})
    return jsonify({"saved": True})


@app.delete("/api/brand/logo")
def api_brand_logo_delete():
    f = _logo_file()
    if f.exists() and f.parent == C.ASSETS / "brand":
        f.unlink()
    save_config({"brand": {"logo": ""}})
    return jsonify({"deleted": True})


BACKUP_FILES = ("channels.yaml", "config.yaml", "topics.yaml")
BACKUP_DIRS = ("topics", "assets/brand")
BACKUP_MAX = 25 * 1024 * 1024


def _backup_members() -> list[tuple[Path, str]]:
    """Settings only: never tokens, client secrets or .env, and never the videos themselves."""
    out = [(C.ROOT / n, n) for n in BACKUP_FILES if (C.ROOT / n).is_file()]
    for d in BACKUP_DIRS:
        base = C.ROOT / d
        if base.is_dir():
            out += [(f, f.relative_to(C.ROOT).as_posix()) for f in sorted(base.rglob("*")) if f.is_file()]
    return out


def _backup_zip() -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("backup.json", json.dumps({"app": "channel-studio", "made": dt.datetime.now().isoformat(timespec="seconds")}))
        for f, name in _backup_members():
            z.write(f, name)
    return buf.getvalue()


def _backup_allowed(name: str) -> bool:
    if name == "backup.json" or name in BACKUP_FILES:
        return True
    parts = Path(name).parts
    return (name.startswith(("topics/", "assets/brand/")) and ".." not in parts and not name.startswith("/")
            and not name.endswith("/"))


@app.get("/api/backup")
def api_backup_download():
    from flask import Response
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    return Response(_backup_zip(), mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="channel-studio-settings-{stamp}.zip"'})


@app.post("/api/backup/restore")
def api_backup_restore():
    import io
    import zipfile
    if any(j.get("status") == "running" for j in jobs.values()):
        return jsonify({"error": "A job is running. Wait for it to finish, then restore."}), 409
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Choose a backup .zip"}), 400
    data = file.read(BACKUP_MAX + 1)
    if len(data) > BACKUP_MAX:
        return jsonify({"error": "That file is too large to be a settings backup"}), 400
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        if "backup.json" not in names:
            return jsonify({"error": "This is not a Channel Studio backup"}), 400
        bad = [n for n in names if not _backup_allowed(n)]
        if bad:
            return jsonify({"error": "The backup holds files that are not settings: " + ", ".join(bad[:3])}), 400
        if sum(i.file_size for i in z.infolist()) > 4 * BACKUP_MAX:
            return jsonify({"error": "The backup is too large once unpacked"}), 400
        for n in ("channels.yaml", "config.yaml"):
            if n in names:
                yaml.safe_load(z.read(n))
    except (zipfile.BadZipFile, yaml.YAMLError):
        return jsonify({"error": "The backup is damaged or has an invalid settings file"}), 400
    keep = C.ROOT / ".backups"
    keep.mkdir(exist_ok=True)
    before = keep / f"before-restore-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    before.write_bytes(_backup_zip())
    restored = []
    for n in names:
        if n == "backup.json":
            continue
        dest = C.ROOT / n
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(z.read(n))
        restored.append(n)
    return jsonify({"restored": restored, "previous": before.name})


@app.get("/media/<folder>/<path:filename>")
def media(folder: str, filename: str):
    directory = channel_config().out_dir / folder
    return send_from_directory(directory, filename)


def serve(host: str = "127.0.0.1", port: int = 5050, debug: bool = False):
    if not password_configured() and host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing to listen on a public interface without ADMIN_PASSWORD_HASH set in .env "
                         "(generate one with: python -m autoshorts.auth)")
    app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
