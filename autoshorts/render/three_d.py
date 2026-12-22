"""Small software 3D renderer (numpy) for the "animals3d" scene.

Everything is built from ellipsoids that are ray-traced analytically (no GPU, no
extra dependency): perspective camera, depth buffer, soft sun + sky lighting,
specular highlights, rim light, ground shadows and fog. Characters are
"clay toy" animals made of ellipsoids, so a scene renders in well under a second.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

RW, RH = 540, 960          # internal render size, upscaled 2x to the full 1080x1920 phone frame
FOV = math.radians(62)
FOV_WIDE = math.radians(46)  # vertical field of view of the 16:9 frame (the horizontal one comes out much wider)


def _dims():
    """(render w, render h, output w, output h, vertical fov) for the current layout: a phone screen or a 16:9 frame."""
    from .draw import L
    if L.landscape:
        return 960, 540, 1920, 1080, FOV_WIDE
    return RW, RH, 1080, 1920, FOV
SKY_TOP = np.array([70, 150, 235], np.float32) / 255
SKY_LOW = np.array([200, 235, 250], np.float32) / 255
LIGHT = np.array([-0.45, 0.85, -0.55], np.float32)
LIGHT /= np.linalg.norm(LIGHT)
SUN_COL = np.array([1.0, 0.94, 0.82], np.float32)


@dataclass
class Ell:
    c: tuple
    r: tuple
    col: tuple
    pat: Optional[str] = None
    gloss: float = 0.0
    kind: str = "ell"      # "ell" = ellipsoid (r = radii), "box" = axis-aligned box (r = half sizes)


def rgb(*c):
    return tuple(x / 255 for x in c)


# ------------------------------------------------------------------ animals
def _eyes(parts, hc, hr, gx=0.36, gy=0.1, size=0.13, look=0.0):
    for sx in (-1, 1):
        dx, dy = sx * gx * hr / 0.55, gy * hr / 0.55
        z = -math.sqrt(max(hr * hr - dx * dx - dy * dy, 0.01))
        e = (hc[0] + dx, hc[1] + dy, hc[2] + z * 0.93)
        parts.append(Ell(e, (size, size * 1.1, size * 0.7), rgb(255, 255, 255), gloss=0.6))
        parts.append(Ell((e[0] + look * 0.03, e[1] - 0.01, e[2] - 0.06), (size * 0.55, size * 0.62, size * 0.4), rgb(20, 20, 30), gloss=1.0))
        parts.append(Ell((e[0] + 0.03 + look * 0.03, e[1] + 0.04, e[2] - 0.1), (size * 0.2, size * 0.2, size * 0.15), rgb(255, 255, 255), gloss=1.0))


def _smile(parts, hc, hr, y=-0.2, w=0.13):
    z = -math.sqrt(max(hr * hr - y * y, 0.01))
    parts.append(Ell((hc[0], hc[1] + y, hc[2] + z * 0.97), (w, 0.04, 0.04), rgb(60, 25, 30)))
    for sx in (-1, 1):
        parts.append(Ell((hc[0] + sx * 0.3 * hr / 0.55, hc[1] + y + 0.1, hc[2] + z * 0.8), (0.1, 0.07, 0.05), rgb(255, 130, 140)))


TINTS = {"red": (230, 60, 60), "blue": (70, 130, 235), "yellow": (250, 210, 50), "green": (70, 200, 90),
         "orange": (250, 140, 40), "purple": (150, 90, 220), "pink": (255, 130, 180), "brown": (150, 95, 55),
         "white": (248, 248, 248)}


def build_animal(kind: str, t: float, ph: float, tint: Optional[str] = None, mood: Optional[str] = None) -> List[Ell]:
    """One animal in local coordinates: feet on y=0, facing the camera (-z), ~2.8 tall."""
    sw = math.sin(t * 5 + ph)
    hx = 0.07 * sw
    arm = 0.18 * math.sin(t * 5 + ph + 1.5)
    P: List[Ell] = []
    A = P.append

    body = {"elephant": rgb(150, 160, 185), "monkey": rgb(150, 95, 55), "lion": rgb(240, 175, 65),
            "giraffe": rgb(248, 205, 75), "zebra": rgb(246, 246, 246), "parrot": rgb(226, 55, 55),
            "tiger": rgb(245, 145, 45), "panda": rgb(248, 248, 248), "bear": rgb(156, 98, 62),
            "frog": rgb(95, 205, 95), "rabbit": rgb(238, 232, 226)}.get(kind, rgb(200, 200, 200))
    if tint in TINTS:
        body = rgb(*TINTS[tint])
    pat = {"giraffe": "spots", "zebra": "zebra", "tiger": "tiger"}.get(kind)
    limb = rgb(40, 40, 48) if kind == "panda" else body
    belly = {"monkey": rgb(235, 195, 145), "lion": rgb(250, 225, 160), "tiger": rgb(255, 235, 205),
             "bear": rgb(190, 135, 90), "parrot": rgb(250, 130, 110), "frog": rgb(190, 240, 150)}.get(kind, body)

    if kind == "turtle":
        shell = rgb(*TINTS[tint]) if tint in TINTS else rgb(70, 150, 85)
        A(Ell((0, 0.85, 0.1), (1.0, 0.75, 0.9), shell, gloss=0.5))
        for x, z in [(0, 0.1), (-0.5, -0.2), (0.5, -0.2), (-0.45, 0.5), (0.45, 0.5)]:
            A(Ell((x, 1.35 if z == 0.1 else 1.2, z), (0.32, 0.12, 0.3), rgb(120, 195, 110), gloss=0.6))
        A(Ell((0, 0.25, 0.1), (1.05, 0.25, 0.95), rgb(235, 215, 150)))
        A(Ell((hx * 0.5, 0.95, -0.95), (0.42, 0.4, 0.42), rgb(150, 210, 120), gloss=0.2))
        _eyes(P, (hx * 0.5, 0.97, -0.95), 0.42, look=sw)
        _smile(P, (hx * 0.5, 0.97, -0.95), 0.42, y=-0.2, w=0.1)
        for sx in (-1, 1):
            A(Ell((sx * 0.7, 0.2, -0.5), (0.25, 0.2, 0.3), rgb(150, 210, 120)))
            A(Ell((sx * 0.7, 0.2, 0.7), (0.25, 0.2, 0.3), rgb(150, 210, 120)))
        A(Ell((0, 0.3, 1.1), (0.15, 0.12, 0.25), rgb(150, 210, 120)))
        return P

    tall = kind == "giraffe"
    hc = (hx, 2.0 + (1.15 if tall else 0), -0.1)
    hr = 0.6
    if tall:
        A(Ell((0, 2.25, 0.02), (0.32, 1.0, 0.3), body, pat))
    A(Ell((0, 0.98, 0.05), (0.72, 0.78, 0.62), body, pat))
    A(Ell((0, 0.9, -0.38), (0.45, 0.5, 0.3), belly))
    for sx in (-1, 1):                                   # feet + arms
        A(Ell((sx * 0.33, 0.2, -0.22), (0.3, 0.22, 0.38), limb, pat if kind != "panda" else None))
        A(Ell((sx * 0.84, 1.0 + (arm if sx > 0 else -arm), -0.12), (0.2, 0.42, 0.23), limb, pat if kind != "panda" else None))

    head_r = (hr, hr, hr)
    if kind == "zebra":
        head_r = (0.52, 0.64, 0.56)
    if kind == "frog":
        head_r = (0.75, 0.5, 0.55)
    A(Ell(hc, head_r, body, pat if kind in ("zebra", "tiger") else None, gloss=0.1))

    if kind == "elephant":
        for sx in (-1, 1):
            A(Ell((sx * 0.85 + hx, hc[1] + 0.05, 0.0), (0.45, 0.55, 0.09), body))
            A(Ell((sx * 0.82 + hx, hc[1] + 0.05, -0.05), (0.32, 0.42, 0.06), rgb(255, 170, 185)))
        sway = 0.1 * sw
        for i, (y, r) in enumerate([(1.72, 0.24), (1.42, 0.21), (1.14, 0.19), (0.92, 0.17)]):
            A(Ell((hx + sway * i * 0.5 + (0.1 * i if i > 2 else 0), y, -0.55 - 0.08 * i), (r, r * 1.2, r), body, gloss=0.1))
    elif kind == "monkey":
        A(Ell((hx, hc[1] - 0.08, hc[2] - 0.38), (0.4, 0.34, 0.2), rgb(238, 198, 150)))
        for sx in (-1, 1):
            A(Ell((sx * 0.66 + hx, hc[1] + 0.08, -0.12), (0.22, 0.22, 0.1), body))
            A(Ell((sx * 0.66 + hx, hc[1] + 0.08, -0.2), (0.14, 0.14, 0.06), rgb(238, 198, 150)))
        for i, (x, y) in enumerate([(0.85, 0.35), (1.0, 0.7), (1.08, 1.05), (1.0, 1.4), (0.88, 1.65)]):
            A(Ell((x + 0.04 * sw * i, y, 0.2), (0.13, 0.17, 0.13), body))
    elif kind == "lion":
        A(Ell((hx, hc[1] + 0.02, 0.18), (1.0, 1.0, 0.5), rgb(168, 88, 32)))
        A(Ell(hc, head_r, body))
        A(Ell((hx, hc[1] - 0.2, hc[2] - 0.45), (0.3, 0.22, 0.17), rgb(252, 230, 170)))
        A(Ell((hx, hc[1] - 0.08, hc[2] - 0.6), (0.1, 0.07, 0.06), rgb(90, 40, 40), gloss=0.5))
        for sx in (-1, 1):
            A(Ell((sx * 0.46 + hx, hc[1] + 0.56, -0.12), (0.18, 0.18, 0.1), body))
        for i, (x, y) in enumerate([(0.8, 0.3), (0.95, 0.6), (1.0, 0.95)]):
            A(Ell((x, y, 0.3), (0.1, 0.17, 0.1), body))
        A(Ell((1.0, 1.15, 0.3), (0.17, 0.2, 0.17), rgb(168, 88, 32)))
    elif kind == "giraffe":
        A(Ell((hx, hc[1] - 0.2, hc[2] - 0.38), (0.34, 0.26, 0.24), rgb(252, 232, 190)))
        for sx in (-1, 1):
            A(Ell((sx * 0.16 + hx, hc[1] + 0.68, -0.05), (0.06, 0.24, 0.06), rgb(150, 95, 45)))
            A(Ell((sx * 0.16 + hx, hc[1] + 0.95, -0.05), (0.11, 0.11, 0.11), rgb(110, 65, 35), gloss=0.3))
            A(Ell((sx * 0.58 + hx, hc[1] + 0.25, 0.0), (0.24, 0.11, 0.09), body))
    elif kind == "zebra":
        A(Ell((hx, hc[1] - 0.22, hc[2] - 0.38), (0.34, 0.3, 0.2), rgb(70, 60, 60)))
        A(Ell((hx, hc[1] + 0.62, hc[2] + 0.05), (0.09, 0.2, 0.34), rgb(30, 30, 36)))
        for sx in (-1, 1):
            A(Ell((sx * 0.3 + hx, hc[1] + 0.7, 0.0), (0.12, 0.3, 0.09), body, pat))
    elif kind == "parrot":
        for sx in (-1, 1):
            A(Ell((sx * 0.92, 1.0 + (arm if sx > 0 else -arm) * 0.6, 0.1), (0.22, 0.62, 0.34), rgb(50, 115, 225)))
            A(Ell((sx * 0.95, 0.55 + (arm if sx > 0 else -arm) * 0.6, 0.12), (0.17, 0.3, 0.3), rgb(255, 210, 50)))
            A(Ell((sx * 0.2, 0.32, 0.62), (0.15, 0.55, 0.1), rgb(40, 190, 140)))
        A(Ell((hx, hc[1] - 0.12, hc[2] - 0.55), (0.17, 0.12, 0.2), rgb(255, 195, 45), gloss=0.5))
        A(Ell((hx, hc[1] - 0.3, hc[2] - 0.5), (0.12, 0.09, 0.14), rgb(240, 150, 30), gloss=0.5))
        A(Ell((hx, hc[1] + 0.52, hc[2] + 0.05), (0.12, 0.3, 0.14), rgb(255, 210, 50)))
    elif kind == "tiger":
        A(Ell((hx, hc[1] - 0.2, hc[2] - 0.45), (0.3, 0.22, 0.17), rgb(255, 238, 215)))
        A(Ell((hx, hc[1] - 0.08, hc[2] - 0.6), (0.1, 0.07, 0.06), rgb(240, 110, 120), gloss=0.5))
        for sx in (-1, 1):
            A(Ell((sx * 0.46 + hx, hc[1] + 0.52, -0.1), (0.2, 0.2, 0.1), body, "tiger"))
        for x, y in [(0.8, 0.3), (0.95, 0.6), (1.0, 0.95), (0.9, 1.2)]:
            A(Ell((x, y, 0.3), (0.12, 0.18, 0.12), body, "tiger"))
    elif kind == "panda":
        for sx in (-1, 1):
            A(Ell((sx * 0.5 + hx, hc[1] + 0.52, -0.05), (0.22, 0.22, 0.12), rgb(35, 35, 42)))
            A(Ell((sx * 0.24 + hx, hc[1] + 0.12, hc[2] - 0.44), (0.17, 0.24, 0.1), rgb(35, 35, 42)))
            A(Ell((sx * 0.33, 0.2, -0.22), (0.3, 0.22, 0.38), rgb(40, 40, 48)))
        A(Ell((hx, hc[1] - 0.12, hc[2] - 0.55), (0.12, 0.08, 0.07), rgb(35, 35, 42), gloss=0.6))
    elif kind == "bear":
        A(Ell((hx, hc[1] - 0.18, hc[2] - 0.45), (0.3, 0.24, 0.17), rgb(205, 150, 105)))
        A(Ell((hx, hc[1] - 0.06, hc[2] - 0.62), (0.11, 0.08, 0.06), rgb(45, 30, 30), gloss=0.6))
        for sx in (-1, 1):
            A(Ell((sx * 0.5 + hx, hc[1] + 0.5, -0.05), (0.22, 0.22, 0.12), body))
            A(Ell((sx * 0.5 + hx, hc[1] + 0.5, -0.13), (0.13, 0.13, 0.06), rgb(205, 150, 105)))
    elif kind == "rabbit":
        for sx in (-1, 1):
            A(Ell((sx * 0.27 + hx, hc[1] + 0.95, -0.05), (0.15, 0.62, 0.09), body))
            A(Ell((sx * 0.27 + hx, hc[1] + 0.95, -0.11), (0.08, 0.5, 0.05), rgb(255, 170, 185)))
        A(Ell((hx, hc[1] - 0.1, hc[2] - 0.56), (0.1, 0.07, 0.06), rgb(255, 140, 160), gloss=0.6))
        A(Ell((0, 0.7, 0.75), (0.28, 0.28, 0.28), rgb(255, 255, 255)))
    elif kind == "frog":
        for sx in (-1, 1):
            A(Ell((sx * 0.38 + hx, hc[1] + 0.45, hc[2] - 0.12), (0.26, 0.26, 0.26), body, gloss=0.3))
        _eyes(P, (hc[0], hc[1] + 0.42, hc[2] + 0.02), 0.5, gx=0.38, gy=0.0, size=0.2)
        A(Ell((hx, hc[1] - 0.28, hc[2] - 0.38), (0.5, 0.05, 0.1), rgb(70, 30, 35)))
        return P

    # face: eyes + smile (frog handled above)
    _eyes(P, hc, hr, look=sw)
    if kind not in ("panda",):
        pass
    if mood == "sad":
        z = -math.sqrt(max(hr * hr - 0.3 ** 2, 0.01))
        A(Ell((hc[0], hc[1] - 0.3, hc[2] + z * 0.97), (0.07, 0.05, 0.04), rgb(60, 25, 30)))     # tiny frown "o"
        for sx in (-1, 1):
            A(Ell((hc[0] + sx * 0.3, hc[1] + 0.33, hc[2] - hr * 0.8), (0.17, 0.04, 0.04), rgb(60, 40, 35)))   # brows
        A(Ell((hc[0] + 0.24, hc[1] - 0.12, hc[2] - hr * 0.9), (0.05, 0.09, 0.04), rgb(110, 190, 255), gloss=1.0))  # tear
    else:
        _smile(P, hc, hr, y=-0.27 if kind in ("lion", "tiger", "bear", "zebra", "elephant", "giraffe", "monkey") else -0.3)
    if kind in ("elephant", "monkey", "parrot"):
        pass
    return P


# ------------------------------------------------------------------ objects
OBJECTS = ["ball", "apple", "sun", "leaf", "carrot", "grapes", "flower", "cloud", "egg", "cube", "door", "window",
           "wheel", "triangle", "star"]


def build_object(kind: str, t: float, ph: float, tint: Optional[str] = None) -> List[Ell]:
    """A toy-like 3D object, feet on y=0, ~2 tall, facing the camera (-z)."""
    P: List[Ell] = []
    A = P.append
    sw = math.sin(t * 4 + ph)

    def c(default):
        return rgb(*TINTS[tint]) if tint in TINTS else rgb(*default)

    def face(center, r, y=0.0):
        _eyes(P, center, r, look=sw)
        _smile(P, center, r, y=y)

    if kind == "ball":
        A(Ell((0, 1.0, 0), (0.95, 0.95, 0.95), c((235, 60, 60)), gloss=0.9))
        A(Ell((0, 1.0, -0.02), (0.96, 0.17, 0.96), rgb(255, 255, 255), gloss=0.5))
    elif kind == "apple":
        A(Ell((0, 0.95, 0), (0.9, 0.82, 0.85), c((225, 40, 45)), gloss=0.9))
        A(Ell((0, 1.78, 0), (0.07, 0.26, 0.07), rgb(110, 70, 40)))
        A(Ell((0.3, 1.78, 0), (0.3, 0.1, 0.14), rgb(60, 180, 70), gloss=0.3))
    elif kind == "sun":
        A(Ell((0, 1.3, 0), (0.85, 0.85, 0.85), c((255, 205, 40)), gloss=0.3))
        for i in range(10):
            a = i / 10 * 2 * math.pi + t * 0.8
            A(Ell((math.cos(a) * 1.3, 1.3 + math.sin(a) * 1.3, 0), (0.17, 0.17, 0.17), c((255, 170, 30))))
        face((0, 1.3, -0.1), 0.85, y=-0.28)
    elif kind == "leaf":
        A(Ell((0, 1.1, 0), (0.62, 1.0, 0.1), c((60, 185, 75)), gloss=0.3))
        A(Ell((0, 1.1, -0.1), (0.05, 0.85, 0.05), rgb(190, 240, 170)))
        A(Ell((0, 0.1, 0), (0.06, 0.3, 0.06), rgb(110, 80, 40)))
    elif kind == "carrot":
        for y, rx, ry in [(1.7, 0.5, 0.3), (1.35, 0.42, 0.35), (0.95, 0.33, 0.4), (0.55, 0.23, 0.4), (0.2, 0.1, 0.22)]:
            A(Ell((0, y, 0), (rx, ry, rx), c((250, 130, 30)), gloss=0.2))
        for dx, h in [(-0.2, 0.3), (0, 0.4), (0.2, 0.3)]:
            A(Ell((dx, 2.1 + h * 0.5, 0), (0.1, h, 0.1), rgb(60, 180, 70)))
    elif kind == "grapes":
        pts = [(-0.4, 1.9), (0, 1.95), (0.4, 1.9), (-0.2, 1.45), (0.2, 1.45), (0, 1.0), (-0.45, 1.5), (0.45, 1.5)]
        for x, y in pts:
            A(Ell((x, y, 0), (0.3, 0.3, 0.3), c((130, 60, 190)), gloss=0.9))
        A(Ell((0, 2.35, 0), (0.07, 0.25, 0.07), rgb(110, 80, 40)))
        A(Ell((0.2, 2.3, 0), (0.25, 0.1, 0.13), rgb(60, 180, 70)))
    elif kind == "flower":
        A(Ell((0, 0.8, 0), (0.09, 0.8, 0.09), rgb(60, 170, 70)))
        A(Ell((0.3, 0.6, 0), (0.3, 0.1, 0.14), rgb(60, 180, 70)))
        for i in range(8):
            a = i / 8 * 2 * math.pi + 0.3 * sw * 0.2
            A(Ell((math.cos(a) * 0.6, 1.95 + math.sin(a) * 0.6, 0), (0.33, 0.33, 0.14), c((255, 130, 180)), gloss=0.3))
        A(Ell((0, 1.95, -0.1), (0.36, 0.36, 0.2), rgb(255, 205, 40)))
    elif kind == "cloud":
        for x, y, rx, ry in [(-0.7, 1.2, 0.6, 0.5), (0, 1.55, 0.75, 0.65), (0.7, 1.2, 0.6, 0.5), (0, 1.1, 1.1, 0.45)]:
            A(Ell((x, y + 0.2 * sw * 0.2, 0), (rx, ry, 0.5), c((250, 252, 255))))
        face((0, 1.3, -0.35), 0.6, y=-0.25)
    elif kind == "egg":
        A(Ell((0, 1.0, 0), (0.7, 0.95, 0.7), c((255, 245, 225)), gloss=0.8))
    elif kind == "cube":
        A(Ell((0, 0.9, 0), (0.85, 0.85, 0.85), c((70, 140, 235)), gloss=0.6, kind="box"))
    elif kind == "door":
        A(Ell((0, 1.25, 0), (0.75, 1.25, 0.12), c((150, 95, 55)), gloss=0.3, kind="box"))
        A(Ell((0, 1.25, -0.13), (0.55, 1.0, 0.04), c((175, 115, 70)), kind="box"))
        A(Ell((0.5, 1.2, -0.2), (0.1, 0.1, 0.1), rgb(255, 205, 40), gloss=1.0))
    elif kind == "window":
        A(Ell((0, 1.3, 0), (1.0, 1.0, 0.1), rgb(250, 250, 250), kind="box"))
        for dx in (-0.45, 0.45):
            for dy in (-0.45, 0.45):
                A(Ell((dx, 1.3 + dy, -0.08), (0.4, 0.4, 0.05), c((150, 210, 250)), gloss=1.0, kind="box"))
    elif kind == "wheel":
        A(Ell((0, 1.05, 0), (1.0, 1.0, 0.25), rgb(40, 40, 48), gloss=0.2))
        A(Ell((0, 1.05, -0.06), (0.7, 0.7, 0.25), c((200, 205, 215)), gloss=0.7))
        A(Ell((0, 1.05, -0.12), (0.22, 0.22, 0.25), rgb(110, 115, 125), gloss=0.8))
    elif kind == "triangle":
        for i, hw in enumerate([1.1, 0.9, 0.7, 0.5, 0.3, 0.12]):
            A(Ell((0, 0.2 + i * 0.3, 0), (hw, 0.16, 0.3), c((225, 70, 60)), gloss=0.3, kind="box"))
    elif kind == "star":
        A(Ell((0, 1.15, 0), (0.55, 0.55, 0.25), c((255, 205, 40)), gloss=0.7))
        for i in range(5):
            a = math.pi / 2 + i * 2 * math.pi / 5
            for k, (rr, size) in enumerate([(0.75, 0.3), (1.05, 0.18)]):
                A(Ell((math.cos(a) * rr, 1.15 + math.sin(a) * rr, 0), (size, size, 0.2), c((255, 205, 40)), gloss=0.7))
    elif kind == "snowman":
        for y, r in [(0.7, 0.8), (1.85, 0.58), (2.7, 0.42)]:
            A(Ell((0, y, 0), (r, r, r), rgb(245, 250, 255), gloss=0.3))
        A(Ell((0, 3.1, 0), (0.55, 0.07, 0.55), rgb(30, 30, 40)))
        A(Ell((0, 3.4, 0), (0.3, 0.32, 0.3), rgb(30, 30, 40)))
        A(Ell((0, 2.68, -0.45), (0.07, 0.07, 0.3), rgb(255, 140, 30)))
        for sx in (-1, 1):
            A(Ell((sx * 0.17, 2.85, -0.36), (0.06, 0.06, 0.05), rgb(20, 20, 25), gloss=0.8))
            A(Ell((sx * 0.75, 1.9, 0), (0.45, 0.05, 0.05), rgb(110, 75, 40)))
        A(Ell((0, 2.28, 0), (0.5, 0.12, 0.5), rgb(220, 50, 60)))
        for y in (1.7, 2.0):
            A(Ell((0, y, -0.55), (0.07, 0.07, 0.05), rgb(20, 20, 25)))
    elif kind == "balloon":
        A(Ell((0, 2.3, 0), (0.68, 0.85, 0.68), c((235, 50, 60)), gloss=0.95))
        A(Ell((0, 1.4, 0), (0.1, 0.1, 0.1), c((200, 40, 50))))
        for y in (1.1, 0.7, 0.3):
            A(Ell((0.03 * math.sin(t * 3 + y), y, 0), (0.025, 0.22, 0.025), rgb(200, 200, 210)))
    elif kind == "tree":
        A(Ell((0, 1.0, 0), (0.3, 1.1, 0.3), rgb(140, 95, 55)))
        for x, y, r in [(0, 2.5, 0.95), (-0.55, 2.15, 0.65), (0.55, 2.15, 0.65), (0, 3.15, 0.65)]:
            A(Ell((x, y, 0), (r, r * 0.9, r), rgb(50, 160, 70), gloss=0.2))
    elif kind in ("box_in", "box_out"):
        ox = 0.0 if kind == "box_in" else -0.7
        A(Ell((ox, 0.1, 0), (1.1, 0.1, 0.85), rgb(150, 100, 60), kind="box"))
        A(Ell((ox, 0.6, 0.78), (1.1, 0.5, 0.08), rgb(170, 115, 70), kind="box"))
        for sx in (-1, 1):
            A(Ell((ox + sx * 1.02, 0.6, 0), (0.08, 0.5, 0.85), rgb(160, 108, 65), kind="box"))
        A(Ell((ox, 0.3, -0.78), (1.1, 0.2, 0.08), rgb(175, 120, 72), kind="box"))
        if kind == "box_in":
            A(Ell((0, 0.75, 0.0), (0.5, 0.5, 0.5), rgb(235, 60, 60), gloss=0.9))
        else:
            A(Ell((1.45, 0.5, -0.1), (0.5, 0.5, 0.5), rgb(235, 60, 60), gloss=0.9))
    else:
        A(Ell((0, 1.0, 0), (0.9, 0.9, 0.9), c((200, 200, 200))))
    return P


# ------------------------------------------------------------------ scene
LAYOUT = {1: [1], 2: [2], 3: [3], 4: [2, 2], 5: [3, 2], 6: [3, 3], 7: [4, 3], 8: [4, 4], 9: [3, 3, 3], 10: [4, 3, 3]}
SCALE = {1: 1.15, 2: 1.0, 3: 0.76, 4: 0.85, 5: 0.76, 6: 0.74, 7: 0.6, 8: 0.6, 9: 0.58, 10: 0.58}


def _back(k):
    return 1.0 + 0.0 * k


def _decor() -> List[Ell]:
    P: List[Ell] = []
    for x, z, r, c in [(-30, 55, 22, (70, 150, 120)), (14, 60, 26, (90, 165, 125)), (42, 50, 20, (80, 155, 115)),
                       (-8, 70, 30, (120, 185, 150))]:
        P.append(Ell((x, r * 0.15 - 2, z), (r * 1.6, r, r * 0.7), rgb(*c)))
    for sx in (-1, 1):                                    # palm trees
        for i, (dx, y) in enumerate([(0, 0.8), (0.1, 1.9), (0.3, 3.0), (0.55, 4.0), (0.85, 4.9)]):
            P.append(Ell((sx * (5.4 - dx), y, 5.5), (0.3 - i * 0.03, 0.8, 0.3 - i * 0.03), rgb(150, 100, 60)))
        top = (sx * 4.5, 5.3, 5.5)
        for ox, oy, oz, rx in [(-1.3, -0.25, 0, 1.3), (1.3, -0.25, 0, 1.3), (0, -0.25, -1.2, 1.1), (0, -0.25, 1.2, 1.1), (0, 0.15, 0, 1.0)]:
            P.append(Ell((top[0] + ox, top[1] + oy, top[2] + oz), (rx, 0.22, max(0.5, rx * 0.55) if oz == 0 else 0.7), rgb(40, 150, 70)))
    for i, x in enumerate(np.linspace(-9, 9, 9)):         # bushes with flowers
        z = 8.5 + (i % 3) * 1.2
        P.append(Ell((x, 0.75, z), (1.5, 0.85, 1.0), rgb(40, 140 + (i % 2) * 20, 70)))
        P.append(Ell((x + 0.5, 1.45, z - 0.8), (0.17, 0.17, 0.17), [rgb(255, 90, 120), rgb(255, 220, 60), rgb(255, 255, 255)][i % 3], gloss=0.4))
    return P


_DECOR = None


def camera_basis(cam, target):
    f = np.array(target, np.float32) - np.array(cam, np.float32)
    f /= np.linalg.norm(f)
    r = np.cross([0, 1, 0], f).astype(np.float32)
    r /= np.linalg.norm(r)
    u = np.cross(f, r).astype(np.float32)
    return f, r, u


def _pattern(kind, pl):
    """Darkening mask for procedural body patterns, pl = local unit-sphere coords (n,3)."""
    x, y, z = pl[:, 0], pl[:, 1], pl[:, 2]
    if kind == "zebra":
        return (np.sin(y * 11 + x * 2.5) > 0.35).astype(np.float32), np.array([0.12, 0.12, 0.14], np.float32)
    if kind == "tiger":
        return (np.sin(x * 10 + y * 3 + np.sin(y * 7) * 1.2) > 0.55).astype(np.float32), np.array([0.1, 0.06, 0.04], np.float32)
    if kind == "spots":
        return ((np.sin(x * 7) * np.sin(y * 7 + 1) * np.cos(z * 3 + 0.5)) > 0.12).astype(np.float32), np.array([0.62, 0.36, 0.14], np.float32)
    return None, None


def render(ells: List[Ell], cam, target, shadows, w=None, h=None) -> np.ndarray:
    """Ray-trace ellipsoids + ground + sky. Returns float32 (h, w, 3) in 0..1."""
    rw, rh, _, _, fov = _dims()
    w, h = w or rw, h or rh
    f, r, u = camera_basis(cam, target)
    cam = np.array(cam, np.float32)
    th = math.tan(fov / 2)
    aspect = w / h
    xs = ((np.arange(w, dtype=np.float32) + 0.5) / w * 2 - 1) * th * aspect
    ys = (1 - (np.arange(h, dtype=np.float32) + 0.5) / h * 2) * th
    D = f[None, None, :] + xs[None, :, None] * r[None, None, :] + ys[:, None, None] * u[None, None, :]
    D /= np.linalg.norm(D, axis=2, keepdims=True)

    # sky
    k = np.clip(D[..., 1] * 1.6, 0, 1)[..., None]
    img = SKY_LOW * (1 - k) + SKY_TOP * k
    sun = np.clip((D * (LIGHT * np.array([1, 1, 1], np.float32))).sum(2), 0, 1) ** 220
    img = img + sun[..., None] * np.array([1.0, 0.9, 0.6], np.float32) * 1.2

    depth = np.full((h, w), 1e9, np.float32)
    col = np.zeros((h, w, 3), np.float32)
    nrm = np.zeros((h, w, 3), np.float32)
    gls = np.zeros((h, w), np.float32)
    kind = np.zeros((h, w), np.float32)  # 1 = animal-ish (ao applies)

    # ground plane y=0
    with np.errstate(divide="ignore", invalid="ignore"):
        tg = np.where(D[..., 1] < -1e-4, -cam[1] / D[..., 1], 1e9).astype(np.float32)
    gmask = tg < 1e8
    depth[gmask] = tg[gmask]
    gx = cam[0] + D[..., 0] * tg
    gz = cam[2] + D[..., 2] * tg
    stripe = ((np.floor(gx * 0.6) + np.floor(gz * 0.6)) % 2).astype(np.float32)
    grass = np.array([0.30, 0.68, 0.30], np.float32) * (0.92 + 0.08 * stripe)[..., None]
    grass = grass * (0.94 + 0.06 * np.sin(gx * 2.3) * np.sin(gz * 2.1))[..., None]
    col[gmask] = grass[gmask]
    nrm[gmask] = (0, 1, 0)
    for cx, cz, rx, rz, a in shadows:                     # soft blob shadows on grass
        dd = ((gx - cx) / rx) ** 2 + ((gz - cz) / rz) ** 2
        col *= (1 - a * np.exp(-dd * 1.6) * gmask)[..., None]

    # ellipsoids, culled by screen bounding box
    tanv = th
    for e in ells:
        c = np.array(e.c, np.float32)
        rel = c - cam
        zc = float(rel @ f)
        if zc < 0.3:
            continue
        rmax = float(np.linalg.norm(e.r)) if e.kind == "box" else max(e.r)
        sx = (float(rel @ r) / (zc * tanv * aspect) * 0.5 + 0.5) * w
        sy = (0.5 - float(rel @ u) / (zc * tanv) * 0.5) * h
        pr = rmax / (zc * tanv) * 0.5 * h * 1.35 + 3
        x0, x1 = int(max(0, sx - pr)), int(min(w, sx + pr + 1))
        y0, y1 = int(max(0, sy - pr)), int(min(h, sy + pr + 1))
        if x1 <= x0 or y1 <= y0:
            continue
        rr = np.array(e.r, np.float32)
        if e.kind == "box":
            Dsub = D[y0:y1, x0:x1]
            with np.errstate(divide="ignore", invalid="ignore"):
                inv = 1.0 / np.where(np.abs(Dsub) < 1e-6, 1e-6, Dsub)
            t1, t2 = (c - rr - cam) * inv, (c + rr - cam) * inv
            tn, tf = np.minimum(t1, t2), np.maximum(t1, t2)
            tmin, tmax = tn.max(2), tf.min(2)
            sub = depth[y0:y1, x0:x1]
            m = (tmax > tmin) & (tmin > 0.01) & (tmin < sub)
            if not m.any():
                continue
            sub[m] = tmin[m]
            ax = tn.argmax(2)[m]
            n = np.zeros((ax.size, 3), np.float32)
            n[np.arange(ax.size), ax] = -np.sign(Dsub[m][np.arange(ax.size), ax])
            col[y0:y1, x0:x1][m] = np.array(e.col, np.float32)
            nrm[y0:y1, x0:x1][m] = n
            gls[y0:y1, x0:x1][m] = e.gloss
            kind[y0:y1, x0:x1][m] = 1
            continue
        o = (cam - c) / rr
        d = D[y0:y1, x0:x1] / rr
        a = (d * d).sum(2)
        b = (d * o).sum(2)
        cc = float(o @ o) - 1
        disc = b * b - a * cc
        ok = disc > 0
        t = (-b - np.sqrt(np.where(ok, disc, 0))) / a
        sub = depth[y0:y1, x0:x1]
        m = ok & (t > 0.01) & (t < sub)
        if not m.any():
            continue
        sub[m] = t[m]
        p = cam + D[y0:y1, x0:x1][m] * t[m][:, None]
        n = (p - c) / (rr * rr)
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        base = np.tile(np.array(e.col, np.float32), (n.shape[0], 1))
        if e.pat:
            mask, dark = _pattern(e.pat, (p - c) / rr)
            if mask is not None:
                base = base * (1 - mask[:, None]) + dark[None, :] * mask[:, None]
        col[y0:y1, x0:x1][m] = base
        nrm[y0:y1, x0:x1][m] = n
        gls[y0:y1, x0:x1][m] = e.gloss
        kind[y0:y1, x0:x1][m] = 1

    # shading
    hit = depth < 1e8
    pos = cam[None, None, :] + D * np.where(hit, depth, 0)[..., None]
    V = -D
    ndl = (nrm * LIGHT).sum(2)
    diff = np.clip(ndl * 0.5 + 0.5, 0, 1) ** 1.6
    hemi = np.clip(nrm[..., 1] * 0.5 + 0.5, 0, 1)[..., None]
    amb = np.array([0.42, 0.52, 0.32], np.float32) * (1 - hemi) + np.array([0.62, 0.72, 0.92], np.float32) * hemi
    ao = np.where(kind > 0, 0.62 + 0.38 * np.clip(pos[..., 1] / 0.8, 0, 1), 1.0)[..., None]
    lit = col * (amb * 0.62 * ao + SUN_COL * diff[..., None] * 0.78)
    H_ = LIGHT[None, None, :] + V
    H_ /= np.linalg.norm(H_, axis=2, keepdims=True)
    spec = np.clip((nrm * H_).sum(2), 0, 1) ** 48 * gls
    rim = np.clip(1 - (nrm * V).sum(2), 0, 1) ** 3 * 0.22 * (kind > 0)
    lit = lit + spec[..., None] * 0.9 + rim[..., None] * np.array([0.8, 0.9, 1.0], np.float32)
    fog = np.clip((depth - 12) / 55, 0, 1)[..., None] ** 0.8
    horizon = SKY_LOW * 0.95
    lit = lit * (1 - fog) + horizon * fog
    img = np.where(hit[..., None], lit, img)
    img = np.clip(img, 0, 1)
    img = img ** (1 / 1.1)
    return img


def scene_image(animal: str, count: int, lt: float, dur: float, tint: Optional[str] = None, obj: Optional[str] = None, size: float = 1.0):
    """PIL image (RGB 1020x1000) of `count` animals popping in one by one, plus how many are visible."""
    from PIL import Image
    global _DECOR
    if _DECOR is None:
        _DECOR = _decor()
    count = max(1, min(10, int(count)))
    rows = LAYOUT[count]
    s = min(1.3, SCALE[count] * max(0.3, min(1.6, size or 1.0)))
    tapp = lambda i: 0.35 + i * min(0.7, 0.62 * dur / count)
    ells: List[Ell] = list(_DECOR)
    shadows = []
    visible = 0
    idx = 0
    for ri, n in enumerate(rows):
        z = ri * 3.4 * s
        for ci in range(n):
            x = (ci - (n - 1) / 2) * 2.3 * s
            if idx >= count:
                break
            k = lt - tapp(idx)
            if k >= 0:
                visible += 1
                pop = min(1.0, k / 0.45)
                back = 1 + 0.35 * math.sin(pop * math.pi) * (1 - pop) * 3 if pop < 1 else 1.0   # overshoot
                sc = s * max(0.01, (1 - (1 - pop) ** 3) * back)
                hop = abs(math.sin(lt * 3.6 + idx * 0.9)) * 0.28 * s
                if k < 0.45:
                    hop += (1 - pop) * 2.3 * s
                squash = 1 + 0.05 * math.sin(lt * 7.2 + idx * 0.9)
                for e in (build_object(obj, lt, idx * 0.9, tint) if obj else build_animal(animal, lt, idx * 0.9, tint)):
                    ells.append(Ell((x + e.c[0] * sc, hop + e.c[1] * sc * squash, z + e.c[2] * sc),
                                    (e.r[0] * sc, e.r[1] * sc * squash, e.r[2] * sc), e.col, e.pat, e.gloss, e.kind))
                shadows.append((x + 0.4 * sc, z + 0.35 * sc, 1.05 * sc, 0.7 * sc, 0.55 * min(1.0, pop)))
            idx += 1
    sway = math.sin(lt * 0.9) * 0.9
    nr = len(rows)
    cam = (sway, 3.0 + 1.9 * (nr - 1), -6.6 - 0.45 * count ** 0.5)
    target = (sway * 0.3, 1.3 + 0.5 * (nr - 1), 1.6 * nr)
    if _dims()[2] > _dims()[3]:      # widescreen: pull back and aim a little lower so the heading does not cover the animals
        cam = (cam[0], cam[1] - 0.2 + 0.5 * nr, cam[2] - 0.2 - 0.4 * nr)
        target = (target[0], target[1] + 0.9, target[2])
    img = render(ells, cam, target, shadows)
    im = Image.fromarray((img * 255).astype(np.uint8), "RGB")
    return im.resize(_dims()[2:4], Image.Resampling.BICUBIC), visible


def project(p, cam, target, w=None, h=None):
    """World point -> render-pixel (x, y)."""
    rw, rh, _, _, fov = _dims()
    w, h = w or rw, h or rh
    f, r, u = camera_basis(cam, target)
    rel = np.array(p, np.float32) - np.array(cam, np.float32)
    zc = float(rel @ f)
    th = math.tan(fov / 2)
    return (float(rel @ r) / (zc * th * (w / h)) * 0.5 + 0.5) * w, (0.5 - float(rel @ u) / (zc * th) * 0.5) * h


def compare_image(sides, lt: float, dur: float):
    """PIL image of 2-3 things side by side, plus the on-image x of each one (for labels)."""
    from PIL import Image
    global _DECOR
    if _DECOR is None:
        _DECOR = _decor()
    ells: List[Ell] = list(_DECOR)
    shadows = []
    n = len(sides)
    gap = 3.3 if n == 2 else 3.0
    xs = []
    for i, sd in enumerate(sides):
        x = (i - (n - 1) / 2) * gap
        k = lt - (0.3 + i * min(1.2, dur * 0.25))
        xs.append(x)
        if k < 0:
            continue
        pop = min(1.0, k / 0.45)
        sc = max(0.01, sd.scale * (1 - (1 - pop) ** 3))
        hop = abs(math.sin(lt * 3.6 * sd.speed)) * 0.3 * sc
        if k < 0.45:
            hop += (1 - pop) * 2.5
        base = sd.z
        parts = build_object(sd.obj, lt * sd.speed, i, sd.tint) if sd.obj else build_animal(sd.animal or "lion", lt * sd.speed, i * 0.9, sd.tint, sd.mood)
        for e in parts:
            ells.append(Ell((x + e.c[0] * sc, hop + sd.lift + e.c[1] * sc, base + e.c[2] * sc),
                            (e.r[0] * sc, e.r[1] * sc, e.r[2] * sc), e.col, e.pat, e.gloss, e.kind))
        shadows.append((x + 0.4 * sc, base + 0.35 * sc, 1.05 * sc, 0.7 * sc, 0.55 * min(1.0, pop) * (0.5 if sd.lift else 1.0)))
    sway = math.sin(lt * 0.9) * 0.6
    cam = (sway, 3.4, -9.4)
    target = (sway * 0.3, 1.9, 0.0)
    img = render(ells, cam, target, shadows)
    im = Image.fromarray((img * 255).astype(np.uint8), "RGB").resize(_dims()[2:4], Image.Resampling.BICUBIC)
    px = []
    for i, sd in enumerate(sides):
        sx, _ = project((xs[i], 0, sd.z), cam, target)
        px.append(sx / _dims()[0] * _dims()[2])
    vx, vy = project((0, 1.4, 0), cam, target)
    return im, px, (vx / _dims()[0] * _dims()[2], vy / _dims()[1] * _dims()[3])


def backdrop_image(lt: float):
    """The empty jungle (sky, hills, trees) with a gently swaying camera, for picture scenes."""
    from PIL import Image
    global _DECOR
    if _DECOR is None:
        _DECOR = _decor()
    sway = math.sin(lt * 0.9) * 0.9
    img = render(list(_DECOR), (sway, 3.2, -8.8), (sway * 0.3, 2.0, 0.5), [])
    return Image.fromarray((img * 255).astype(np.uint8), "RGB").resize(_dims()[2:4], Image.Resampling.BICUBIC)


def cheer_image(lt: float, dur: float):
    """Celebration: 5 different animals hopping + falling confetti. Returns a PIL image."""
    from PIL import Image
    global _DECOR
    if _DECOR is None:
        _DECOR = _decor()
    ells: List[Ell] = list(_DECOR)
    shadows = []
    kinds = ["parrot", "lion", "elephant", "panda", "monkey"]
    for i, k in enumerate(kinds):
        x = (i - 2) * 2.3
        z = 0.0 if i % 2 == 0 else 1.2
        kk = lt - 0.2 - i * 0.12
        if kk < 0:
            continue
        pop = min(1.0, kk / 0.4)
        sc = 0.8 * (1 - (1 - pop) ** 3)
        hop = abs(math.sin(lt * 4.4 + i * 1.3)) * 0.9 * sc
        for e in build_animal(k, lt * 1.6, i * 0.9):
            ells.append(Ell((x + e.c[0] * sc, hop + e.c[1] * sc, z + e.c[2] * sc), (e.r[0] * sc, e.r[1] * sc, e.r[2] * sc), e.col, e.pat, e.gloss, e.kind))
        shadows.append((x + 0.3 * sc, z + 0.3 * sc, sc, 0.7 * sc, 0.5 * pop))
    rng = np.random.RandomState(7)
    cols = [rgb(255, 80, 90), rgb(255, 210, 60), rgb(80, 170, 255), rgb(120, 220, 120), rgb(255, 140, 210), rgb(170, 120, 255)]
    for j in range(46):
        x0, z0, ph, sp = rng.uniform(-5.5, 5.5), rng.uniform(-1.5, 3.5), rng.uniform(0, 6.3), rng.uniform(0.35, 0.7)
        y = 7.5 - ((lt * sp * 2.0 + ph) % 6.3) / 6.3 * 7.2
        ells.append(Ell((x0 + math.sin(lt * 2 + ph) * 0.4, y, z0), (0.13, 0.13, 0.04), cols[j % 6], gloss=0.8))
    cam = (0.0, 3.2, -8.8)
    tgt = (0.0, 3.0, 0.5) if _dims()[2] > _dims()[3] else (0.0, 2.0, 0.5)      # widescreen: animals sit low, the title has the sky
    img = render(ells, cam, tgt, shadows)
    return Image.fromarray((img * 255).astype(np.uint8), "RGB").resize(_dims()[2:4], Image.Resampling.BICUBIC)
