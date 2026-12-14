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


def cmd_write(cfg, a):
    from .writer import write_spec
    ep = _episode(cfg)
    print(f"Writing Short #{ep}: {a.topic}")
    spec = write_spec(a.topic, cfg, ep, notes=a.notes or "", next_topic=a.next or "")
    folder = new_folder(cfg.out_dir, spec.slug())
    spec.save(folder / "spec.json")
    write_status(folder, status="draft", topic=a.topic)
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
    print(f"Rendering {folder.name}")
    build(spec, folder, cfg, tts_name=a.tts)
    return folder


def cmd_make(cfg, a):
    folder = cmd_write(cfg, a)
    a.ref = str(folder)
    return cmd_render(cfg, a)


def cmd_preview(cfg, a):
    """Fast stills without voice, for checking a layout while editing spec.json."""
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


def _upload(cfg, f: Path, when):
    from .youtube import upload
    st = read_status(f)
    video = f / st["video"]
    print(f"Uploading {f.name}" + (f" (goes public {when:%a %d %b %H:%M %Z})" if when else ""))
    vid = upload(cfg, f, video, when)
    url = f"https://youtube.com/shorts/{vid}"
    write_status(f, status="uploaded", youtube_id=vid, youtube_url=url,
                 publish_at=when.isoformat() if when else None)
    print(f"  {url}")


def cmd_upload(cfg, a):
    f = _find(cfg, a.ref)
    st = read_status(f).get("status")
    if st != "approved" and not a.force:
        sys.exit(f"{f.name} is '{st}'. Approve it first (or pass --force).")
    tz = ZoneInfo(cfg["youtube"].get("timezone", "UTC"))
    if a.now:
        when = None
    elif a.at:
        when = dt.datetime.fromisoformat(a.at).replace(tzinfo=tz)
    else:
        from .youtube import next_slot
        when = next_slot(cfg, _taken(cfg))
    _upload(cfg, f, when)


def cmd_publish(cfg, a):
    from .youtube import next_slot
    todo = [f for f in all_shorts(cfg.out_dir) if read_status(f).get("status") == "approved"]
    if not todo:
        print("Nothing approved to publish.")
    for f in todo:
        _upload(cfg, f, next_slot(cfg, _taken(cfg)))


def _topics(cfg):
    p = C.ROOT / "topics.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    items = [t if isinstance(t, dict) else {"topic": t} for t in (data or {}).get("topics", [])]
    used = {read_status(f).get("topic") for f in all_shorts(cfg.out_dir)}
    return [t for t in items if t["topic"] not in used], items


def cmd_run(cfg, a):
    """The automatic mode: next N topics from topics.yaml -> scripts -> videos (-> YouTube)."""
    todo, items = _topics(cfg)
    if not todo:
        sys.exit("No unused topics left in topics.yaml.")
    order = [t["topic"] for t in items]
    for t in todo[: a.count]:
        i = order.index(t["topic"])
        nxt = order[i + 1] if i + 1 < len(order) else ""
        ns = argparse.Namespace(topic=t["topic"], notes=t.get("notes", ""), next=nxt, tts=a.tts)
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
    p = add("render", cmd_render, "turn a spec.json (or a Short folder) into a video")
    p.add_argument("ref"); p.add_argument("--tts", help="kokoro | edge | openai | elevenlabs | silent")
    p = add("make", cmd_make, "write + render in one go")
    p.add_argument("topic"); p.add_argument("--notes"); p.add_argument("--next"); p.add_argument("--tts")
    p = add("preview", cmd_preview, "quick still images of every scene (no voice)")
    p.add_argument("ref")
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
    p.add_argument("--at", help="publish time, e.g. '2026-12-20 18:00' (your timezone)")
    p.add_argument("--force", action="store_true")
    add("publish", cmd_publish, "upload every approved Short into the next free publish slots")
    p = add("run", cmd_run, "automatic: make the next N topics from topics.yaml")
    p.add_argument("--count", type=int, default=1); p.add_argument("--tts")

    a = ap.parse_args(argv)
    cfg = C.load(a.config)
    a.fn(cfg, a)


if __name__ == "__main__":
    main()
