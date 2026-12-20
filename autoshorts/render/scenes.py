"""Animated scene templates.

Each template draws one scene at local time `lt` (seconds since the scene
started). `prev` is the previous scene's Visual, so a flow diagram that
continues from the last scene doesn't re-animate boxes that are already
on screen.
"""
from __future__ import annotations

import math
import re

from PIL import ImageDraw

from ..spec import Visual
from .draw import (BG, BLUE, DARK, GREY, GRN, H, NODE_CYCLE, PANEL, PURP, RED, W, WHITE, YEL, arrow, box, col,
                   dot, fit_font, font, mix, mono, pill, prog, wrap)

AREA_TOP, AREA_BOT = 470, 1250
FLOW_Y = 760


# ---------------------------------------------------------------- title
def draw_title(d, v: Visual, lt, dur, prev):
    k = prog(lt, 0.05, 0.45)
    lines = wrap(d, v.title or "", font("Black", 96), 900)
    y = 820 - (len(lines) - 1) * 55
    for i, ln in enumerate(lines):
        f = fit_font(d, ln, "Black", 96, 940)
        d.text((W / 2, y + i * 110 + (1 - k) * 40), ln, font=f, fill=mix(BG, WHITE, k), anchor="mm")
    if v.subtitle:
        k2 = prog(lt, 0.4, 0.8)
        f = fit_font(d, v.subtitle, "Bold", 46, 900)
        d.text((W / 2, y + len(lines) * 110 + 30), v.subtitle, font=f, fill=mix(BG, col(v.color, "yellow"), k2),
               anchor="mm")


# ---------------------------------------------------------------- chat
def draw_chat(d, v: Visual, lt, dur, prev):
    k = prog(lt, 0.1, 0.6)
    fnt = font("SemiBold", 46)
    lines = wrap(d, v.message or "", fnt, 780)
    top = 560
    bot = top + 110 + 62 * len(lines)
    d.rounded_rectangle((110, top, 970, bot), 40, fill=mix(BG, (40, 48, 72), k))
    d.polygon([(170, bot - 2), (230, bot - 2), (160, bot + 50)], fill=mix(BG, (40, 48, 72), k))
    d.text((150, top + 40), v.speaker or "Interviewer", font=font("Bold", 34), fill=mix(BG, PURP, k))
    for i, ln in enumerate(lines):
        d.text((150, top + 92 + i * 62), ln, font=fnt, fill=mix(BG, WHITE, k))
    if v.spinner:
        k2 = prog(lt, 0.8, 1.3)
        cx, cy = W / 2, max(1000, bot + 220)
        for i in range(12):
            a = i / 12 * 2 * math.pi + lt * 4
            c = mix(BG, WHITE, k2 * (i / 12))
            x, y = cx + 70 * math.cos(a), cy + 70 * math.sin(a)
            d.ellipse((x - 11, y - 11, x + 11, y + 11), fill=c)
        d.text((W / 2, cy + 140), "Loading...", font=font("Bold", 40), fill=mix(BG, GREY, k2), anchor="mm")
    elif v.value:
        _stat_footer(d, v, lt, y=1130)


# ---------------------------------------------------------------- flow
def _layout(v: Visual):
    nodes = v.nodes or []
    n = len(nodes)
    custom = any(nd.x is not None or nd.y is not None for nd in nodes)
    pos, bw = [], 200
    if custom:
        bw = 190 if n <= 5 else 165
        for i, nd in enumerate(nodes):
            x = nd.x if nd.x is not None else (i + 0.5) / n
            y = nd.y if nd.y is not None else 0.5
            pos.append((150 + x * 780, 540 + y * 440))
    else:
        if n == 1:
            pos = [(W / 2, FLOW_Y)]
        else:
            span = 780
            step = span / (n - 1)
            bw = int(min(210, step * 0.78))
            pos = [(150 + i * step, FLOW_Y) for i in range(n)]
    return pos, bw, 170 if bw >= 180 else 150


def _edges(v: Visual):
    if v.edges:
        return [(e.src, e.dst) for e in v.edges if 0 <= e.src < len(v.nodes or []) and 0 <= e.dst < len(v.nodes or [])]
    n = len(v.nodes or [])
    return [(i, i + 1) for i in range(n - 1)]


