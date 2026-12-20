"""YouTube Data API v3 upload with scheduled publishing.

One-time setup (see README): create an OAuth "Desktop app" client in Google
Cloud, download it as client_secret.json into this folder, run
`python -m autoshorts youtube-login` once and sign in in the browser.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"]


def _service(cfg):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    yc = cfg["youtube"]
    token = cfg.path("youtube", "token_file")
    secrets = cfg.path("youtube", "client_secrets")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not secrets.exists():
                raise RuntimeError(f"Missing {secrets.name}. Follow 'Connect YouTube' in README.md.")
            flow = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES)
            channel_name = yc.get("channel_name") or yc.get("channel_id") or "this channel"
            creds = flow.run_local_server(
                port=0,
                authorization_prompt_message=f"Authorize YouTube for {channel_name}.",
                open_browser=True,
                prompt="select_account consent",
                include_granted_scopes="true",
                timeout_seconds=300,
            )
        token.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def login(cfg) -> str:
    yt = _service(cfg)
    ch = yt.channels().list(part="snippet", mine=True, maxResults=50).execute()
    items = ch.get("items") or []
    if not items:
        raise RuntimeError("No YouTube channel was found for this Google account.")

    names = [item["snippet"]["title"] for item in items]
    target_name = str(cfg["youtube"].get("channel_name", "")).strip().lower()
    target_id = str(cfg["youtube"].get("channel_id", "")).strip()

    selected = None
    if target_id:
        selected = next((item for item in items if item["id"] == target_id), None)
    elif target_name:
        selected = next((item for item in items if item["snippet"]["title"].strip().lower() == target_name), None)

    if target_name or target_id:
        if selected is None:
            raise RuntimeError(
                f"Configured target channel was not found. Visible channels: {', '.join(names)}. "
                "Switch the active YouTube channel to Codetones, then connect again."
            )
    else:
        selected = items[0]

    title = selected["snippet"]["title"]
    channel_id = selected["id"]

    config_path = cfg.path("youtube") if False else None
    return f"{title} ({channel_id})"


def next_slot(cfg, taken: list[str]) -> dt.datetime:
    """Next free publish time from youtube.publish_times, at most one per slot."""
    yc = cfg["youtube"]
    tz = ZoneInfo(yc.get("timezone", "UTC"))
    now = dt.datetime.now(tz) + dt.timedelta(minutes=30)
    taken_set = {dt.datetime.fromisoformat(t).astimezone(tz).replace(second=0, microsecond=0) for t in taken}
    times = sorted(dt.time.fromisoformat(x) for x in yc.get("publish_times", ["18:00"]))
    day = now.date()
    for _ in range(400):
        for tm in times:
            cand = dt.datetime.combine(day, tm, tz)
            if cand > now and cand not in taken_set:
                return cand
        day += dt.timedelta(days=1)
    raise RuntimeError("No free publish slot found")


def upload(cfg, folder: Path, video: Path, publish_at: dt.datetime | None, log=print, privacy: str | None = None) -> str:
    from googleapiclient.http import MediaFileUpload

    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    yc = cfg["youtube"]
    status = {"privacyStatus": privacy or yc.get("privacy", "private"),
              "selfDeclaredMadeForKids": bool(yc.get("made_for_kids", False))}
    if publish_at is not None:
        status["privacyStatus"] = "private"  # required by YouTube for scheduled videos
        status["publishAt"] = publish_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    body = {
        "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": str(yc.get("category_id", "28"))},
        "status": status,
    }
    yt = _service(cfg)

    target_name = str(cfg["youtube"].get("channel_name", "")).strip().lower()
    target_id = str(cfg["youtube"].get("channel_id", "")).strip()
    if target_name or target_id:
        channel_response = yt.channels().list(part="snippet", mine=True, maxResults=50).execute()
        channels = channel_response.get("items") or []
        active = next((item for item in channels if (target_id and item["id"] == target_id) or (target_name and item["snippet"]["title"].strip().lower() == target_name)), None)
        if active is None:
            names = [item["snippet"]["title"] for item in channels]
            raise RuntimeError(
                f"Target channel not active. Switch YouTube to {cfg['youtube'].get('channel_name') or target_id}, "
                f"reauthorize, then try again. Visible channels: {', '.join(names) or 'none'}"
            )

    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        st, resp = req.next_chunk()
        if st:
            log(f"    uploaded {int(st.progress() * 100)}%")
    vid = resp["id"]
    thumb = folder / "thumbnail.jpg"
    if thumb.exists():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
            log("    thumbnail set")
        except Exception as e:  # custom thumbnails need a verified channel
            log(f"    could not set thumbnail: {e}")
    if meta.get("pinned_comment"):
        try:
            yt.commentThreads().insert(part="snippet", body={"snippet": {
                "videoId": vid, "topLevelComment": {"snippet": {"textOriginal": meta["pinned_comment"]}}}}).execute()
            log("    posted comment (pin it from YouTube Studio; the API can't pin)")
        except Exception as e:  # comments can be disabled until publish
            log(f"    could not post comment yet: {e}")
    return vid
