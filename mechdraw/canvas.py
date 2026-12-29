"""Backend-neutral drawing primitives in sheet millimetres (origin bottom-left, y up)."""
from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont

FONT_PATH = Path(__file__).parent / "fonts" / "ShareTech-Regular.ttf"
FONT = "ShareTech"
# Drawn as vectors, with their width in text heights: counterbore, countersink, depth, square; the signs of geometric tolerances
# (ISO 1101); a surface that has to be machined (ISO 21920); the upright line of a tolerance frame.
SYMBOLS = {**dict.fromkeys("⌴⌵↧□⌖◎⟂∥⏥⌭○↗√", 1.25), "⌰": 1.7, "│": 0.7}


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
    return sum(SYMBOLS.get(ch) or w.get(ord(ch), 0.75) for ch in s) * h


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
    of: str = ""              # id of the view, or of the thing in Sheet.items, that it belongs to. All primitives have this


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
    of: str = ""


@dataclass
class Arc:
    cx: float
    cy: float
    r: float
    a0: float = 0
    a1: float = 360
    layer: str = "VISIBLE"
    fill: str = None
    of: str = ""


@dataclass
class Text:
    x: float
    y: float                  # baseline
    s: str
    h: float = 3.5
    anchor: str = "start"     # start | middle | end
    rot: float = 0
    role: str = "text"
    of: str = ""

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
    of: str = ""


def shift(p, dx, dy):
    if isinstance(p, Line):
        return replace(p, x1=p.x1 + dx, y1=p.y1 + dy, x2=p.x2 + dx, y2=p.y2 + dy)
    if isinstance(p, Poly):
        return replace(p, pts=[(x + dx, y + dy) for x, y in p.pts])
    if isinstance(p, Arc):
        return replace(p, cx=p.cx + dx, cy=p.cy + dy)
    return replace(p, x=p.x + dx, y=p.y + dy)


def within(p, x, y, r, least=1.0):
    """The pieces of a line or an arc that lie inside a circle. Pieces shorter than `least` are left out."""
    if isinstance(p, Line):
        dx, dy, fx, fy = p.x2 - p.x1, p.y2 - p.y1, p.x1 - x, p.y1 - y
        a, b = dx * dx + dy * dy, dx * fx + dy * fy
        q = math.sqrt(max(b * b - a * (fx * fx + fy * fy - r * r), 0))
        t0, t1 = (max((-b - q) / a, 0), min((-b + q) / a, 1)) if a else (0, 0)
        return [replace(p, x1=p.x1 + t0 * dx, y1=p.y1 + t0 * dy, x2=p.x1 + t1 * dx, y2=p.y1 + t1 * dy)] if (t1 - t0) * math.sqrt(a) >= least else []
    d = math.hypot(x - p.cx, y - p.cy)
    if d + p.r <= r:
        return [p]
    if abs(p.r - r) >= d or d >= p.r + r:
        return []
    to, half = math.degrees(math.atan2(y - p.cy, x - p.cx)), math.degrees(math.acos((d * d + p.r * p.r - r * r) / (2 * d * p.r)))
    runs = [(max(p.a0, to - half + k), min(p.a1, to + half + k)) for k in (-360, 0, 360)]
    return [replace(p, a0=lo, a1=hi) for lo, hi in runs if math.radians(hi - lo) * p.r >= least]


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