def _clip(p1, p2, bw, bh, margin=8):
    """Endpoints of the segment p1->p2 trimmed to the box borders."""
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L = math.hypot(dx, dy) or 1
    ux, uy = dx / L, dy / L
    tx = (bw / 2 + margin) / abs(ux) if ux else 1e9
    ty = (bh / 2 + margin) / abs(uy) if uy else 1e9
    t = min(tx, ty)
    return (p1[0] + ux * t, p1[1] + uy * t), (p2[0] - ux * t, p2[1] - uy * t)


def _route(edges, n, cycle, down):
    """Round-robin path from the first root through the graph for this cycle."""
    outs = {i: [b for a, b in edges if a == i and b != down] for i in range(n)}
    has_in = {b for _, b in edges}
    roots = [i for i in range(n) if i not in has_in] or [0]
    path, node, seen = [], roots[0], set()
    while outs.get(node) and node not in seen:
        seen.add(node)
        nxt = outs[node][cycle % len(outs[node])]
        path.append((node, nxt))
        node = nxt
    return path


def draw_flow(d, v: Visual, lt, dur, prev):
    nodes = v.nodes or []
    if not nodes:
        return
    pos, bw, bh = _layout(v)
    edges = _edges(v)
    prev_labels = {nd.label for nd in (prev.nodes or [])} if prev is not None and prev.type == "flow" else set()
    prev_edges = set()
    if prev_labels:
        pl = [nd.label for nd in prev.nodes]
        prev_edges = {(pl[a], pl[b]) for a, b in _edges(prev)}

    over = v.overload
    ko = prog(lt, 0.2, 1.0) if over is not None else 0
    shake = math.sin(lt * 50) * 8 * ko

    # edges
    new_i = 0
    for a, b in edges:
        p1, p2 = _clip(pos[a], pos[b], bw, bh)
        if (nodes[a].label, nodes[b].label) in prev_edges:
            ke = 1.0
        else:
            ke = prog(lt, 0.4 + new_i * 0.15, 0.8 + new_i * 0.15)
            new_i += 1
        c = mix(GREY, (60, 66, 84), 1.0 if v.down in (a, b) else 0.0)
        arrow(d, p1, p2, c, ke)

    # traffic
    if over is not None:
        for a, b in edges:
            if b != over:
                continue
            p1, p2 = _clip(pos[a], pos[b], bw, bh)
            for j in range(7):
                ph = (lt * 1.6 + j / 7) % 1
                off = (j % 3 - 1) * 22
                dot(d, (p1[0], p1[1] + off), (p2[0], p2[1] + off), ph, mix(YEL, RED, ko), r=13)
    elif v.packets:
        depth = len(_route(edges, len(nodes), 0, v.down)) or 1
        hop, back = 0.45, 0.35 if v.reply else 0
        period = depth * hop + depth * back + 0.35
        tt = lt - 0.9
        if tt > 0:
            cyc, ph = int(tt // period), tt % period
            path = _route(edges, len(nodes), cyc, v.down)
            for i, (a, b) in enumerate(path):
                p1, p2 = _clip(pos[a], pos[b], bw, bh)
                dot(d, p1, p2, (ph - i * hop) / hop, YEL)
            if v.reply:
                base = len(path) * hop
                for i, (a, b) in enumerate(reversed(path)):
                    p1, p2 = _clip(pos[a], pos[b], bw, bh)
                    nx, ny = _normal(p1, p2, 34)
                    dot(d, (p2[0] + nx, p2[1] + ny), (p1[0] + nx, p1[1] + ny), (ph - base - i * back) / back, GRN)

    # nodes
    new_i = 0
    for i, nd in enumerate(nodes):
        c = col(nd.color, NODE_CYCLE[i % len(NODE_CYCLE)])
        x, y = pos[i]
        if nd.label in prev_labels:
            k = 1.0
        else:
            k = prog(lt, 0.05 + new_i * 0.18, 0.45 + new_i * 0.18)
            if prev_labels:  # a node joining an existing diagram drops in from above
                y -= 260 * (1 - k)
            new_i += 1
        glow = 0.0
        if i == v.highlight:
            glow = 0.6 + 0.4 * math.sin(lt * 5)
        if i == over:
            c, glow, x = mix(c, RED, ko), ko, x + shake
        dim = 1.0 if i == v.down else 0.0
        box(d, x, y, nd.label, nd.sub, c, k, w=bw, h=bh, glow=glow, dim=dim)
        if i == v.down:
            kx = prog(lt, 0.3, 0.6)
            r = 55 * kx
            d.line((x - r, y - r, x + r, y + r), fill=RED, width=14)
            d.line((x - r, y + r, x + r, y - r), fill=RED, width=14)

    for bd in v.badges or []:
        if 0 <= bd.node < len(nodes):
            kb = prog(lt, 0.6, 0.9)
            x, y = pos[bd.node]
            d.text((x, y - bh / 2 - 48 + (1 - kb) * 20), bd.text, font=font("Black", 46),
                   fill=mix(BG, col(bd.color, "yellow"), kb), anchor="mm")

    if v.value:
        _stat_footer(d, v, lt, y=max(1130, max(p[1] for p in pos) + bh / 2 + 150))


def _normal(p1, p2, s):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L = math.hypot(dx, dy) or 1
    return -dy / L * s, dx / L * s


# ---------------------------------------------------------------- stat
_NUM = re.compile(r"^([^\d]*)([\d,]+(?:\.\d+)?)(.*)$")


def _count_up(value: str, k: float) -> str:
    m = _NUM.match(value.strip())
    if not m:
        return value
    pre, num, post = m.groups()
    raw = float(num.replace(",", ""))
    decimals = len(num.split(".")[1]) if "." in num else 0
    cur = raw * k
    s = f"{cur:,.{decimals}f}" if "," in num else f"{cur:.{decimals}f}"
    return f"{pre}{s}{post}"


def _stat_footer(d, v: Visual, lt, y):
    k = prog(lt, 0.3, 1.3)
    c = col(v.color, "yellow")
    d.text((W / 2, y), _count_up(v.value, k), font=fit_font(d, v.value, "Black", 120, 940), fill=mix(BG, c, min(1, k * 3)),
           anchor="mm")
    if v.label:
        d.text((W / 2, y + 85), v.label, font=fit_font(d, v.label, "SemiBold", 34, 900), fill=GREY, anchor="mm")


def draw_stat(d, v: Visual, lt, dur, prev):
    k = prog(lt, 0.05, 1.2)
    c = col(v.color, "yellow")
    s = 190 + int(25 * math.sin(min(1, max(0, lt - 1.1) * 3) * math.pi))
    f = fit_font(d, v.value or "", "Black", s, 960)
    d.text((W / 2, 800), _count_up(v.value or "", k), font=f, fill=mix(BG, c, min(1, k * 3)), anchor="mm")
    if v.label:
        kl = prog(lt, 0.3, 0.7)
        for i, ln in enumerate(wrap(d, v.label, font("Bold", 50), 900)):
            d.text((W / 2, 960 + i * 64), ln, font=font("Bold", 50), fill=mix(BG, WHITE, kl), anchor="mm")
    if v.heading:
        d.text((W / 2, 620), v.heading, font=fit_font(d, v.heading, "Bold", 44, 900), fill=mix(BG, GREY, k),
               anchor="mm")


# ---------------------------------------------------------------- list
def _icon(d, cx, cy, style, i, k, c):
    r = 30
    if style == "number":
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=mix(BG, YEL, k))
        d.text((cx, cy), str(i + 1), font=font("Black", 34), fill=mix(BG, DARK, k), anchor="mm")
    elif style == "cross":
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=mix(BG, RED, k))
        d.line((cx - 12, cy - 12, cx + 12, cy + 12), fill=mix(BG, WHITE, k), width=7)
        d.line((cx - 12, cy + 12, cx + 12, cy - 12), fill=mix(BG, WHITE, k), width=7)
    else:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=mix(BG, c, k))
        d.line((cx - 14, cy + 1, cx - 4, cy + 12, cx + 15, cy - 11), fill=mix(BG, DARK, k), width=7, joint="curve")


