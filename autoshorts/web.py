from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import yaml

from flask import Flask, jsonify, render_template, request, send_from_directory

from . import config as C
from .pipeline import all_shorts, read_status


app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

jobs: dict[str, dict] = {}


def root() -> Path:
    return C.ROOT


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
        "index.html",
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


@app.get("/media/<folder>/<path:filename>")
def media(folder: str, filename: str):
    directory = C.load().out_dir / folder
    return send_from_directory(directory, filename)


def serve(host: str = "127.0.0.1", port: int = 5050, debug: bool = False):
    app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
