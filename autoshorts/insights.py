"""What is actually working on the channel: views per day for each upload, joined with what this studio knows about it.

The numbers come from the YouTube channel stats cache (fetched once a day). Local video folders add the format, shape and
length each video was made with, so the brief can say "quizzes beat lessons" instead of only listing titles.
"""
from __future__ import annotations

import datetime as dt
import statistics

MIN_AGE_DAYS = 3        # a video younger than this has not had time to show what it can do
MAX_AGE_DAYS = 180      # older uploads were made in another era of the channel; their lifetime views/day say little about today
MIN_VIDEOS = 3          # fewer eligible videos than this and any conclusion is noise
EARLY = 8               # below this many videos the result is only a weak signal
MIN_GROUP = 2           # a format / length group needs at least this many videos to be mentioned


def _age_days(published: str, now: dt.datetime) -> float:
    try:
        t = dt.datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return max(0.0, (now - t).total_seconds() / 86400)


def _bucket(seconds: float) -> str:
    return "under 30s" if seconds < 30 else "30-45s" if seconds < 45 else "45-60s" if seconds < 60 else "over 60s"


def analyse(videos: list[dict], local: dict[str, dict], now: dt.datetime | None = None) -> dict:
    """videos: [{id,title,published,views,duration}] from YouTube. local: {youtube_id: {format, aspect, topic}}.

    Returns {"ready": bool, "reason": str, "top": [...], "weak": [...], "by_format": {...}, "by_length": {...}, "by_kind": {...}}.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = []
    for v in videos or []:
        age = _age_days(v.get("published", ""), now)
        if age < MIN_AGE_DAYS or age > MAX_AGE_DAYS:
            continue
        loc = local.get(v["id"], {})
        secs = float(v.get("duration") or loc.get("duration") or 0)
        rows.append({"id": v["id"], "title": v.get("title", ""), "views": int(v.get("views", 0)), "age_days": round(age, 1),
                     "vpd": round(v.get("views", 0) / max(age, 1.0), 2), "seconds": secs,
                     "format": loc.get("format") or "", "mine": bool(loc), "kind": ("short" if loc.get("aspect", "9:16") == "9:16" else "long") if loc else ("short" if 0 < secs <= 60 else "long")})
    if len(rows) < MIN_VIDEOS:
        return {"ready": False, "reason": f"Only {len(rows)} upload(s) from the last {MAX_AGE_DAYS} days are at least {MIN_AGE_DAYS} days old, so there is not enough to judge yet. Suggestions use the channel profile only.",
                "top": [], "weak": [], "by_format": {}, "by_length": {}, "by_kind": {}, "median_vpd": 0}
    rows.sort(key=lambda r: r["vpd"], reverse=True)
    med = statistics.median(r["vpd"] for r in rows)

    def groups(key, items):
        g: dict[str, list[float]] = {}
        for r in items:
            k = key(r)
            if k:
                g.setdefault(k, []).append(r["vpd"])
        return {k: {"videos": len(v), "median_vpd": round(statistics.median(v), 2)} for k, v in g.items() if len(v) >= MIN_GROUP}

    return {"ready": True, "reason": "", "median_vpd": round(med, 2), "count": len(rows), "early": len(rows) < EARLY,
            "top": rows[:5], "weak": rows[-3:][::-1] if len(rows) >= 8 else [],
            "by_format": groups(lambda r: r["format"], rows),
            "by_length": groups(lambda r: _bucket(r["seconds"]) if r["seconds"] else "", rows),
            "by_kind": groups(lambda r: r["kind"], rows)}


def brief(a: dict) -> str:
    """The analysis as plain text for the topic-suggestion prompt. Empty when there is not enough data."""
    if not a.get("ready"):
        return ""
    lines = [f"Channel performance (views per day since upload; the typical video gets {a['median_vpd']}/day, {a['count']} videos judged):"]
    if a.get("early"):
        lines.append(f"(Only {a['count']} videos: a weak signal. Use it as a hint, not a rule.)")
    lines.append("BEST:")
    for r in a["top"]:
        tag = f" [{r['format']}]" if r["format"] else ""
        lines.append(f"- {r['title']}{tag}: {r['vpd']}/day")
    if a["weak"]:
        lines.append("WEAKEST:")
        for r in a["weak"]:
            lines.append(f"- {r['title']}: {r['vpd']}/day")
    for label, key in (("Format", "by_format"), ("Length", "by_length"), ("Shorts vs long", "by_kind")):
        if a[key]:
            lines.append(f"{label} (median views/day): " + ", ".join(f"{k} {v['median_vpd']} ({v['videos']} videos)" for k, v in
                                                                        sorted(a[key].items(), key=lambda kv: -kv[1]["median_vpd"])))
    return "\n".join(lines)


def local_index(statuses) -> dict[str, dict]:
    """{youtube_id: {format, aspect, duration, topic}} for every uploaded video made in this studio."""
    out = {}
    for st in statuses:
        if st.get("youtube_id"):
            out[st["youtube_id"]] = {"format": st.get("format") or "", "aspect": st.get("aspect", "9:16"),
                                     "duration": st.get("duration") or 0, "topic": st.get("topic", "")}
    return out