def draw_list(d, v: Visual, lt, dur, prev):
    items = (v.items or [])[:6]
    k0 = prog(lt, 0.05, 0.4)
    top = 560
    if v.heading:
        d.text((W / 2, top), v.heading, font=fit_font(d, v.heading, "ExtraBold", 56, 940), fill=mix(BG, WHITE, k0),
               anchor="mm")
        top += 90
    fnt = font("Bold", 46)
    span = max(0.6, dur * 0.65)
    y = top
    c = col(v.color, "green")
    for i, it in enumerate(items):
        a = 0.3 + span * i / max(1, len(items))
        k = prog(lt, a, a + 0.35)
        lines = wrap(d, it, fnt, 740)
        hgt = 40 + 58 * len(lines)
        x0 = 110 + (1 - k) * 60
        d.rounded_rectangle((x0, y, x0 + 860, y + hgt), 26, fill=mix(BG, PANEL, k))
        _icon(d, x0 + 60, y + hgt / 2, v.style or "check", i, k, c)
        for j, ln in enumerate(lines):
            d.text((x0 + 120, y + 20 + j * 58), ln, font=fnt, fill=mix(BG, WHITE, k))
        y += hgt + 22


# ---------------------------------------------------------------- versus
def draw_versus(d, v: Visual, lt, dur, prev):
    k0 = prog(lt, 0.05, 0.45)
    cols = [(v.left_title or "A", v.left_items or [], BLUE, 290), (v.right_title or "B", v.right_items or [], PURP, 790)]
    rows = max(len(cols[0][1]), len(cols[1][1]))
    top, rh = 560, 110
    for title, items, c, cx in cols:
        d.rounded_rectangle((cx - 215, top - 50, cx + 215, top + 50), 30, fill=mix(BG, c, k0))
        d.text((cx, top), title, font=fit_font(d, title, "Black", 50, 400), fill=mix(BG, WHITE, k0), anchor="mm")
    d.text((W / 2, top), "vs", font=font("Black", 44), fill=mix(BG, YEL, k0), anchor="mm")
    span = max(0.6, dur * 0.6)
    for r in range(rows):
        a = 0.4 + span * r / max(1, rows)
        k = prog(lt, a, a + 0.35)
        y = top + 110 + r * (rh + 16)
        for title, items, c, cx in cols:
            if r < len(items):
                d.rounded_rectangle((cx - 215, y, cx + 215, y + rh), 24, fill=mix(BG, PANEL, k),
                                    outline=mix(BG, c, k * 0.6), width=3)
                f = fit_font(d, items[r], "Bold", 40, 400)
                d.text((cx, y + rh / 2), items[r], font=f, fill=mix(BG, WHITE, k), anchor="mm")


