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

from . import config as C
from .auth import init_auth, password_configured
from .pipeline import all_shorts, new_folder, read_status, write_status
from .spec import ShortSpec, slugify


app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
init_auth(app)

jobs: dict[str, dict] = {}
scheduler_last_run: dict[str, str] = {}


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
    spec.save(folder / "spec.json")
    return jsonify({"saved": True, "folder": folder.name})


def _meta_path(folder: Path) -> Path:
    return folder / "metadata.json"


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
    return {"current": _thumb_url(folder), "custom": bool(read_status(folder).get("thumbnail_custom")), "options": options}


@app.get("/api/shorts/<ref>/thumbnails")
def api_thumbnails(ref: str):
    folder = find_short(ref)
    if not folder:
        return jsonify({"error": "Short not found"}), 404
    if not (folder / "thumbs" / "bold.jpg").exists() and (folder / "spec.json").exists():
        from .thumbnails import generate
        generate(folder, channel_config()["video"].get("font"))
    return jsonify(_thumb_state(folder))


@app.post("/api/shorts/<ref>/thumbnails/generate")
def api_generate_thumbnails(ref: str):
    """Rebuild the two suggested covers from the current headline, series and first scene."""
    folder = find_short(ref)
    if not folder or not (folder / "spec.json").exists():
        return jsonify({"error": "Short not found"}), 404
    from .thumbnails import generate
    generate(folder, channel_config()["video"].get("font"))
    return jsonify(_thumb_state(folder))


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
        write_status(folder, thumbnail_custom=choose != "frame")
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
    write_status(folder, thumbnail_custom=True)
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
        "preview": ["preview", ref],
        "publish": ["publish"],
        "youtube_login": ["youtube-login"],
    }
    if action not in commands:
        return jsonify({"error": "Unknown action"}), 400
    if action in ("approve", "reject", "render", "preview") and not ref:
        return jsonify({"error": "Missing Short reference"}), 400

    args = commands[action]
    if action == "render":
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
    """CLI flags for a per-run music choice, or an error message."""
    args: list[str] = []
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
            args.extend(["--seconds", str(max(10, min(int(payload["seconds"]), 180)))])
        except (TypeError, ValueError):
            return jsonify({"error": "Target length must be a number of seconds"}), 400
    if not write_only:
        extra, error = _music_args(payload)
        if error:
            return jsonify({"error": error}), 400
        args.extend(extra)
    job_id = run_job(cli_args(*args))
    return jsonify({"job_id": job_id})


PRESET_KEYS = {"writer", "format", "tts", "seconds", "music", "volume", "review"}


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
    if provider not in ("kokoro", "edge", "openai", "elevenlabs"):
        return jsonify({"error": "This voice option is silent, so there is nothing to play."}), 400
    key = hashlib.md5(json.dumps([provider, cfg["tts"].get(provider), cfg["tts"].get("speed"), VOICE_SAMPLE], sort_keys=True, default=str).encode()).hexdigest()[:12]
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
    seconds = max(10, min(request.args.get("seconds", type=int) or int(cfg["writer"].get("target_seconds", 45)), 180))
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
    if tts in ("openai", "elevenlabs"):
        out["tts_note"] = {"provider": tts, "characters": round(seconds * 2.6 * 6)}
    return jsonify(out)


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
    from .writer import suggest_topics
    try:
        ideas = suggest_topics(cfg, count, [e for e in dict.fromkeys(existing) if e], str(payload.get("theme", "")).strip()[:200], provider)
    except Exception as exc:
        return jsonify({"error": str(exc)[:300]}), 500
    return jsonify({"suggestions": ideas, "provider": provider})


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


@app.get("/media/<folder>/<path:filename>")
def media(folder: str, filename: str):
    directory = channel_config().out_dir / folder
    return send_from_directory(directory, filename)


def serve(host: str = "127.0.0.1", port: int = 5050, debug: bool = False):
    if not password_configured() and host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing to listen on a public interface without ADMIN_PASSWORD_HASH set in .env "
                         "(generate one with: python -m autoshorts.auth)")
    app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
