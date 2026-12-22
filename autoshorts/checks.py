"""Quality gates: repetition, variety, pacing and an optional AI fact-check."""
from __future__ import annotations

import difflib
import json
import re
import datetime as dt
from pathlib import Path

from .spec import ShortSpec, plain


def _text(spec: ShortSpec) -> str:
    return " ".join(plain(s.narration).lower() for s in spec.scenes)


def lint(spec: ShortSpec, others: list[ShortSpec]) -> list[str]:
    """Return human-readable problems. Empty list = good to go."""
    out = []
    mine = _text(spec)
    for o in others:
        r = difflib.SequenceMatcher(None, mine, _text(o)).ratio()
        if r > 0.6:
            out.append(f"Narration is {r:.0%} similar to '{o.title}' - too repetitive (YouTube 'inauthentic content' risk).")
        if o.title.strip().lower() == spec.title.strip().lower():
            out.append(f"Same title as an earlier video: '{o.title}'.")
    types = [s.visual.type for s in spec.scenes]
    if len(types) > 4 and max(types.count(t) for t in set(types)) / len(types) > 0.8 and len({
            (s.visual.animal, s.visual.obj) for s in spec.scenes if s.visual.type in ("animals3d",)}) < 3:
        out.append("Visuals are nearly identical in every scene - vary animals/objects/layout.")
    out.extend(visual_mismatches(spec))
    sents = [x.strip() for x in re.split(r"[.!?]+", mine) if x.strip()]
    if sents and len(set(sents)) / len(sents) < 0.45:
        out.append("Many repeated sentences. A chorus is fine, but add more new content.")
    if len(spec.scenes) < 6:
        out.append("Fewer than 6 scenes - too thin for a lesson.")
    words = len(mine.split())
    if words < 60:
        out.append(f"Only {words} words of narration - add more teaching content.")
    if re.search(r"\b(subscribe|like and)\b", mine) and mine.count("subscribe") > 1:
        out.append("Too many subscribe asks.")
    return out


def visual_mismatches(spec: ShortSpec) -> list[str]:
    """Scenes whose picture does not show what the narration names (e.g. a parrot for 'see a rainbow')."""
    from .icons import match_icons
    out = []
    for i, sc in enumerate(spec.scenes, 1):
        v = sc.visual
        if v.type not in ("animals3d", "picture"):
            continue
        text = plain(sc.narration).lower()
        head = (v.heading or "").lower()
        wanted = match_icons(head, text, limit=3)
        if v.type == "picture":
            shown = set(v.icons or [])
            if wanted and not (shown & set(wanted)):
                out.append(f"Scene {i}: narration is about {', '.join(wanted)} but the picture shows {', '.join(shown) or 'nothing'}.")
            elif not wanted and shown <= {"sparkles", "question"} and i not in (1, len(spec.scenes)):
                out.append(f"Scene {i}: nothing concrete to show for '{head or text[:30]}' - rephrase or pick a picture.")
        elif wanted:
            named = {v.animal, v.obj} - {None}
            if not (named & set(wanted)) and not re.search(r"\b(number|count|color|colour|shape)", text):
                out.append(f"Scene {i}: narration is about {', '.join(wanted)} but the scene shows a {v.obj or v.animal}.")
    return out


def load_others(out_dir: Path, skip: Path | None = None) -> list[ShortSpec]:
    res = []
    for p in sorted(out_dir.glob("*/spec.json")):
        if skip and p.parent == skip:
            continue
        try:
            res.append(ShortSpec.load(p))
        except Exception:
            pass
    return res


def uploads_today(out_dir: Path, tz) -> int:
    n, today = 0, dt.datetime.now(tz).date()
    for p in out_dir.glob("*/status.json"):
        try:
            st = json.loads(p.read_text())
        except Exception:
            continue
        if st.get("status") == "uploaded" and str(st.get("updated", ""))[:10] == str(today):
            n += 1
    return n


FACT_PROMPT = """You are a strict fact-checker and pronunciation checker for a preschool video.
Read the script and list ONLY real problems: wrong facts (e.g. wrong animal sound, colour, count, spelling of a
letter), counting mistakes, words a text-to-speech voice would mispronounce, and anything unsafe or scary.
Reply as JSON: {{"ok": true|false, "issues": ["..."]}}. Be concise.

SCRIPT:
{script}"""


