"""Command line interface.  Run `python -m autoshorts --help`."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import config as C
from .pipeline import all_shorts, build, new_folder, read_status, write_status
from .spec import ShortSpec, slugify


def _find(cfg, ref: str) -> Path:
    p = Path(ref)
    if p.is_file() and p.name == "spec.json":
        return p.parent
    if p.is_dir() and (p / "spec.json").exists():
        return p
    hits = [f for f in all_shorts(cfg.out_dir) if f.name.startswith(ref) or ref.lower() in f.name]
    if len(hits) == 1:
        return hits[0]
    sys.exit(f"Couldn't find a single Short matching '{ref}'. Try `list`." if not hits else
             f"'{ref}' matches several: {', '.join(h.name for h in hits)}")


def _episode(cfg) -> int:
    return len(all_shorts(cfg.out_dir)) + int(cfg["channel"].get("episode_offset", 0)) + 1


# ------------------------------------------------------------------ commands
def cmd_setup_voice(cfg, a):
    from .tts.kokoro import download_models
    print("Downloading the free Kokoro voice model (~120 MB, one time):")
    download_models(cfg)
    print("Ready. Try:  python -m autoshorts render examples/load-balancer.json")


def cmd_voices(cfg, a):
    from .tts import get_provider
    for v in get_provider(cfg, a.tts).voices():
        print(v)


class FactCheckBlocked(RuntimeError):
    """The script has fact-check problems and the channel is set to block rendering."""


def _auto_fact_check(cfg, spec, folder):
    """Run the AI fact-check right after a script is written, so the problems are visible before any rendering time is spent."""
    from .checks import fact_check, fact_mode
    if fact_mode(cfg) == "off":
        return
    print("  fact-checking the script...")
    try:
        res = fact_check(spec, cfg)
    except Exception as exc:  # a missing key or offline model must not lose the script
        print(f"  fact-check could not run: {exc}")
        write_status(folder, check_error=str(exc))
        return
    issues = res.get("issues", [])
    write_status(folder, checked=not issues, check_issues=issues, check_error="")
    print("  FACT-CHECK:", "OK" if not issues else f"{len(issues)} issue(s)")
    for i in issues:
        print(f"    - {i}")


def _auto_hook(cfg, spec, folder, topic, manual):
    """Score the opening line. When it is weak, ask the writer for stronger ones (never for a script you wrote yourself)."""
    from . import hooks
    from .checks import hook_mode
    mode = hook_mode(cfg)
    if mode == "off" or not spec.scenes:
        return
    first = spec.scenes[0].narration
    res = hooks.score(first)
    write_status(folder, hook_score=res["score"], hook_tips=res["tips"], hook_ideas=[], hook_for=first)
    print(f"  opening line: {res['score']}/100")
    if res["score"] >= hooks.THRESHOLD or manual:
        return
    print("  the opening is weak, asking for stronger ones...")
    try:
        ideas = hooks.improve(cfg, topic, [s.narration for s in spec.scenes], first)
    except Exception as exc:  # no model available: the script is still fine, it just gets no suggestions
        print(f"  (no hook suggestions: {exc})")
        return
    write_status(folder, hook_ideas=ideas)
    if mode == "auto" and ideas and ideas[0]["score"] >= res["score"] + 10:
        spec.scenes[0].narration = ideas[0]["text"]
        spec.save(folder / "spec.json")
        write_status(folder, hook_score=ideas[0]["score"], hook_tips=hooks.score(ideas[0]["text"])["tips"], hook_ideas=[],
                     hook_for=ideas[0]["text"], hook_before=first)
        print(f"  opening rewritten ({res['score']} -> {ideas[0]['score']}): {ideas[0]['text']}")
    else:
        for i in ideas:
            print(f"    idea ({i['score']}): {i['text']}")


def cmd_write(cfg, a):
    from .writer import write_spec
    ep = _episode(cfg)
    print(f"Writing Short #{ep}: {a.topic}")
    import time as _time
    script = ""
    if getattr(a, "script_file", None):
        script = Path(a.script_file).read_text(encoding="utf-8").strip()
        words = len(script.split())
        cfg["writer"]["target_seconds"] = max(10, min(round(words / 2.6), 900))  # the length is whatever the script is
        print(f"  using your script: {words} words, about {cfg['writer']['target_seconds']}s")
    t0 = _time.time()
    spec = write_spec(a.topic, cfg, ep, notes=a.notes or "", next_topic=a.next or "", fmt_request=getattr(a, "format", "") or "", script=script)
    from .writer import LAST_USAGE
    usage = {"manual_script": bool(script), "write_seconds": round(_time.time() - t0, 1), "writer": LAST_USAGE.get("provider") or cfg["writer"].get("provider"),
             "target_seconds": int(cfg["writer"].get("target_seconds", 45))}
    if LAST_USAGE.get("input") is not None:
        usage.update(tokens_in=LAST_USAGE["input"], tokens_out=LAST_USAGE["output"], writer_model=LAST_USAGE.get("model"))
    from .checks import lint, load_others
    for problem in lint(spec, load_others(cfg.out_dir)):
        print(f"  WARNING: {problem}")
    folder = new_folder(cfg.out_dir, spec.slug())
    spec.save(folder / "spec.json")
    write_status(folder, status="draft", topic=a.topic, format=spec.format, **usage)
    _auto_hook(cfg, spec, folder, a.topic, bool(script))
    _auto_fact_check(cfg, spec, folder)
    print(f"  script saved: {folder / 'spec.json'}")
    print(f"  title: {spec.title}")
    for i, s in enumerate(spec.scenes, 1):
        print(f"  {i}. [{s.visual.type}] {s.narration}")
    return folder


def cmd_render(cfg, a):
    p = Path(a.ref)
    if p.is_file() and p.suffix == ".json" and not (p.parent / "status.json").exists():
        spec = ShortSpec.load(p)  # a loose spec (e.g. examples/): give it its own output folder
        folder = new_folder(cfg.out_dir, spec.slug())
    else:
        folder = _find(cfg, a.ref)
        spec = ShortSpec.load(folder / "spec.json")
    if not getattr(a, "aspect", None) and read_status(folder).get("aspect"):
        cfg["video"]["aspect"] = read_status(folder)["aspect"]  # keep the ratio this Short was made in
    from .checks import fact_mode
    st = read_status(folder)
    if fact_mode(cfg) == "block" and st.get("checked") is False and not getattr(a, "force", False):
        raise FactCheckBlocked(f"{folder.name} is blocked by the fact-check. Fix these in the script, or render anyway:\n"
                               + "\n".join(f"  - {i}" for i in st.get("check_issues", [])))
    print(f"Rendering {folder.name}")
    build(spec, folder, cfg, tts_name=a.tts)
    return folder


def cmd_make(cfg, a):
    folder = cmd_write(cfg, a)
    a.ref = str(folder)
    return cmd_render(cfg, a)


def cmd_preview(cfg, a):
    """Fast stills without voice, for checking a layout while editing spec.json."""
    from . import brand
    brand.apply(cfg)
    from PIL import ImageDraw
    from .pipeline import LEAD_IN
    from .render.captions import build_words, paginate
    from .render.draw import background
    from .render.video import Slot, Timeline
    from .tts import estimate_words
    from .spec import plain
    if a.ref.endswith(".json"):
        spec_path = Path(a.ref)
        folder = spec_path.parent
    else:
        folder = _find(cfg, a.ref)
        spec_path = folder / "spec.json"
    spec = ShortSpec.load(spec_path)
    slots, words, cur = [], [], LEAD_IN
    for i, sc in enumerate(spec.scenes):
        d = max(1.5, len(sc.narration.split()) / 2.6)
        words += build_words(sc.narration, estimate_words(plain(sc.narration), d), cur, i)
        slots.append(Slot(cur, cur + d, sc.visual))
        cur += d
    slots[0].start = 0
    tl = Timeline(spec, slots, paginate(words, ImageDraw.Draw(background().copy())), cur + 1)
    outdir = folder / "preview"
    outdir.mkdir(exist_ok=True)
    for i, s in enumerate(slots):
        t = s.start + min(2.5, (s.end - s.start) * 0.7)
        tl.frame(t).save(outdir / f"scene_{i + 1:02d}.png")
    print(f"  {len(slots)} stills in {outdir}")


def cmd_list(cfg, a):
    rows = all_shorts(cfg.out_dir)
    if not rows:
        print("No Shorts yet. Try:  python -m autoshorts make \"How database indexes work\"")
    for f in rows:
        st = read_status(f)
        extra = st.get("publish_at") or st.get("youtube_url") or ""
        print(f"{f.name:<45} {st.get('status', '?'):<10} {extra}")


def cmd_approve(cfg, a):
    f = _find(cfg, a.ref)
    if read_status(f).get("status") != "rendered":
        sys.exit(f"{f.name} is '{read_status(f).get('status')}', only rendered videos can be approved.")
    write_status(f, status="approved")
    print(f"Approved {f.name}. Upload with:  python -m autoshorts publish")


def cmd_reject(cfg, a):
    f = _find(cfg, a.ref)
    write_status(f, status="rejected", reason=a.reason or "")
    print(f"Rejected {f.name}. Edit {f / 'spec.json'} and run render again, or delete the folder.")


def cmd_youtube_login(cfg, a):
    from .youtube import login
    print(f"Connected to YouTube channel: {login(cfg)}")


def cmd_ui(cfg, a):
    from .web import serve
    print(f"Starting Shorts Studio at http://127.0.0.1:{a.port}")
    serve(host=a.host, port=a.port, debug=a.debug)


def _taken(cfg):
    return [read_status(f)["publish_at"] for f in all_shorts(cfg.out_dir) if read_status(f).get("publish_at")]


def _upload(cfg, f: Path, when, privacy: str | None = None):
    from .youtube import upload
    st = read_status(f)
    video = f / st["video"]
    print(f"Uploading {f.name}" + (f" (goes public {when:%a %d %b %H:%M %Z})" if when else f" ({privacy or cfg['youtube'].get('privacy', 'private')})"))
    vid = upload(cfg, f, video, when, privacy=privacy)
    url = f"https://youtube.com/shorts/{vid}" if st.get("aspect", "9:16") == "9:16" else f"https://youtu.be/{vid}"
    write_status(f, status="uploaded", youtube_id=vid, youtube_url=url,
                 publish_at=when.isoformat() if when else None)
    print(f"  {url}")


def cmd_upload(cfg, a):
    f = _find(cfg, a.ref)
    st = read_status(f).get("status")
    if st != "approved" and not a.force:
        sys.exit(f"{f.name} is '{st}'. Approve it first (or pass --force).")
    tz = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
    if a.now or a.privacy:
        when = None
    elif a.at:
        when = dt.datetime.fromisoformat(a.at).replace(tzinfo=tz)
    else:
        from .youtube import next_slot
        when = next_slot(cfg, _taken(cfg))
    _upload(cfg, f, when, a.privacy)


def cmd_publish(cfg, a):
    from .youtube import next_slot
    from .checks import uploads_today
    tz = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
    cap = int(cfg["automation"].get("max_per_day", 2))
    room = cap - uploads_today(cfg.out_dir, tz)
    if room <= 0:
        print(f"Daily limit reached ({cap}/day, automation.max_per_day). Spreading uploads avoids 'mass-produced' flags.")
        return
    todo = [f for f in all_shorts(cfg.out_dir) if read_status(f).get("status") == "approved"]
    if not todo:
        print("Nothing approved to publish.")
    for f in todo[:room]:
        if read_status(f).get("checked") is False:
            print(f"Skipping {f.name}: failed `check` - fix it first.")
            continue
        _upload(cfg, f, next_slot(cfg, _taken(cfg)))


def _topics(cfg):
    p = cfg.path("topics_file") if cfg.get("topics_file") else C.ROOT / "topics.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    items = [t if isinstance(t, dict) else {"topic": t} for t in (data or {}).get("topics", [])]
    used = {read_status(f).get("topic") for f in all_shorts(cfg.out_dir)}
    return [t for t in items if t["topic"] not in used], items


def cmd_check(cfg, a):
    """Quality gate: repetition/variety lint, plus an AI fact + pronunciation check."""
    from .checks import fact_check, lint, load_others
    f = _find(cfg, a.ref)
    spec = ShortSpec.load(f / "spec.json")
    problems = lint(spec, load_others(cfg.out_dir, skip=f))
    print(f"{f.name}: {len(problems)} lint problem(s)")
    for p in problems:
        print("  -", p)
    if not a.no_ai:
        res = fact_check(spec, cfg)
        print("Fact check:", "OK" if res.get("ok") else "ISSUES")
        for i in res.get("issues", []):
            print("  -", i)
        problems += res.get("issues", [])
    write_status(f, checked=not problems, check_issues=problems, check_stale=False)
    if problems:
        print("Fix spec.json (or rerun `write`), then check again.")


def cmd_music(cfg, a):
    from .music import generate
    for p in generate(C.ROOT / "assets" / "music", a.tracks, a.seconds):
        print("  +", p.relative_to(C.ROOT))


def cmd_run(cfg, a):
    """The automatic mode: next N topics from topics.yaml -> scripts -> videos (-> YouTube)."""
    todo, items = _topics(cfg)
    if not todo:
        sys.exit("No unused topics left in topics.yaml.")
    order = [t["topic"] for t in items]
    for t in todo[: a.count]:
        i = order.index(t["topic"])
        nxt = order[i + 1] if i + 1 < len(order) else ""
        ns = argparse.Namespace(topic=t["topic"], notes=t.get("notes", ""), next=nxt, tts=a.tts, format=t.get("format", ""))
        try:
            folder = cmd_make(cfg, ns)
        except Exception as e:  # keep going with the next topic
            print(f"  FAILED: {e}")
            continue
        if not cfg.get("review", True):
            write_status(folder, status="approved")
    if not cfg.get("review", True):
        cmd_publish(cfg, a)
    else:
        print("\nReview the videos in output/, then:  python -m autoshorts approve <name>  and  publish")


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="autoshorts", description="Automated YouTube Shorts studio")
    ap.add_argument("--config", help="path to config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    add("setup-voice", cmd_setup_voice, "download the free offline AI voice (one time)")
    p = add("voices", cmd_voices, "list voices for a TTS provider")
    p.add_argument("--tts")
    p = add("write", cmd_write, "write a script (spec.json) for a topic with Claude")
    p.add_argument("topic"); p.add_argument("--notes"); p.add_argument("--next", help="next episode topic for the CTA")
    p.add_argument("--format", help="kids: lesson | song | story | quiz | counting | action; tech: explainer | myth-vs-fact | interview | walkthrough | mistakes (default: auto-rotate on kids channels)")
    p.add_argument("--seconds", type=int, help="target length for this Short")
    p.add_argument("--script-file", help="text file with your own narration; it is formatted into scenes instead of AI-written")
    p = add("render", cmd_render, "turn a spec.json (or a Short folder) into a video")
    p.add_argument("ref"); p.add_argument("--tts", help="kokoro | edge | openai | elevenlabs | silent")
    p.add_argument("--force", action="store_true", help="render even if the fact-check found problems")
    p.add_argument("--aspect", choices=["9:16", "1:1", "16:9"], help="frame shape (default: the one it was made in)")
    p.add_argument("--music", help="background track file for this render, or 'none'")
    p.add_argument("--music-volume", type=float, help="0.0-1.0")
    p = add("make", cmd_make, "write + render in one go")
    p.add_argument("topic"); p.add_argument("--notes"); p.add_argument("--next"); p.add_argument("--tts"); p.add_argument("--format")
    p.add_argument("--seconds", type=int, help="target length for this Short")
    p.add_argument("--aspect", choices=["9:16", "1:1", "16:9"], help="frame shape (default from config)")
    p.add_argument("--script-file", help="text file with your own narration; it is formatted into scenes instead of AI-written")
    p.add_argument("--music", help="background track file for this Short, or 'none'")
    p.add_argument("--music-volume", type=float, help="0.0-1.0")
    p = add("preview", cmd_preview, "quick still images of every scene (no voice)")
    p.add_argument("ref")
    p = add("check", cmd_check, "quality gate: repetition lint + AI fact/pronunciation check")
    p.add_argument("ref"); p.add_argument("--no-ai", action="store_true")
    p = add("music", cmd_music, "compose original royalty-free background tracks")
    p.add_argument("--tracks", type=int, default=6); p.add_argument("--seconds", type=int, default=60)
    add("list", cmd_list, "show all Shorts and their status")
    p = add("approve", cmd_approve, "mark a rendered Short as ready to upload")
    p.add_argument("ref")
    p = add("reject", cmd_reject, "mark a Short as rejected")
    p.add_argument("ref"); p.add_argument("--reason")
    add("youtube-login", cmd_youtube_login, "connect your YouTube channel (one time)")
    p = add("ui", cmd_ui, "open the local Shorts Studio web interface")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5050)
    p.add_argument("--debug", action="store_true")
    p = add("upload", cmd_upload, "upload one approved Short")
    p.add_argument("ref"); p.add_argument("--now", action="store_true", help="publish with the privacy in config instead of scheduling")
    p.add_argument("--privacy", choices=["public", "private", "unlisted"], help="upload now with this visibility (no schedule)")
    p.add_argument("--at", help="publish time, e.g. '2026-12-20 18:00' (your timezone)")
    p.add_argument("--force", action="store_true")
    add("publish", cmd_publish, "upload every approved Short into the next free publish slots")
    p = add("run", cmd_run, "automatic: make the next N topics from topics.yaml")
    p.add_argument("--count", type=int, default=1); p.add_argument("--tts")

    a = ap.parse_args(argv)
    cfg = C.load_for_channel(config_file=a.config) if not a.config else C.load(a.config)
    if getattr(a, "seconds", None):
        cfg["writer"]["target_seconds"] = max(10, min(int(a.seconds), 900))
    if getattr(a, "aspect", None):
        cfg["video"]["aspect"] = a.aspect
    if getattr(a, "music", None):
        cfg["music"]["file"] = "" if a.music.lower() == "none" else a.music
    if getattr(a, "music_volume", None) is not None:
        cfg["music"]["volume"] = max(0.0, min(float(a.music_volume), 1.0))
    try:
        a.fn(cfg, a)
    except FactCheckBlocked as exc:
        print(f"BLOCKED: {exc}")
        sys.exit(3)


if __name__ == "__main__":
    main()
