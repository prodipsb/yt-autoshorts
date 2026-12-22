"""The opening line decides whether a viewer stays. This scores it and, when it is weak, asks the writer for stronger ones.

The score is a checklist of what usually makes an opening work (a question, a number, a pain point, speaking to "you", short and
direct) and what usually kills it (greetings, "in this video", a long wind-up). It is a guide, not a prediction of retention.
"""
from __future__ import annotations

import re

from .spec import plain

WEAK_START = re.compile(r"^\s*(in this (video|short)|this video|today,? (we|i|let)|hello|hi\b|hey\b|welcome|what'?s up|let'?s (talk|learn|dive|get)|"
                        r"so[, ]|okay[, ]|ok[, ]|have you ever wondered|in today)", re.I)
FILLER_START = re.compile(r"^\s*(did you know( that)?|do you know|ever wonder)", re.I)
PAIN = re.compile(r"\b(never|stop|mistake|wrong|crash|crashes|slow|slower|breaks?|broke|fail|fails|failed|why|secret|nobody|most|only|"
                  r"lose|losing|cost|bug|down|dies|killed|waste|danger|risk|without)\b", re.I)
YOU = re.compile(r"\b(you|your|you'?re|you'?ll)\b", re.I)
NUMBER = re.compile(r"\d|\b(one|two|three|four|five|ten|hundred|thousand|million|billion|zero|half|double|10x|x)\b", re.I)
THRESHOLD = 70


def first_sentence(text: str) -> str:
    t = plain(text).strip()
    m = re.search(r"[.!?]", t)
    return (t[:m.end()] if m else t).strip()


def score(narration: str) -> dict:
    """{score: 0-100, tips: [str]} for the first spoken line (about the first 3 seconds, roughly 8 words)."""
    line = first_sentence(narration)
    words = line.split()
    head = " ".join(words[:9])
    s, tips = 50, []
    if not words:
        return {"score": 0, "tips": ["There is no opening line."]}
    if WEAK_START.search(line):
        s -= 35
        tips.append("It starts with a greeting or “in this video”. Viewers swipe away before the point arrives. Start with the problem or the surprise.")
    elif FILLER_START.search(line):
        s -= 8
        tips.append("“Did you know…” is a weak, overused start. Say the surprising thing directly.")
    if "?" in line[:90]:
        s += 18
    else:
        tips.append("A direct question makes the viewer answer in their head and keeps them watching.")
    if NUMBER.search(head):
        s += 14
    else:
        tips.append("A concrete number in the first few words (“10x traffic”, “2 ms”) makes it feel real.")
    if PAIN.search(line):
        s += 10
    else:
        tips.append("Name the pain or the risk: what breaks, what it costs, what people get wrong.")
    if YOU.search(line):
        s += 8
    n = len(words)
    if n <= 9:
        s += 8
    elif n > 18:
        s -= 15
        tips.append(f"The first sentence is {n} words. Aim for 12 or fewer so the point lands within 3 seconds.")
    elif n > 14:
        s -= 8
        tips.append(f"The first sentence is {n} words. Shorter lands faster.")
    return {"score": max(0, min(100, s)), "tips": tips[:4]}


def improve(cfg, topic: str, narrations: list[str], current: str, count: int = 3, provider: str | None = None) -> list[dict]:
    """Stronger alternatives for the first line, best first. Each is {text, score}; only ones that beat the current score are kept."""
    from pydantic import BaseModel, Field
    from .seo import _ask

    class Hooks(BaseModel):
        hooks: list[str] = Field(description="Alternative opening lines")

    base = score(current)["score"]
    system = ("You write the first spoken line of a short YouTube video about software engineering. It must hook within 3 seconds: "
              "a surprising number, a provocative question, or a pain point. 14 words or fewer, plain spoken English, speaks to the viewer, "
              "no greeting, never “in this video”, no emojis. Wrap 1-2 key words in *stars*. Only claim what the rest of the script supports.")
    ctx = "\n".join(f"{i + 1}. {plain(n)}" for i, n in enumerate(narrations[:4]))
    user = (f"Topic: {topic or 'n/a'}\nThe script's first scenes:\n{ctx}\n\nCurrent opening: {plain(current)}\n"
            f"Write {count + 2} different opening lines, each a different style. Return only JSON.")
    res = _ask(cfg, system, user, Hooks, provider)
    seen, out = {plain(current).strip().lower()}, []
    for h in res.hooks:
        h = re.sub(r"\s+", " ", h).strip().strip('"')
        if not h or h.lower() in seen or len(h.split()) > 22:
            continue
        seen.add(h.lower())
        out.append({"text": h, "score": score(h)["score"]})
    out = [o for o in out if o["score"] > base]
    out.sort(key=lambda o: -o["score"])
    return out[:count]
