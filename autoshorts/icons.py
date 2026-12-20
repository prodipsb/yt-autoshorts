"""Picture catalog for "picture" scenes: big friendly icons (OpenMoji, CC BY-SA 4.0) matched to the narration.

Files live in assets/icons/<name>.png (fetch with: python tools/fetch_icons.py). If a PNG is missing, the
system Noto Color Emoji font is used as a (blurrier) fallback.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .config import ASSETS

ICON_DIR = ASSETS / "icons"
CREDIT_LINE = "Icons: OpenMoji (openmoji.org, CC BY-SA 4.0)."

# name: (openmoji hex, keywords that mean this picture)
CATALOG: dict[str, tuple[str, str]] = {
    # senses & body
    "eye": ("1F441", "eye see sight look watch"), "ear": ("1F442", "ear hear hearing listen sound"),
    "nose": ("1F443", "nose smell sniff scent"), "tongue": ("1F445", "tongue taste tasty yummy lick"),
    "mouth": ("1F444", "mouth lips"), "hand": ("270B", "hand touch feel fingers"),
    "foot": ("1F9B6", "foot feet toe toes"), "brain": ("1F9E0", "brain think thinking"),
    "tooth": ("1F9B7", "tooth teeth"), "muscle": ("1F4AA", "strong muscle arm"),
    "clap": ("1F44F", "clap applause"), "wave": ("1F44B", "wave hello hi goodbye"),
    "heart": ("2764", "heart love kind kindness"), "baby": ("1F476", "baby"),
    "family": ("1F46A", "family mom dad parents"), "smile": ("1F60A", "smile happy joy"),
    "sleep": ("1F634", "sleep sleepy tired nap bedtime"), "bed": ("1F6CF", "bed"),
    # sound & music
    "music": ("1F3B5", "music song melody sing singing tune"), "drum": ("1F941", "drum drums"),
    "guitar": ("1F3B8", "guitar"), "piano": ("1F3B9", "piano keyboard"), "trumpet": ("1F3BA", "trumpet horn"),
    "bell": ("1F514", "bell ring"), "microphone": ("1F3A4", "microphone"),
    # nature & weather
    "rainbow": ("1F308", "rainbow"), "sun": ("2600", "sun sunny sunshine"), "moon": ("1F319", "moon night"),
    "star": ("2B50", "star stars twinkle"), "cloud": ("2601", "cloud clouds"), "rain": ("1F327", "rain rainy raindrop"),
    "snow": ("2744", "snow snowflake snowy"), "fire": ("1F525", "fire hot flame burn"), "ice": ("1F9CA", "ice cold icy freezing"),
    "water": ("1F4A7", "water drop wet splash"), "wind": ("1F4A8", "wind windy breeze"), "lightning": ("26A1", "lightning thunder"),
    "flower": ("1F338", "flower flowers blossom petal"), "rose": ("1F339", "rose roses"), "tree": ("1F333", "tree trees"),
    "leaf": ("1F343", "leaf leaves"), "mountain": ("26F0", "mountain hill"), "earth": ("1F30D", "earth world planet"),
    "ocean": ("1F30A", "ocean wave sea waves"), "rocket": ("1F680", "rocket space"),
    # animals
    "dog": ("1F415", "dog puppy"), "cat": ("1F408", "cat kitten"), "fish": ("1F41F", "fish"), "bird": ("1F426", "bird"),
    "butterfly": ("1F98B", "butterfly"), "bee": ("1F41D", "bee honey buzz"), "cow": ("1F404", "cow moo"),
    "duck": ("1F986", "duck quack"), "frog": ("1F438", "frog ribbit"), "lion": ("1F981", "lion roar"),
    "elephant": ("1F418", "elephant"), "monkey": ("1F412", "monkey"), "rabbit": ("1F407", "rabbit bunny"),
    "turtle": ("1F422", "turtle"), "snail": ("1F40C", "snail slow"), "bug": ("1F41B", "bug caterpillar"),
    # food & taste
    "apple": ("1F34E", "apple apples"), "banana": ("1F34C", "banana bananas"), "strawberry": ("1F353", "strawberry strawberries berry"),
    "orange": ("1F34A", "orange oranges"), "watermelon": ("1F349", "watermelon melon"), "grapes": ("1F347", "grape grapes"),
    "lemon": ("1F34B", "lemon lemons sour"), "carrot": ("1F955", "carrot carrots vegetable vegetables"),
    "cake": ("1F370", "cake birthday"), "icecream": ("1F368", "icecream ice-cream"), "cookie": ("1F36A", "cookie cookies"),
    "candy": ("1F36C", "candy candies sweet sugar"), "pizza": ("1F355", "pizza"), "bread": ("1F35E", "bread toast"),
    "milk": ("1F95B", "milk"), "salt": ("1F9C2", "salt salty"), "honey": ("1F36F", "honey"), "egg": ("1F95A", "egg eggs"),
    "popcorn": ("1F37F", "popcorn"),
    # touch / things
    "teddy": ("1F9F8", "teddy soft fluffy fabric cuddly plush toy"),
    "ball": ("26BD", "ball"), "balloon": ("1F388", "balloon balloons"), "gift": ("1F381", "gift present"),
    "book": ("1F4D6", "book books read reading story"), "pencil": ("270F", "pencil draw drawing write"),
    "paint": ("1F3A8", "paint painting color colors colour"), "clock": ("1F550", "clock time"),
    "key": ("1F511", "key"), "soap": ("1F9FC", "soap wash washing clean bubbles"), "toothbrush": ("1FAA5", "toothbrush brush"),
    "shower": ("1F6BF", "shower bath"), "house": ("1F3E0", "house home"), "school": ("1F3EB", "school class"),
    "car": ("1F697", "car drive"), "bus": ("1F68C", "bus"), "train": ("1F682", "train"), "plane": ("2708", "plane airplane fly"),
    "boat": ("26F5", "boat sail"), "bicycle": ("1F6B2", "bicycle bike"), "light": ("1F4A1", "light idea bulb"),
    "question": ("2753", "question wonder"), "party": ("1F389", "party celebrate cheer hooray"),
    "sparkles": ("2728", "sparkle magic shine"), "thumbsup": ("1F44D", "good great awesome"),
}
ICONS = sorted(CATALOG)
_KEYWORDS: dict[str, str] = {}
for _name, (_hex, _kw) in CATALOG.items():
    for _w in _kw.split():
        _KEYWORDS.setdefault(_w, _name)
    _KEYWORDS.setdefault(_name, _name)


def _norm(tok: str) -> str:
    if tok in _KEYWORDS:
        return tok
    for suf in ("ies", "es", "s"):
        if tok.endswith(suf):
            base = tok[: -len(suf)] + ("y" if suf == "ies" else "")
            if base in _KEYWORDS:
                return base
    return tok


def match_icons(*texts: str, limit: int = 2) -> list[str]:
    """Icons for the concrete things mentioned, in order of first mention (earlier texts first)."""
    found: list[str] = []
    for text in texts:
        for tok in re.findall(r"[a-z][a-z\-]*", (text or "").lower()):
            name = _KEYWORDS.get(_norm(tok))
            if name and name not in found:
                found.append(name)
            if len(found) >= limit:
                return found
    return found


def valid(name: str | None) -> bool:
    return bool(name) and name in CATALOG


@lru_cache(maxsize=64)
def load_icon(name: str, px: int = 560):
    """RGBA PIL image of the icon, scaled to px x px."""
    from PIL import Image, ImageDraw, ImageFont
    p = ICON_DIR / f"{name}.png"
    if p.is_file():
        return Image.open(p).convert("RGBA").resize((px, px), Image.Resampling.LANCZOS)
    f = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"          # blurry fallback
    if Path(f).is_file():
        im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((0, 0), chr(int(CATALOG[name][0], 16)), font=ImageFont.truetype(f, 109), embedded_color=True)
        return im.crop(im.getbbox() or (0, 0, 136, 128)).resize((px, px), Image.Resampling.LANCZOS)
    im = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((px * .1, px * .1, px * .9, px * .9), fill=(255, 214, 64, 255))
    return im
