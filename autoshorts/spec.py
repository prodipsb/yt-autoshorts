"""The Short "spec": one JSON file that fully describes a video.

The script writer (Claude) produces it, you can edit it by hand, and the
renderer turns it into an mp4. The same Pydantic models are used to ask
Claude for structured output and to validate hand-written specs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

Color = Literal["blue", "green", "purple", "yellow", "red", "grey"]
VisualType = Literal["title", "chat", "flow", "stat", "list", "versus", "code", "kids", "animals3d", "compare3d", "cheer3d", "picture", "outro"]


class Node(BaseModel):
    label: str = Field(description="Short box label, 1-2 words, e.g. 'API'")
    sub: Optional[str] = Field(None, description="Tiny subtitle under the label, e.g. 'server'")
    color: Optional[Color] = None
    x: Optional[float] = Field(None, description="0..1 horizontal position; omit for an automatic row")
    y: Optional[float] = Field(None, description="0..1 vertical position inside the diagram area")


class Edge(BaseModel):
    src: int = Field(description="Index of the source node")
    dst: int = Field(description="Index of the destination node")


class Badge(BaseModel):
    node: int
    text: str = Field(description="1-2 words shown above the node, e.g. 'MISS'")
    color: Optional[Color] = None


class Side(BaseModel):
    """One half of a compare3d scene (e.g. the BIG animal, or the SMALL one)."""
    animal: Optional[str] = "lion"
    obj: Optional[str] = None
    label: str = Field(description="Big word shown under it, e.g. BIG")
    scale: float = 1.0
    tint: Optional[str] = None
    z: float = 0.0
    lift: float = 0.0
    speed: float = 1.0
    mood: Optional[Literal["happy", "sad"]] = None


class Visual(BaseModel):
    type: VisualType
    background: Optional[str] = Field(None, description="Optional local image path for a real-world or atmospheric scene background")
    background_opacity: float = Field(0.35, ge=0.0, le=1.0)
    # title
    title: Optional[str] = None
    subtitle: Optional[str] = None
    # chat
    speaker: Optional[str] = None
    message: Optional[str] = None
    spinner: Optional[bool] = None
    # flow
    nodes: Optional[List[Node]] = None
    edges: Optional[List[Edge]] = None
    packets: Optional[bool] = Field(None, description="Animate requests moving along the edges")
    reply: Optional[bool] = Field(None, description="Animate responses flowing back")
    highlight: Optional[int] = Field(None, description="Node index to glow")
    overload: Optional[int] = Field(None, description="Node index that is overloaded (shakes, turns red)")
    down: Optional[int] = Field(None, description="Node index that has failed (greyed out with an X)")
    badges: Optional[List[Badge]] = None
    # stat (also an optional footer for flow)
    value: Optional[str] = Field(None, description="Big number/text, e.g. '2 ms' or '1000x'")
    label: Optional[str] = None
    color: Optional[Color] = None
    # list / versus / code
    heading: Optional[str] = None
    items: Optional[List[str]] = None
    style: Optional[Literal["check", "cross", "number"]] = None
    left_title: Optional[str] = None
    right_title: Optional[str] = None
    left_items: Optional[List[str]] = None
    right_items: Optional[List[str]] = None
    code: Optional[str] = None
    # kids animation
    character: Optional[Literal["boy", "girl"]] = None
    character_action: Optional[Literal["wave", "jump", "point", "clap", "dance", "think"]] = None
    prop: Optional[str] = None
    prop_color: Optional[Color] = None
    # animals3d: a real 3D-rendered jungle scene with `count` animals popping in one by one
    animal: Optional[Literal["elephant", "monkey", "lion", "giraffe", "zebra", "parrot", "tiger", "panda", "bear", "frog"]] = None
    count: Optional[int] = Field(None, ge=1, le=10, description="How many animals to show (1-10)")
    obj: Optional[Literal["ball", "apple", "sun", "leaf", "carrot", "grapes", "flower", "cloud", "egg", "cube", "door", "window", "wheel", "triangle", "star"]] = Field(None, description="animals3d: show this 3D object instead of an animal (for colors, shapes, food, nature topics)")
    scale: Optional[float] = Field(None, ge=0.3, le=1.6, description="animals3d: size multiplier, e.g. 1.5 = big, 0.5 = small (for opposites: big/small, tall/short)")
    tint: Optional[str] = Field(None, description="animals3d: paint the animals this color (red, blue, yellow, green, orange, purple, pink, brown, white)")
    show_number: Optional[bool] = Field(None, description="animals3d: show the big counting badge (only for counting scenes)")
    icons: Optional[List[str]] = Field(None, description="picture: 1-2 picture names from the icon catalog (eye, ear, rainbow, strawberry...) shown big and bouncing")
    sides: Optional[List[Side]] = Field(None, description="compare3d: two (or three) things shown side by side")
    # outro
    cta: Optional[str] = None


class AudioTrack(BaseModel):
    file: Optional[str] = None
    volume: float = Field(0.1, ge=0.0, le=1.0)


class VoiceTrack(BaseModel):
    file: Optional[str] = None


class Presenter(BaseModel):
    """A short muted clip of you talking, looped as a picture-in-picture bubble over the whole video."""
    file: Optional[str] = None
    position: Literal["bottom-right", "bottom-left", "top-right", "top-left"] = "bottom-right"
    size: Literal["small", "medium", "large"] = "medium"
    shape: Literal["circle", "rounded"] = "circle"


class CaptionStyle(BaseModel):
    visible: bool = True
    position: Literal["top", "center", "bottom"] = "bottom"
    size: Literal["small", "medium", "large"] = "medium"
    highlight_color: Literal["yellow", "green", "blue", "red", "white"] = "yellow"


class Scene(BaseModel):
    narration: str = Field(description="What the voice says. Wrap 1-3 key words in *stars* to highlight them in captions.")
    caption: Optional[str] = Field(None, description="Optional screen-caption text, separate from narration")
    visual: Visual


class ShortSpec(BaseModel):
    title: str = Field(description="YouTube title, under 70 characters, may end with one emoji")
    description: str = Field(description="YouTube description, 1-3 sentences, ends with #shorts")
    tags: List[str] = Field(description="5-10 lowercase tags without #")
    series: str = Field(description="Small pill label at the top, e.g. 'INTERVIEW QUESTION #2'")
    headline: str = Field(description="Persistent headline under the pill, under 28 characters")
    pinned_comment: Optional[str] = None
    format: Optional[str] = Field(None, description="Leave empty; set by the studio (for example lesson, song, explainer, myth-vs-fact)")
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    audio: AudioTrack = Field(default_factory=AudioTrack)
    voice: VoiceTrack = Field(default_factory=VoiceTrack)
    presenter: Presenter = Field(default_factory=Presenter)
    scenes: List[Scene]

    # ---- helpers -------------------------------------------------------
    @staticmethod
    def load(path: str | Path) -> "ShortSpec":
        return ShortSpec.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=2, exclude_none=True), encoding="utf-8")

    def slug(self) -> str:
        return slugify(self.headline or self.title)


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "short"


def plain(text: str) -> str:
    """Narration without the *highlight* markers, for the TTS engine."""
    return text.replace("*", "")


def json_schema() -> str:
    return json.dumps(ShortSpec.model_json_schema(), indent=1)
