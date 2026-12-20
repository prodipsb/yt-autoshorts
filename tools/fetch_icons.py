"""Download the OpenMoji pictures used by "picture" scenes into assets/icons/ (CC BY-SA 4.0).

    python tools/fetch_icons.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autoshorts.icons import CATALOG, ICON_DIR  # noqa: E402

BASE = "https://raw.githubusercontent.com/hfg-gmuend/openmoji/master/color/618x618/{}.png"
CREDITS = ROOT / "assets" / "CREDITS.json"


def main():
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    credits = json.loads(CREDITS.read_text()) if CREDITS.exists() else []
    have = {c.get("file") for c in credits}
    ok = 0
    for name, (hexcode, _) in CATALOG.items():
        dest = ICON_DIR / f"{name}.png"
        rel = f"icons/{name}.png"
        if dest.exists():
            ok += 1
            continue
        for code in (hexcode, hexcode + "-FE0F"):
            r = requests.get(BASE.format(code), timeout=30)
            if r.status_code == 200:
                dest.write_bytes(r.content)
                ok += 1
                if rel not in have:
                    credits.append({"file": rel, "source": f"https://openmoji.org (U+{code})", "license": "CC BY-SA 4.0",
                                    "author": "OpenMoji - the open-source emoji and icon project",
                                    "note": "Attribution required: credit OpenMoji in the video description."})
                break
        else:
            print("  missing", name, hexcode)
    CREDITS.write_text(json.dumps(credits, indent=1, ensure_ascii=False))
    print(f"{ok}/{len(CATALOG)} icons in {ICON_DIR}")


if __name__ == "__main__":
    main()
