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
            creds = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES).run_local_server(port=0)
        token.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def login(cfg) -> str:
    yt = _service(cfg)
    ch = yt.channels().list(part="snippet", mine=True).execute()
    items = ch.get("items") or []
    return items[0]["snippet"]["title"] if items else "(no channel found on this account)"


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


def upload(cfg, folder: Path, video: Path, publish_at: dt.datetime | None, log=print) -> str:
    from googleapiclient.http import MediaFileUpload

    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    yc = cfg["youtube"]
    status = {"privacyStatus": yc.get("privacy", "private"),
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
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        st, resp = req.next_chunk()
        if st:
            log(f"    uploaded {int(st.progress() * 100)}%")
    vid = resp["id"]
    if meta.get("pinned_comment"):
        try:
            yt.commentThreads().insert(part="snippet", body={"snippet": {
                "videoId": vid, "topLevelComment": {"snippet": {"textOriginal": meta["pinned_comment"]}}}}).execute()
            log("    posted comment (pin it from YouTube Studio; the API can't pin)")
        except Exception as e:  # comments can be disabled until publish
            log(f"    could not post comment yet: {e}")
    return vid