# ---------------------------------------------------------------- code
def draw_code(d, v: Visual, lt, dur, prev):
    lines = (v.code or "").splitlines()[:12]
    k0 = prog(lt, 0.05, 0.4)
    top = 520
    if v.heading:
        d.text((W / 2, top), v.heading, font=fit_font(d, v.heading, "ExtraBold", 50, 940), fill=mix(BG, WHITE, k0),
               anchor="mm")
        top += 70
    size = 40
    while size > 24 and max((d.textlength(l, font=mono(size)) for l in lines), default=0) > 820:
        size -= 2
    lh = int(size * 1.45)
    bot = top + 90 + lh * len(lines)
    d.rounded_rectangle((90, top, 990, bot), 28, fill=mix(BG, (8, 10, 18), k0), outline=mix(BG, PANEL, k0), width=4)
    for i, c in enumerate((RED, YEL, GRN)):
        d.ellipse((130 + i * 40, top + 26, 152 + i * 40, top + 48), fill=mix(BG, c, k0))
    total = sum(len(l) for l in lines) or 1
    shown = int(total * prog(lt, 0.3, max(0.8, dur * 0.7)))
    for i, ln in enumerate(lines):
        part = ln[:max(0, shown)]
        shown -= len(ln)
        color = GREY if ln.strip().startswith(("#", "//", "--")) else WHITE
        d.text((130, top + 72 + i * lh), part, font=mono(size), fill=mix(BG, color, k0))


