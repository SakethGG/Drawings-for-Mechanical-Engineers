"""Backend-neutral drawing primitives in sheet millimetres (origin bottom-left, y up)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont

FONT_PATH = Path(__file__).parent / "fonts" / "ShareTech-Regular.ttf"
FONT = "ShareTech"
SYMBOLS = "⌴⌵↧□"             # counterbore, countersink, depth, square: drawn as vectors


@lru_cache(1)
def _metrics():
    f = TTFont(FONT_PATH)
    cmap, hmtx, upm = f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm
    cap = getattr(f["OS/2"], "sCapHeight", 0) or 0.7 * upm
    return {c: hmtx[g][0] / cap for c, g in cmap.items()}, cap / upm


def cap_ratio():
    """Cap height / em. Text heights here are cap heights, as in ISO 3098."""
    return _metrics()[1]


def text_width(s, h):
    w = _metrics()[0]
    return sum(1.25 if ch in SYMBOLS else w.get(ord(ch), 0.75) for ch in s) * h


def supported(ch):
    return ch in SYMBOLS or ord(ch) in _metrics()[0]


@dataclass
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    layer: str = "VISIBLE"
    dash: tuple = None        # its own dash pattern, in mm, instead of the one of the layer


def chain(L):
    """Dash pattern of a chain line of this length: it starts and ends with a long dash, and has one in the middle, so that
    two axes cross on dashes and not in a gap (ISO 128-2)."""
    gap, dot = (1.2, 1.2) if L > 30 else (0.8, 0.6)
    n = 2 * max(1, round((L - 7) / (7 + 2 * gap + dot) / 2))
    long = (L - n * (2 * gap + dot)) / (n + 1)
    return (round(long, 3), gap, dot, gap) if long > 1.2 * dot else None


@dataclass
class Poly:
    pts: list
    layer: str = "VISIBLE"
    closed: bool = False
    fill: str = None


@dataclass
class Arc:
    cx: float
    cy: float
    r: float
    a0: float = 0
    a1: float = 360
    layer: str = "VISIBLE"
    fill: str = None


@dataclass
class Text:
    x: float
    y: float                  # baseline
    s: str
    h: float = 3.5
    anchor: str = "start"     # start | middle | end
    rot: float = 0
    role: str = "text"

    def corners(self):
        w = text_width(self.s, self.h)
        x0 = {"start": 0, "middle": -w / 2, "end": -w}[self.anchor]
        c, s = math.cos(math.radians(self.rot)), math.sin(math.radians(self.rot))
        return [(self.x + a * c - b * s, self.y + a * s + b * c)
                for a, b in ((x0, -0.1 * self.h), (x0 + w, -0.1 * self.h), (x0 + w, self.h), (x0, self.h))]


@dataclass
class Image:
    x: float
    y: float
    w: float
    h: float
    png: bytes


def shift(p, dx, dy):
    if isinstance(p, Line):
        return replace(p, x1=p.x1 + dx, y1=p.y1 + dy, x2=p.x2 + dx, y2=p.y2 + dy)
    if isinstance(p, Poly):
        return replace(p, pts=[(x + dx, y + dy) for x, y in p.pts])
    if isinstance(p, Arc):
        return replace(p, cx=p.cx + dx, cy=p.cy + dy)
    return replace(p, x=p.x + dx, y=p.y + dy)


def specks(prims, limit, layer="VISIBLE"):
    """Stubs shorter than `limit` that end in the open. A short edge between two others is part of an outline and is not one."""
    ends = lambda p: ((p.x1, p.y1), (p.x2, p.y2)) if isinstance(p, Line) else tuple(
        (p.cx + p.r * math.cos(math.radians(a)), p.cy + p.r * math.sin(math.radians(a))) for a in (p.a0, p.a1)) if isinstance(p, Arc) else (p.pts[0], p.pts[-1])
    own = [p for p in prims if getattr(p, "layer", None) == layer and isinstance(p, (Line, Arc, Poly)) and not getattr(p, "fill", None)]
    short = [p for p in own if isinstance(p, Line) and math.dist(*ends(p)) < limit]
    if not short:
        return []
    every = np.array([e for p in own for e in ends(p)])
    lone = lambda e: (np.abs(every - e).max(1) < 0.02).sum() < 2                     # nothing there but its own end
    return [p for p in short if any(map(lone, ends(p)))]


def bounds(prims):
    xs, ys = [], []
    for p in prims:
        if isinstance(p, Line):
            xs += [p.x1, p.x2]
            ys += [p.y1, p.y2]
        elif isinstance(p, Poly):
            xs += [q[0] for q in p.pts]
            ys += [q[1] for q in p.pts]
        elif isinstance(p, Arc):
            for t in {p.a0, p.a1} | {q for q in range(-360, 1081, 90) if p.a0 < q < p.a1}:
                xs.append(p.cx + p.r * math.cos(math.radians(t)))
                ys.append(p.cy + p.r * math.sin(math.radians(t)))
        elif isinstance(p, Text):
            for x, y in p.corners():
                xs.append(x), ys.append(y)
        elif isinstance(p, Image):
            xs += [p.x, p.x + p.w]
            ys += [p.y, p.y + p.h]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)


def split_symbols(t: Text):
    """Break a Text into plain runs and vector symbols, already positioned and rotated."""
    if not any(c in SYMBOLS for c in t.s):
        return [t]
    w = text_width(t.s, t.h)
    x = {"start": 0, "middle": -w / 2, "end": -w}[t.anchor]
    c, s = math.cos(math.radians(t.rot)), math.sin(math.radians(t.rot))
    put = lambda a, b: (t.x + a * c - b * s, t.y + a * s + b * c)
    out, run, rx = [], "", x
    for ch in t.s + "\0":
        if ch in SYMBOLS or ch == "\0":
            if run:
                px, py = put(rx, 0)
                out.append(Text(px, py, run, t.h, "start", t.rot, t.role))
                x = rx + text_width(run, t.h)
                run = ""
            if ch == "\0":
                break
            h, m = t.h, 0.12 * t.h
            a, b = x + m, x + 1.25 * h - m
            mid = (a + b) / 2
            strokes = {"⌴": [[(a, .8 * h), (a, .15 * h), (b, .15 * h), (b, .8 * h)]],
                       "⌵": [[(a, .85 * h), (mid, .1 * h), (b, .85 * h)]],
                       "□": [[(a, .1 * h), (b, .1 * h), (b, .9 * h), (a, .9 * h), (a, .1 * h)]],
                       "↧": [[(a, .95 * h), (b, .95 * h)], [(mid, .95 * h), (mid, .05 * h)],
                             [(mid - .25 * h, .4 * h), (mid, .05 * h), (mid + .25 * h, .4 * h)]]}[ch]
            out += [Poly([put(*q) for q in st], "TEXT") for st in strokes]
            x += 1.25 * h
            rx = x
        else:
            if not run:
                rx = x
            run += ch
    return out


@dataclass
class Sheet:
    """One finished page plus the facts the checker needs."""
    number: str
    title: str
    size: tuple
    prims: list = field(default_factory=list)
    views: list = field(default_factory=list)        # dicts: name, bbox, scale
    dims: list = field(default_factory=list)         # dicts: axis, value, text, view
    leaders: list = field(default_factory=list)      # ((x1,y1),(x2,y2), kind)
    dimlines: list = field(default_factory=list)     # ((x1,y1),(x2,y2)) of every linear dimension line
    balloons: list = field(default_factory=list)     # item numbers
    bom: list = field(default_factory=list)
    blocks: list = field(default_factory=list)       # (name, bbox): title block, BOM, notes, tables
    datums: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    frame: tuple = (0, 0, 0, 0)
    wide: float = 0.5
    scale: float = 1
    size_name: str = ""

    def add(self, *prims):
        self.prims.extend(prims)
