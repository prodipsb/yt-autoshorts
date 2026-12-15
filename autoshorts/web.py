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

from flask import Flask, jsonify, render_template, request, send_from_directory

from . import config as C
from .pipeline import all_shorts, read_status


app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

jobs: dict[str, dict] = {}
scheduler_last_run: str | None = None


def root() -> Path:
    return C.ROOT


def save_config(updates: dict) -> dict:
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
    topics_file = root() / "topics.yaml"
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


@app.get("/")
def index():
    cfg = C.load()
    return render_template(
        "dashboard.html",
        channel_name=cfg["channel"].get("name", "My Tech Shorts"),
        channel_series=cfg["channel"].get("series_prefix", "INTERVIEW QUESTION"),
    )


@app.get("/api/data")
def api_data():
    cfg = C.load()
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
    if action == "reject" and payload.get("reason"):
        args.extend(["--reason", str(payload["reason"])])
    job_id = run_job(cli_args(*args))
    return jsonify({"job_id": job_id})


@app.post("/api/create")
def api_create():
    cfg = C.load()
    payload = request.get_json(silent=True) or {}
    topic = str(payload.get("topic", "")).strip()
    if not topic:
        return jsonify({"error": "Topic is required"}), 400
    writer_provider = payload.get("writer_provider")
    if writer_provider:
        set_writer_provider(writer_provider)
        cfg = C.load()
    else:
        writer_provider = cfg["writer"].get("provider", "anthropic")
    if writer_provider == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
        return jsonify({"error": "Claude is not configured. Add ANTHROPIC_API_KEY to .env, then restart the Studio."}), 400
    args = ["make", topic]
    if payload.get("notes"):
        args.extend(["--notes", str(payload["notes"])])
    if payload.get("next"):
        args.extend(["--next", str(payload["next"])])
    if payload.get("tts"):
        args.extend(["--tts", str(payload["tts"])])
    job_id = run_job(cli_args(*args))
    return jsonify({"job_id": job_id})


@app.post("/api/run")
def api_run():
    cfg = C.load()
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
    cfg = C.load()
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
    save_config(updates)
    return jsonify({"saved": True})


@app.get("/api/queue")
def api_queue():
    cfg = C.load()
    return jsonify({"queue": load_queue(cfg), "all_topics": yaml.safe_load((root() / "topics.yaml").read_text(encoding="utf-8")) if (root() / "topics.yaml").exists() else {"topics": []}})


@app.post("/api/queue")
def api_add_queue():
    payload = request.get_json(silent=True) or {}
    topic = str(payload.get("topic", "")).strip()
    if not topic:
        return jsonify({"error": "Topic is required"}), 400
    path = root() / "topics.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = data or {"topics": []}
    data.setdefault("topics", []).append({"topic": topic, **({"notes": str(payload["notes"])} if payload.get("notes") else {})})
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return jsonify({"saved": True})


@app.delete("/api/queue/<int:index>")
def api_delete_queue(index: int):
    path = root() / "topics.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {"topics": []}
    items = data.get("topics", [])
    if index < 0 or index >= len(items):
        return jsonify({"error": "Topic not found"}), 404
    items.pop(index)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return jsonify({"saved": True})


@app.post("/api/youtube-login")
def api_youtube_login():
    cfg = C.load()
    token = cfg.path("youtube", "token_file")
    token.unlink(missing_ok=True)
    secrets = cfg.path("youtube", "client_secrets")
    if not secrets.exists():
        return jsonify({
            "error": "Missing client_secret.json. Upload the Google Desktop OAuth JSON in YouTube settings first.",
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

    cfg = C.load()
    destination = cfg.path("youtube", "client_secrets")
    destination.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return jsonify({"saved": True, "filename": destination.name})


@app.get("/api/analytics")
def api_analytics():
    cfg = C.load()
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
    global scheduler_last_run
    while True:
        try:
            cfg = C.load()
            automation = cfg.get("automation", {})
            if automation.get("enabled"):
                timezone = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
                now = dt.datetime.now(timezone)
                scheduled = dt.time.fromisoformat(str(automation.get("schedule_time", "09:00")))
                key = now.strftime("%Y-%m-%d")
                if now.strftime("%H:%M") == scheduled.strftime("%H:%M") and scheduler_last_run != key:
                    scheduler_last_run = key
                    count = max(1, min(int(automation.get("count", 1)), 10))
                    args = ["run", "--count", str(count)]
                    if automation.get("auto_publish"):
                        cfg["review"] = False
                        save_config({"review": False})
                    run_job(cli_args(*args))
        except Exception:
            pass
        time.sleep(30)


threading.Thread(target=scheduler_loop, daemon=True, name="autoshorts-scheduler").start()


@app.get("/media/<folder>/<path:filename>")
def media(folder: str, filename: str):
    directory = C.load().out_dir / folder
    return send_from_directory(directory, filename)


def serve(host: str = "127.0.0.1", port: int = 5050, debug: bool = False):
    app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
