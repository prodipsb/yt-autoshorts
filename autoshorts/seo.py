"""Search and click-through checks for a video's title, description and tags, plus AI title alternatives.

The audit is a checklist of widely used YouTube practices (front-loaded keyword, readable length, 3-5 hashtags, chapters on long
videos, tag limits). It is NOT YouTube's ranking and cannot promise views; it catches avoidable mistakes before publishing.
"""
from __future__ import annotations

import json
import os
import re

STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "how", "what", "why", "is", "are", "do", "does", "you",
        "your", "it", "its", "vs", "from", "by", "at", "as", "this", "that", "be", "can", "keep", "make"}
SEVERITY = {"error": 22, "warn": 8, "tip": 0}


def keywords(*texts: str) -> list[str]:
    """Significant lowercase words from the topic or headline, in order, without duplicates."""
    out: list[str] = []
    for t in texts:
        for w in re.findall(r"[A-Za-z0-9+#.]{2,}", (t or "").lower()):
            w = w.strip(".")
            if w and w not in STOP and w not in out:
                out.append(w)
    return out


def _caps_ratio(text: str) -> float:
    words = [w for w in re.findall(r"[A-Za-z]{2,}", text)]
    return sum(1 for w in words if w.isupper()) / len(words) if words else 0.0


def audit(title: str, description: str, tags: list[str], *, topic: str = "", long_form: bool = False, seconds: float = 0) -> dict:
    """{score, issues:[{level, area, text}]}. Levels: error (fix it), warn (should fix), tip (optional polish)."""
    title, description = (title or "").strip(), (description or "").strip()
    tags = [t.strip() for t in tags or [] if t.strip()]
    kws = keywords(topic) or keywords(title)
    out: list[dict] = []

    def add(level, area, text):
        out.append({"level": level, "area": area, "text": text})

    # ---- title
    n = len(title)
    if not title:
        add("error", "Title", "The title is empty.")
    else:
        if n > 100:
            add("error", "Title", f"{n} characters. YouTube allows 100 at most.")
        elif n > 70:
            add("warn", "Title", f"{n} characters. Titles over about 70 are cut off in search and on phones.")
        elif n < 20:
            add("warn", "Title", f"Only {n} characters. A little more detail helps people (and search) know what it is about.")
        head = title[:40].lower()
        if kws and not any(k in head for k in kws[:4]):
            add("warn", "Title", f"The main subject (“{kws[0]}”) is not in the first 40 characters. Front-load it: that part is read first.")
        if _caps_ratio(title) > 0.5 and len(title.split()) > 2:
            add("warn", "Title", "Mostly ALL CAPS reads as shouting and tends to lower trust.")
        if len(re.findall(r"[!?]", title)) > 2 or re.search(r"[!?]{2,}", title):
            add("warn", "Title", "Too much punctuation (!!! or ???).")
        if not re.search(r"\d|\?|\bvs\b|how|why|what|mistake|never|stop|secret|fast", title, re.I):
            add("tip", "Title", "No hook: a number, a question, or a clear promise (“How…”, “3 mistakes…”) usually earns more clicks.")

    # ---- description
    if len(description) < 100:
        add("warn", "Description", f"Only {len(description)} characters. Write 2-3 sentences saying what the video covers, with the topic's key words.")
    if kws and not any(k in description[:150].lower() for k in kws[:4]):
        add("warn", "Description", "The first 150 characters (the part shown before “more”) do not mention the main subject.")
    hashtags = re.findall(r"(?<!\w)#\w+", description)
    if len(hashtags) > 15:
        add("error", "Description", f"{len(hashtags)} hashtags. YouTube ignores all of them when there are more than 15.")
    elif len(hashtags) > 5:
        add("warn", "Description", f"{len(hashtags)} hashtags. 3 to 5 is the sweet spot; the first three show above the title.")
    elif len(hashtags) < 3 and description:
        add("tip", "Description", "Add 3 to 5 relevant #hashtags.")
    if not long_form and not re.search(r"#shorts", description, re.I):
        add("warn", "Description", "A Short should have #shorts in the description.")
    if long_form and seconds > 180 and not re.search(r"(^|\n)\s*0?0:00", description):
        add("warn", "Description", "Videos over 3 minutes should list chapters starting at 0:00 (viewers can jump, and Google can show key moments).")

    # ---- tags
    if len(tags) < 5:
        add("warn", "Tags", f"{len(tags)} tag(s). Use 5 to 12 that match what people would type.")
    if len(tags) > 15:
        add("warn", "Tags", f"{len(tags)} tags. Past about 15 they add nothing and can look spammy.")
    chars = sum(len(t) + 1 for t in tags)
    if chars > 500:
        add("error", "Tags", f"Tags total {chars} characters. YouTube accepts 500 at most.")
    low = [t.lower().lstrip("#") for t in tags]
    if len(set(low)) < len(low):
        add("warn", "Tags", "Some tags are duplicates.")
    if kws and tags and not any(kws[0] in t for t in low):
        add("tip", "Tags", f"Add a tag for the main subject (“{kws[0]}”).")

    score = max(0, 100 - sum(SEVERITY[i["level"]] for i in out))
    return {"score": score, "issues": out}