TECH_FACT_PROMPT = """You are a strict technical reviewer for a YouTube video about software engineering, databases and system design.
Read the script. List ONLY clear errors a senior engineer would object to:
- wrong facts (protocols, ports, HTTP status codes, complexity, what a tool or algorithm actually does)
- numbers, latencies or sizes that are unrealistic or contradict each other
- claims stated as absolute that are not ("always", "never", "X is faster than Y") without the condition that makes them true
- a diagram, stat or list on screen that does not match what the narration says
- advice that is dangerous or outdated
Do NOT flag style, simplification that is fine for a short video, or anything you are not sure about.
Reply as JSON: {{"ok": true|false, "issues": ["Scene N: what is wrong -> what is correct"]}}. Be concise. If there are no clear errors reply {{"ok": true, "issues": []}}.

SCRIPT (narration, then what is shown on screen):
{script}"""


def _shown(v) -> str:
    bits = []
    if v.nodes:
        bits.append("diagram: " + " -> ".join(n.label for n in v.nodes))
    if v.value:
        bits.append(f"stat: {v.value} {v.label or ''}".strip())
    if v.items:
        bits.append("list: " + "; ".join(v.items))
    if v.left_items or v.right_items:
        bits.append(f"{v.left_title}: {', '.join(v.left_items or [])} | {v.right_title}: {', '.join(v.right_items or [])}")
    if v.code:
        bits.append("code: " + v.code.replace("\n", " / ")[:200])
    if v.message:
        bits.append("chat: " + v.message)
    return (v.type + (" (" + "; ".join(bits) + ")" if bits else ""))


def is_kids(cfg) -> bool:
    return bool(cfg["channel"].get("kids", False)) or str(cfg["writer"].get("style", "")).lower() == "3d"


def fact_check(spec: ShortSpec, cfg: dict) -> dict:
    import os
    import requests
    if is_kids(cfg):
        script = "\n".join(f"{i + 1}. {plain(s.narration)}  [visual: {s.visual.animal or s.visual.obj or s.visual.type} x{s.visual.count or 1}]"
                           for i, s in enumerate(spec.scenes))
        prompt = FACT_PROMPT.format(script=script)
    else:
        script = "\n".join(f"Scene {i + 1}: {plain(s.narration)}\n   on screen: {_shown(s.visual)}" for i, s in enumerate(spec.scenes))
        prompt = TECH_FACT_PROMPT.format(script=script)
    wc = cfg["writer"]
    if wc.get("provider") == "ollama":
        o = wc["ollama"]
        r = requests.post(o.get("base_url", "http://127.0.0.1:11434").rstrip("/") + "/api/chat", json={
            "model": o.get("model"), "stream": False, "format": "json", "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt}]}, timeout=int(o.get("timeout", 900)))
        r.raise_for_status()
        txt = r.json()["message"]["content"]
    else:
        import anthropic
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        m = anthropic.Anthropic().messages.create(
            model=wc.get("anthropic", {}).get("model", "claude-opus-5-5"), max_tokens=1500,
            messages=[{"role": "user", "content": prompt}])
        txt = m.content[0].text
    a, b = txt.find("{"), txt.rfind("}")
    try:
        res = json.loads(txt[a:b + 1])
        res["issues"] = [str(i) for i in res.get("issues", []) if str(i).strip()]
        res["ok"] = bool(res.get("ok", not res["issues"])) and not res["issues"]
        return res
    except Exception:
        return {"ok": False, "unreadable": True, "issues": ["Fact-checker returned unreadable output: " + txt[:200]]}


def fact_mode(cfg) -> str:
    """off | warn | block: what a failed fact-check does. Default block: no render until the script is fixed or you override."""
    m = str((cfg.get("checks") or {}).get("fact_check", "block")).lower()
    return m if m in ("off", "warn", "block") else "block"


def hook_mode(cfg) -> str:
    """off | suggest | auto: what to do with a weak opening line. suggest keeps your script and offers stronger lines in the review."""
    m = str((cfg.get("checks") or {}).get("hook", "suggest")).lower()
    return m if m in ("off", "suggest", "auto") else "suggest"