# ---------------------------------------------------------------- kids
def draw_kids(d, v: Visual, lt, dur, prev):
    k = prog(lt, 0.05, 0.55)
    pulse = 0.5 + 0.5 * math.sin(lt * 5)
    action = v.character_action or "wave"
    is_girl = v.character == "girl"

    heading = v.heading or v.title or "Let's learn together!"
    d.text((W / 2, 540), heading, font=fit_font(d, heading, "ExtraBold", 54, 920),
           fill=mix(BG, WHITE, k), anchor="mm")

    cx, ground = W / 2, 1530
    jump = 55 * max(0, math.sin(lt * 4)) if action == "jump" else 0
    dance = 35 * math.sin(lt * 5) if action == "dance" else 0
    cx += dance
    cy = ground - 260 - jump

    skin = (255, 194, 143)
    skin_light = (255, 226, 190)
    skin_shadow = (214, 131, 96)
    hair = (75, 43, 38)
    hair_highlight = (128, 79, 58)
    shirt = col(v.prop_color, "yellow")
    shirt_light = tuple(min(255, c + 35) for c in shirt)
    shirt_shadow = tuple(max(0, c - 42) for c in shirt)
    pants = (72, 142, 205)

    d.ellipse((cx - 170, 360, cx + 170, 1560), fill=(18, 18, 28))
    d.ellipse((cx - 205, 1450, cx + 205, 1585), fill=(34, 40, 55))
    d.ellipse((cx - 150, cy - 130 - 180, cx + 150, cy - 130 + 160), fill=mix(BG, skin, k))
    d.ellipse((cx - 125, cy - 130 - 150, cx - 25, cy - 130 + 35), fill=mix(BG, skin_light, k * 0.45))
    d.ellipse((cx - 150, cy - 310, cx + 150, cy - 270), fill=mix(BG, hair, k))
    d.ellipse((cx - 95, cy - 300, cx - 20, cy - 278), fill=mix(BG, hair_highlight, k))
    if is_girl:
        d.ellipse((cx - 170, cy - 270, cx - 90, cy - 170), fill=mix(BG, hair, k))
        d.ellipse((cx + 90, cy - 270, cx + 170, cy - 170), fill=mix(BG, hair, k))

    d.ellipse((cx - 70, cy - 150, cx - 15, cy - 95), fill=mix(BG, WHITE, k))
    d.ellipse((cx + 15, cy - 150, cx + 70, cy - 95), fill=mix(BG, WHITE, k))
    d.ellipse((cx - 48, cy - 132, cx - 28, cy - 112), fill=mix(BG, DARK, k))
    d.ellipse((cx + 28, cy - 132, cx + 48, cy - 112), fill=mix(BG, DARK, k))
    smile = prog(lt, 0.25, 0.7)
    d.arc((cx - 55, cy - 95, cx + 55, cy - 20), 15, 165, fill=mix(BG, DARK, smile), width=8)

    d.ellipse((cx - 170, cy - 45, cx + 170, cy + 75), fill=mix(BG, shirt_shadow, k))
    d.rounded_rectangle((cx - 145, cy - 40, cx + 145, cy + 330), 55,
                        fill=mix(BG, shirt, k), outline=mix(BG, shirt_light, k), width=7)
    d.rounded_rectangle((cx - 105, cy - 20, cx + 105, cy + 80), 38,
                        fill=mix(BG, shirt_light, k * 0.55))

    shoulder_y = cy + 40
    left_hand = (cx - 230, shoulder_y + 145)
    right_hand = (cx + 230, shoulder_y + 145)
    if action == "wave":
        right_hand = (cx + 260, cy - 180 - 35 * pulse)
    elif action == "clap":
        left_hand = (cx - 105, cy + 20)
        right_hand = (cx + 105, cy + 20)
    elif action == "point":
        right_hand = (cx + 290, cy - 20)

    d.line((cx - 125, shoulder_y, left_hand[0], left_hand[1]), fill=mix(BG, skin, k), width=38)
    d.line((cx + 125, shoulder_y, right_hand[0], right_hand[1]), fill=mix(BG, skin, k), width=38)
    d.ellipse((left_hand[0] - 38, left_hand[1] - 38, left_hand[0] + 38, left_hand[1] + 38), fill=mix(BG, skin, k))
    d.ellipse((left_hand[0] - 20, left_hand[1] - 30, left_hand[0] + 4, left_hand[1] - 6), fill=mix(BG, skin_light, k * 0.5))
    d.ellipse((right_hand[0] - 38, right_hand[1] - 38, right_hand[0] + 38, right_hand[1] + 38), fill=mix(BG, skin, k))
    d.ellipse((right_hand[0] - 20, right_hand[1] - 30, right_hand[0] + 4, right_hand[1] - 6), fill=mix(BG, skin_light, k * 0.5))

    leg_top = min(cy + 300, ground - 20)
    d.rounded_rectangle((cx - 125, leg_top, cx - 20, ground), 28, fill=mix(BG, pants, k))
    d.rounded_rectangle((cx + 20, leg_top, cx + 125, ground), 28, fill=mix(BG, pants, k))

    # Props are represented by the character's action and environment, not an intrusive text card.