# ------------------------------------------------------------------ AI title alternatives
def _ask(cfg, system: str, user: str, schema, provider: str | None = None):
    wc = cfg["writer"]
    provider = provider or wc.get("provider", "ollama")
    if provider == "ollama":
        import requests
        o = wc.get("ollama", {})
        try:
            r = requests.post(f"{o.get('base_url', 'http://127.0.0.1:11434').rstrip('/')}/api/chat", json={
                "model": o.get("model", "llama3.1:latest"), "stream": False, "format": schema.model_json_schema(), "options": {"temperature": 0.8},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=int(o.get("timeout", 900)))
            r.raise_for_status()
        except requests.ConnectionError as exc:
            raise RuntimeError("Ollama is not running. Start it with `ollama serve` and try again.") from exc
        return schema.model_validate_json(r.json().get("message", {}).get("content", "{}"))
    import anthropic
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("Claude is not configured. Add ANTHROPIC_API_KEY to .env, then restart the Studio.")
    a = wc.get("anthropic", {})
    resp = anthropic.Anthropic().messages.parse(model=a.get("model", wc.get("model", "claude-opus-5-5")), max_tokens=2000, system=system,
                                                messages=[{"role": "user", "content": user}], output_format=schema)
    if resp.parsed_output is None:
        raise RuntimeError("Claude returned no titles. Try again.")
    return resp.parsed_output


def title_ideas(cfg, title: str, topic: str, description: str, long_form: bool, count: int = 5, provider: str | None = None) -> list[str]:
    from pydantic import BaseModel, Field

    class Titles(BaseModel):
        titles: list[str] = Field(description="Alternative YouTube titles")

    kw = keywords(topic, title)
    system = ("You write YouTube titles for a software engineering channel. Each title: under 70 characters, puts the main subject in the "
              "first 40 characters, makes one clear promise, is honest about what the video delivers, no ALL CAPS, no more than one emoji. "
              "Vary the hook: a number, a question, a how-to, a contrast, a common mistake.")
    user = (f"Current title: {title}\nTopic: {topic or title}\nKey words to keep near the start: {', '.join(kw[:3]) or 'n/a'}\n"
            f"Format: {'long video' if long_form else 'YouTube Short'}\nWhat it covers: {description[:300]}\n"
            f"Write {count} different alternative titles. Do not repeat the current title. Return only JSON.")
    res = _ask(cfg, system, user, Titles, provider)
    seen, out = {title.strip().lower()}, []
    for t in res.titles:
        t = re.sub(r"\s+", " ", t).strip().strip('"')
        if t and len(t) <= 100 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:count]