def _strokes(ch, x, h):
    """Lines of one symbol that starts at x, for text of height h."""
    m, w = 0.12 * h, SYMBOLS[ch] * h
    a, b = x + m, x + w - m
    mid, cy = (a + b) / 2, .5 * h
    ring = lambda r, cx=mid: [(cx + r * h * math.cos(math.radians(t)), cy + r * h * math.sin(math.radians(t))) for t in range(0, 361, 20)]

    def pointer(p, q):                                   # a line with an open arrowhead at q
        t = math.atan2(q[1] - p[1], q[0] - p[0])
        left, right = ((q[0] - .32 * h * math.cos(t + k), q[1] - .32 * h * math.sin(t + k)) for k in (.45, -.45))
        return [[p, q], [left, q, right]]
    if ch == "⌴":
        return [[(a, .8 * h), (a, .15 * h), (b, .15 * h), (b, .8 * h)]]
    if ch == "⌵":
        return [[(a, .85 * h), (mid, .1 * h), (b, .85 * h)]]
    if ch == "□":
        return [[(a, .1 * h), (b, .1 * h), (b, .9 * h), (a, .9 * h), (a, .1 * h)]]
    if ch == "↧":
        return [[(a, .95 * h), (b, .95 * h)], [(mid, .95 * h), (mid, .05 * h)], [(mid - .25 * h, .4 * h), (mid, .05 * h), (mid + .25 * h, .4 * h)]]
    if ch == "⌖":
        return [ring(.27), [(mid - .48 * h, cy), (mid + .48 * h, cy)], [(mid, cy - .48 * h), (mid, cy + .48 * h)]]
    if ch == "◎":
        return [ring(.44), ring(.22)]
    if ch == "○":
        return [ring(.42)]
    if ch == "⟂":
        return [[(a, .08 * h), (b, .08 * h)], [(mid, .08 * h), (mid, .95 * h)]]
    if ch == "∥":
        return [[(mid - .38 * h, .05 * h), (mid - .02 * h, .95 * h)], [(mid + .02 * h, .05 * h), (mid + .38 * h, .95 * h)]]
    if ch == "⏥":
        return [[(a, .2 * h), (b - .3 * h, .2 * h), (b, .8 * h), (a + .3 * h, .8 * h), (a, .2 * h)]]
    if ch == "⌭":
        return [ring(.24), [(mid - .46 * h, .08 * h), (mid - .1 * h, .95 * h)], [(mid + .1 * h, .05 * h), (mid + .46 * h, .92 * h)]]
    if ch == "↗":
        return pointer((a + .1 * h, .05 * h), (b - .1 * h, .95 * h))
    if ch == "⌰":
        p, q = (a, .08 * h), (a + .75 * h, .08 * h)
        return [[p, q]] + pointer(p, (p[0] + .6 * h, .95 * h)) + pointer(q, (q[0] + .6 * h, .95 * h))
    if ch == "√":                                        # the long leg reaches above the text that follows
        k = lambda y: x + (.46 + .62 * y / 1.2) * h
        return [[(x + .14 * h, .55 * h), (x + .46 * h, 0), (k(1.2), 1.2 * h)], [(x + .14 * h, .55 * h), (k(.55), .55 * h)]]
    raise ValueError(ch)


def split_symbols(t: Text):
    """Break a Text into plain runs and vector symbols, already positioned and rotated. Upright lines get their frame."""
    if not any(c in SYMBOLS for c in t.s):
        return [t]
    w = text_width(t.s, t.h)
    x = {"start": 0, "middle": -w / 2, "end": -w}[t.anchor]
    c, s = math.cos(math.radians(t.rot)), math.sin(math.radians(t.rot))
    put = lambda a, b: (t.x + a * c - b * s, t.y + a * s + b * c)
    out, run, rx, bars = [], "", x, []
    for i, ch in enumerate(t.s + "\0"):
        if ch in SYMBOLS or ch == "\0":
            if run:
                px, py = put(rx, 0)
                out.append(Text(px, py, run, t.h, "start", t.rot, t.role))
                x = rx + text_width(run, t.h)
                run = ""
            if ch == "\0":
                break
            if ch == "│":                                # the outer ones stand flush with the text above and below
                bars.append(x + (.05 if i == 0 else .65 if i == len(t.s) - 1 else .35) * t.h)
            else:
                out += [Poly([put(*q) for q in st], "TEXT") for st in _strokes(ch, x, t.h)]
            x += SYMBOLS[ch] * t.h
            rx = x
        else:
            if not run:
                rx = x
            run += ch
    if len(bars) > 1:                                    # a box around a number is lower than a tolerance frame, so that the two never touch
        lo, hi = ((-.25, 1.25) if t.s[1:2] in SYMBOLS else (-.12, 1.12))
        out += [Poly([put(bars[0], y * t.h), put(bars[-1], y * t.h)], "TEXT") for y in (lo, hi)]
        out += [Poly([put(b, lo * t.h), put(b, hi * t.h)], "TEXT") for b in bars]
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
    items: list = field(default_factory=list)        # dicts: id, kind, view, q. What can be moved or changed by hand (edit.py)

    def add(self, *prims):
        self.prims.extend(prims)

    @contextmanager
    def item(self, name, kind, **q):
        """What is added inside of this block is one thing that can be moved by hand. q: what it is made from, if it can be made again."""
        n, m = len(self.prims), len(self.blocks)
        yield
        have = {i["id"] for i in self.items}
        i = next(i for i in (name, *(f"{name}~{k}" for k in range(2, 99))) if i not in have)
        for p in self.prims[n:]:
            p.of = i
        self.items.append(dict(id=i, kind=kind, view="", q=q | dict(blocks=self.blocks[m:])))