# ---------------------------------------------------------------- animals3d
NUM_WORDS = ["", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN"]


def _heading_pill(d, text, lt, y=470):
    k = prog(lt, 0.05, 0.4)
    f = fit_font(d, text, "Black", 62, 900)
    pill(d, W / 2, y - (1 - k) * 20, text, f, (255, 255, 255), (30, 40, 70), h=104)


def draw_animals3d(d, v: Visual, lt, dur, prev):
    from .three_d import scene_image
    animal, count = v.animal or "elephant", v.count or 1
    scene, shown = scene_image(animal, count, lt, dur, v.tint, v.obj, v.scale or 1.0)
    d._image.paste(scene, (0, 0))          # the 3D world fills the whole 1080x1920 phone screen
    heading = v.heading or v.title
    if heading:
        _heading_pill(d, heading, lt)
    if shown and v.show_number:
        n = shown
        bounce = 1 + 0.12 * math.sin(min(1.0, (lt % 1.0)) * 6) * (1 if lt < dur else 0)
        r = int(88 * bounce)
        cx, cy = 150, 625
        d.ellipse((cx - r + 8, cy - r + 12, cx + r + 8, cy + r + 12), fill=(20, 60, 30))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=YEL, outline=(255, 255, 255), width=8)
        d.text((cx, cy - 6), str(n), font=font("Black", 150 if n < 10 else 110), fill=(60, 35, 10), anchor="mm")
        if NUM_WORDS[n]:
            pill(d, cx + 290, cy, NUM_WORDS[n], font("Black", 54), (255, 255, 255), (30, 40, 70), h=100)


def draw_compare3d(d, v: Visual, lt, dur, prev):
    from .three_d import compare_image
    sides = v.sides or []
    if not sides:
        return
    scene, xs, vs = compare_image(sides, lt, dur)
    d._image.paste(scene, (0, 0))
    heading = v.heading or v.title
    if heading:
        _heading_pill(d, heading, lt)
    palette = [(255, 255, 255), (255, 214, 64)]
    for i, sd in enumerate(sides):
        k = prog(lt, 0.7 + i * 0.9, 1.2 + i * 0.9)
        if k <= 0:
            continue
        f = fit_font(d, sd.label.upper(), "Black", 70, 440)
        pill(d, xs[i], 1318 - (1 - k) * 25, sd.label.upper(), f, palette[i % 2], (30, 40, 70), h=112)
    if len(sides) == 2:
        k = prog(lt, 1.6, 2.1)
        if k > 0:
            cx, cy = W / 2, vs[1] - 60
            d.ellipse((cx - 48, cy - 48, cx + 48, cy + 48), fill=(235, 70, 70), outline=(255, 255, 255), width=5)
            d.text((cx, cy), "VS", font=font("Black", 42), fill=(255, 255, 255), anchor="mm")


def _star(d, cx, cy, r, fill):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=fill)


def draw_cheer3d(d, v: Visual, lt, dur, prev):
    """Celebration end card: animals cheering, confetti, big title, call to action."""
    from .three_d import cheer_image
    d._image.paste(cheer_image(lt, dur), (0, 0))
    k = prog(lt, 0.1, 0.6)
    title = v.title or "Great Job!"
    f = fit_font(d, title, "Black", 140, 900)
    cy = 560 - (1 - k) * 60
    for dx, dy in [(-6, -6), (6, -6), (-6, 6), (6, 6), (0, 10)]:
        d.text((W / 2 + dx, cy + dy), title, font=f, fill=(150, 60, 10), anchor="mm")
    d.text((W / 2, cy), title, font=f, fill=(255, 214, 64), anchor="mm")
    tw = d.textlength(title, font=f)
    for sx, sy, r in [(-1, -0.15, 44), (1, -0.15, 44), (-1.12, 0.6, 28), (1.12, 0.6, 28)]:
        _star(d, W / 2 + sx * (tw / 2 + 56), cy + sy * 76 + 8 * math.sin(lt * 5 + sx), r, (255, 214, 64))
    if v.subtitle:
        k3 = prog(lt, 1.2, 1.7)
        if k3 > 0:
            fs = fit_font(d, "Follow " + v.subtitle, "Black", 48, 760)
            pill(d, W / 2, 700, "Follow " + v.subtitle, fs, YEL, (40, 30, 10), h=88)
    k2 = prog(lt, 0.7, 1.2)
    if v.cta and k2 > 0:
        fc = font("ExtraBold", 52)
        lines = wrap(d, v.cta, fc, 800)[:3]
        lh, h = 68, len(lines) * 68 + 60
        yb = 1300 + (1 - k2) * 40
        d.rounded_rectangle((W / 2 - 460, yb - h / 2, W / 2 + 460, yb + h / 2), 54, fill=(235, 60, 70), outline=(255, 255, 255), width=6)
        for i, ln in enumerate(lines):
            d.text((W / 2, yb - h / 2 + 30 + lh / 2 + i * lh), ln, font=fc, fill=(255, 255, 255), anchor="mm")


