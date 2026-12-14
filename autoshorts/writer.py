"""Script writer: topic -> ShortSpec, using the Claude API with structured output."""
from __future__ import annotations

import os
from pathlib import Path

from .config import ROOT
from .spec import ShortSpec

SYSTEM = """You write faceless YouTube Shorts that explain backend, database and system-design \
concepts for software engineers and interview candidates. Every Short is an animated diagram \
with an AI voiceover and word-by-word captions.

Rules for a great Short:
- Total narration {words_lo}-{words_hi} words (about {seconds} seconds at a brisk pace). 6-9 scenes.
- Scene 1 is a hook in under 3 seconds: a provocative interview question, a surprising number, or a pain point. Never start with "In this video".
- One idea per scene, 1-2 short sentences. Plain spoken English, no jargon without explaining it, no emojis, no markdown in narration.
- Wrap 1-3 key words per scene in *stars* (e.g. "every request hits the *database.*"); they light up yellow in captions.
- Show, don't tell: pick the visual template that animates the idea. Reuse the same flow nodes across consecutive scenes so the diagram evolves (add a node, change a badge, mark one down) instead of starting over.
- Flow diagrams: 2-5 nodes, labels 1-2 words. Omit x/y for a simple left-to-right row; use x/y (0..1) for fan-out layouts such as one load balancer to three servers.
- Finish with an "outro" scene: a one-line rule of thumb in narration, plus a cta like "Follow for #{next_ep}: <next topic>".
- Be technically accurate. Use realistic numbers.

Visual templates (set visual.type and only the fields that template uses):
- title: title, subtitle, color
- chat: speaker, message, spinner (bool) or value+label
- flow: nodes[{{label, sub, color, x, y}}], edges[{{src, dst}}] (default is a chain), packets, reply, highlight, overload, down, badges[{{node, text, color}}], optional value+label footer stat
- stat: value (e.g. "2 ms", "1000x", "99.99%"), label, heading, color
- list: heading, items (max 5, each under 40 chars), style check|cross|number
- versus: left_title, right_title, left_items, right_items (max 5 rows, each under 18 chars)
- code: heading, code (max 10 lines, under 38 chars each)
- outro: title or items, cta
Colors: blue, green, purple, yellow, red, grey.

Here is an example of an excellent spec:
{example}
"""


def _write_spec_ollama(settings: dict, system: str, user: str) -> ShortSpec:
    import json
    import requests

    base_url = settings.get("base_url", "http://127.0.0.1:11434").rstrip("/")
    try:
        response = requests.post(
            f"{base_url}/api/chat",
            json={
                "model": settings.get("model", "llama3.1:latest"),
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "stream": False,
                "format": ShortSpec.model_json_schema(),
                "options": {"temperature": 0.7},
            },
            timeout=int(settings.get("timeout", 900)),
        )
        response.raise_for_status()
    except requests.ConnectionError as exc:
        raise RuntimeError("Ollama is not running. Start it with `ollama serve` and try again.") from exc
    except requests.Timeout as exc:
        raise RuntimeError("Ollama took too long to generate the script. Try a smaller model or try again.") from exc

    content = response.json().get("message", {}).get("content", "")
    if not content:
        raise RuntimeError("Ollama returned no script output.")
    try:
        return ShortSpec.model_validate_json(content)
    except Exception:
        start = content.find("{")
        end = content.rfind("}")
        if start >= 0 and end > start:
            try:
                return ShortSpec.model_validate_json(content[start:end + 1])
            except Exception:
                pass
        raise RuntimeError("Ollama returned invalid script JSON. Try again or switch to a larger model.")


def write_spec(topic: str, cfg: dict, episode: int, notes: str = "", next_topic: str = "") -> ShortSpec:
    import anthropic

    wc = cfg["writer"]
    provider = wc.get("provider", "anthropic")
    seconds = int(wc.get("target_seconds", 45))
    example = (ROOT / "examples" / "load-balancer.json").read_text(encoding="utf-8")
    system = SYSTEM.format(words_lo=int(seconds * 2.4), words_hi=int(seconds * 2.9), seconds=seconds,
                           next_ep=episode + 1, example=example)
    prefix = cfg["channel"].get("series_prefix", "INTERVIEW QUESTION")
    user = (f"Write Short #{episode} about: {topic}\n"
            f"Use series label \"{prefix} #{episode}\".\n"
            + (f"Notes from the creator: {notes}\n" if notes else "")
            + (f"The next episode will be about: {next_topic}\n" if next_topic else "")
            + "Return only valid JSON matching the provided ShortSpec schema.")

    if provider == "ollama":
        return _write_spec_ollama(wc["ollama"], system, user)

    anthropic_settings = wc.get("anthropic", {})
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "Claude is not configured. Set ANTHROPIC_API_KEY in /home/prodip/automation/yt-autoshorts/.env "
            "and restart the Studio, or export ANTHROPIC_API_KEY in your shell."
        )

    client = anthropic.Anthropic()
    kwargs = dict(
        model=anthropic_settings.get("model", wc.get("model", "claude-opus-5-5")),
        max_tokens=16000,
        output_config={"effort": anthropic_settings.get("effort", wc.get("effort", "medium"))},
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=ShortSpec,
    )
    try:
        resp = client.beta.messages.parse(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except anthropic.BadRequestError as exc:
        message = str(exc)
        if "credit balance is too low" in message.lower():
            raise RuntimeError(
                "Anthropic rejected the request because your API credit balance is too low. "
                "Add credits or upgrade billing in Plans & Billing, then try again."
            ) from exc
        try:
            resp = client.messages.parse(**kwargs)
        except anthropic.BadRequestError as fallback_exc:
            fallback_message = str(fallback_exc)
            if "credit balance is too low" in fallback_message.lower():
                raise RuntimeError(
                    "Anthropic rejected the request because your API credit balance is too low. "
                    "Add credits or upgrade billing in Plans & Billing, then try again."
                ) from fallback_exc
            raise
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined this topic: {getattr(resp, 'stop_details', None)}")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Script was cut off (max_tokens). Try again or shorten the topic.")
    spec = resp.parsed_output
    if spec is None:
        raise RuntimeError("Claude returned no structured spec.")
    return ShortSpec.model_validate(spec.model_dump())


def save_draft(spec: ShortSpec, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "spec.json"
    spec.save(p)
    return p
