"""Download free, commercially-usable assets (CC0 / public domain / OFL only) into assets/.

    python tools/fetch_assets.py            # everything
    python tools/fetch_assets.py music sfx fonts images

Every file is recorded in assets/CREDITS.json with its source and license, so you can prove
the license later. Only pages that list CC0 (or Wikimedia public-domain/CC0) are kept.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
A = ROOT / "assets"
UA = {"User-Agent": "Mozilla/5.0 (autoshorts asset fetcher)"}
CREDITS = A / "CREDITS.json"
credits = json.loads(CREDITS.read_text()) if CREDITS.exists() else []
have = {c["file"] for c in credits}


def get(url, **kw):
    r = requests.get(url, headers=UA, timeout=60, **kw)
    r.raise_for_status()
    return r


def save(rel, data, **meta):
    p = A / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if rel not in have:
        credits.append({"file": rel, **meta})
        have.add(rel)
    CREDITS.write_text(json.dumps(credits, indent=1, ensure_ascii=False))
    print(f"  + {rel} ({len(data)//1024} KB)")


# ---------------------------------------------------------------- OpenGameArt (CC0 audio)
def oga(kind: str, queries: list[str], limit: int, max_mb: float):
    art_type = {"music": 12, "sfx": 13}[kind]
    seen = set()
    n = 0
    for q in queries:
        url = (f"https://opengameart.org/art-search-advanced?keys={urllib.parse.quote(q)}"
               f"&field_art_type_tid%5B%5D={art_type}&field_art_licenses_tid%5B%5D=4&sort_by=count&sort_order=DESC")
        try:
            slugs = re.findall(r'href="(/content/[a-z0-9\-_.]+)"', get(url).text)
        except Exception as e:
            print("  search failed", q, e)
            continue
        for s in dict.fromkeys(slugs):
            if s in seen or s.endswith(("/faq", "/terms")) or n >= limit:
                continue
            seen.add(s)
            try:
                h = get("https://opengameart.org" + s).text
                blk = re.search(r'field-name-field-art-licenses.*?</div>\s*</div>\s*</div>', h, re.S)
                lic = re.findall(r">(CC0|CC-BY[^<]*|OGA-BY[^<]*|GPL[^<]*)<", blk.group(0)) if blk else []
                if "CC0" not in lic:
                    continue
                files = [u for u in re.findall(r'https://opengameart\.org/sites/default/files/[^"\'<> ]+\.(?:ogg|mp3|wav)', h)
                         if "/styles/" not in u and "audio_preview" not in u]
                if not files:
                    continue
                f = files[0]
                r = get(f)
                if len(r.content) > max_mb * 1e6:
                    continue
                title = re.search(r"<title>([^<|]+)", h)
                name = re.sub(r"[^a-z0-9]+", "-", s.split("/")[-1].lower()).strip("-")[:40] + Path(urllib.parse.unquote(f)).suffix
                save(f"{kind}/{name}", r.content, source="https://opengameart.org" + s, license="CC0",
                     title=title.group(1).strip() if title else name)
                n += 1
                time.sleep(0.5)
            except Exception as e:
                print("  skip", s, e)
        if n >= limit:
            break


def music():
    print("Music (CC0):")
    oga("music", ["happy", "playful", "kids", "cheerful", "lullaby", "children", "fun", "whimsical"], 14, 8)


def sfx():
    print("Sound effects (CC0):")
    oga("sfx", ["pop", "ding", "cheer", "whoosh", "boing", "applause", "bubble", "sparkle", "success", "click"], 24, 1.5)


# ---------------------------------------------------------------- Fonts (SIL OFL, from google/fonts)
FONTS = {
    "Fredoka.ttf": "ofl/fredoka/Fredoka%5Bwdth%2Cwght%5D.ttf",
    "Baloo2.ttf": "ofl/baloo2/Baloo2%5Bwght%5D.ttf",
    "Nunito.ttf": "ofl/nunito/Nunito%5Bwght%5D.ttf",
    "Quicksand.ttf": "ofl/quicksand/Quicksand%5Bwght%5D.ttf",
}


def fonts():
    print("Fonts (SIL OFL):")
    for name, path in FONTS.items():
        try:
            save(f"fonts/{name}", get("https://raw.githubusercontent.com/google/fonts/main/" + path).content,
                 source="https://github.com/google/fonts", license="SIL OFL 1.1")
        except Exception as e:
            print("  skip", name, e)


# ---------------------------------------------------------------- Wikimedia Commons (CC0 / PD images)
IMAGE_QUERIES = {
    "jungle": "jungle rainforest canopy", "ocean": "coral reef underwater fish", "farm": "farm meadow green field",
    "sky": "blue sky clouds", "forest": "forest path sunlight", "garden": "flower garden",
    "savanna": "african savanna landscape", "beach": "tropical beach", "mountains": "mountain meadow",
}
OK_LIC = re.compile(r"^(cc0|public domain|pd)", re.I)


def images(per=3):
    print("Images (CC0 / public domain, Wikimedia Commons):")
    for key, q in IMAGE_QUERIES.items():
        got = 0
        try:
            r = get("https://commons.wikimedia.org/w/api.php", params={
                "action": "query", "format": "json", "generator": "search", "gsrsearch": q + " filetype:bitmap",
                "gsrnamespace": 6, "gsrlimit": 40, "prop": "imageinfo", "iiprop": "url|extmetadata|size",
                "iiurlwidth": 1920}).json()
        except Exception as e:
            print("  search failed", q, e)
            continue
        for pg in (r.get("query", {}).get("pages") or {}).values():
            ii = (pg.get("imageinfo") or [{}])[0]
            md = ii.get("extmetadata", {})
            lic = (md.get("LicenseShortName", {}).get("value") or "")
            if not OK_LIC.match(lic) or ii.get("width", 0) < 1400 or got >= per:
                continue
            url = ii.get("thumburl") or ii.get("url")
            try:
                data = get(url).content
            except Exception:
                continue
            save(f"backgrounds/{key}-{got + 1}.jpg", data, source=ii.get("descriptionurl"), license=lic,
                 author=re.sub("<[^>]+>", "", md.get("Artist", {}).get("value", "")))
            got += 1
            time.sleep(0.5)


if __name__ == "__main__":
    steps = {"music": music, "sfx": sfx, "fonts": fonts, "images": images}
    for s in (sys.argv[1:] or steps):
        steps[s]()
    print(f"Done. License records: {CREDITS}")