# ---------------------------------------------------------------- picture
def draw_picture(d, v: Visual, lt, dur, prev):
    """Big bouncing pictures (eye, rainbow, strawberry...) on the jungle backdrop: shows exactly what the narration names."""
    from ..icons import load_icon, valid
    from .three_d import backdrop_image
    d._image.paste(backdrop_image(lt), (0, 0))
    names = [n for n in (v.icons or []) if valid(n)][:2] or ["sparkles"]
    heading = v.heading or v.title
    if heading:
        _heading_pill(d, heading, lt)
    size = 640 if len(names) == 1 else 400
    cy = 960
    xs = [W / 2] if len(names) == 1 else [W / 2 - 250, W / 2 + 250]
    for i, (name, cx) in enumerate(zip(names, xs)):
        k = prog(lt, 0.15 + i * 0.5, 0.65 + i * 0.5)
        if k <= 0:
            continue
        pop = 1 - (1 - k) ** 3
        pop *= 1 + 0.12 * math.sin(k * math.pi) * (1 - k) * 3 if k < 1 else 1
        bob = math.sin(lt * 3.2 + i) * 22 * min(1.0, k)
        px = max(40, int(size * pop))
        ccx, ccy = cx, cy + bob
        r = px * 0.56
        d.ellipse((ccx - r + 8, ccy - r + 16, ccx + r + 8, ccy + r + 16), fill=(20, 70, 40))     # shadow
        d.ellipse((ccx - r, ccy - r, ccx + r, ccy + r), fill=(255, 255, 255), outline=(255, 214, 64), width=10)
        icon = load_icon(name, px)
        d._image.paste(icon, (int(ccx - px / 2), int(ccy - px / 2)), icon)
    if len(names) == 2:
        k = prog(lt, 0.7, 1.1)
        if k > 0:
            d.text((W / 2, cy + math.sin(lt * 3.2) * 10), "+", font=font("Black", 120), fill=(255, 255, 255), anchor="mm",
                   stroke_width=8, stroke_fill=(30, 40, 70))
    for i in range(6):                                                                         # sparkles
        a = lt * 1.3 + i * 1.05
        sx = W / 2 + math.cos(a) * (430 + 40 * math.sin(a * 2.1))
        sy = cy + math.sin(a) * 430
        _star(d, sx, sy, 20 + 8 * math.sin(lt * 6 + i), (255, 235, 130))


# ---------------------------------------------------------------- outro
def draw_outro(d, v: Visual, lt, dur, prev):
    if v.title or v.items:
        k = prog(lt, 0.05, 0.45)
        if v.items:
            draw_list(d, v.model_copy(update={"heading": v.title}), lt, dur, prev)
        else:
            lines = wrap(d, v.title, font("Black", 80), 900)
            for i, ln in enumerate(lines):
                d.text((W / 2, 760 + i * 96), ln, font=font("Black", 80), fill=mix(BG, WHITE, k), anchor="mm")
    k2 = prog(lt, 0.5, 0.9)
    if v.cta and k2 > 0:
        f = font("ExtraBold", 54)
        lines = wrap(d, v.cta, f, 820)[:3]
        lh = 70
        h = lines.__len__() * lh + 70
        cy = 1000 - (1 - k2) * 30
        d.rounded_rectangle((W / 2 - 450, cy - h / 2, W / 2 + 450, cy + h / 2), 60, fill=mix(BG, RED, k2))
        for i, ln in enumerate(lines):
            d.text((W / 2, cy - h / 2 + 35 + lh / 2 + i * lh), ln, font=f, fill=mix(BG, WHITE, k2), anchor="mm")


TEMPLATES = {
    "title": draw_title, "chat": draw_chat, "flow": draw_flow, "stat": draw_stat,
    "list": draw_list, "versus": draw_versus, "code": draw_code, "kids": draw_kids, "animals3d": draw_animals3d, "compare3d": draw_compare3d, "cheer3d": draw_cheer3d, "picture": draw_picture, "outro": draw_outro,
}
