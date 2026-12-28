"""What is written on a view: dimensions, notes with a leader, datum symbols, balloons. Each one is drawn from a few numbers.

view.py looks for a good place and has the mark drawn here. edit.py does the same with the place that a person has chosen. So a
dimension that was moved by hand gets its extension lines, arrows and number by the same rules as every other one.

Coordinates are millimetres on paper, measured from the origin of the view. The numbers that a mark is made from (`q`) are plain
JSON, so that they can be stored next to the drawings. `DRAW[kind](q)` draws a mark, `MOVE[kind](q, dx, dy)` gives the numbers of the
same mark after somebody has dragged it."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .canvas import Arc, Line, Poly, Text, bounds, chain, text_width
from .frame import FLAG, flag_symbol
from .standards import EXT_GAP, EXT_PAST

ARROW = 3.0
DATUM_STEM = 1.6                                 # stem of a datum symbol that stands on a leader
SHOULDER = 3.0                                   # the level end of a leader


@dataclass
class Mark:
    """A drawn mark, and what the checker has to know about it."""
    prims: list = field(default_factory=list)
    boxes: list = field(default_factory=list)            # where its texts stand
    dims: list = field(default_factory=list)
    leaders: list = field(default_factory=list)
    dimlines: list = field(default_factory=list)
    datums: list = field(default_factory=list)
    balloons: list = field(default_factory=list)

    def line(self, p, q, layer="DIM"):
        self.prims.append(Line(*p, *q, layer))

    def text(self, x, y, s, h, anchor="middle", rot=0, role="dim", box=None):
        t = Text(x, y, s, h, anchor, rot, role)
        self.prims.append(t)
        self.boxes.append(box or bounds([t]))


def arrow(x, y, ang, size=ARROW, layer="DIM"):
    """Filled 1:3 arrowhead with its tip at (x, y), pointing along `ang` radians."""
    c, s = math.cos(ang), math.sin(ang)
    w = size / 6
    return Poly([(x, y), (x - size * c - w * s, y - size * s + w * c), (x - size * c + w * s, y - size * s - w * c)],
                layer, True, "#000000")


def arrows_fit(L):
    """Do both arrowheads fit between the ends of a dimension line this long?"""
    return L >= 2 * ARROW + 0.8


def _tail(L):
    """How far the dimension line runs on past its ends, when the arrows stand outside."""
    return 0 if arrows_fit(L) else ARROW + 2


def _settle(c, run, a, b):
    """The nearest place for a number along its dimension line: between the arrows, or well outside of them."""
    left, right = a - _tail(b - a) - 1 - run / 2, b + _tail(b - a) + 1 + run / 2
    lo, hi = a + ARROW + 0.1 + run / 2, b - ARROW - 0.1 - run / 2
    if lo > hi:
        return min(c, left) if c < (a + b) / 2 else max(c, right)
    if c < lo - 1e-9:
        return lo if c > (lo + left) / 2 else min(c, left)
    if c > hi + 1e-9:
        return hi if c < (hi + right) / 2 else max(c, right)
    return c


# ------------------------------------------------------------- level and upright dimensions
def _run(q):
    """Length of the number along its dimension line. ASME writes all numbers level."""
    return q["h"] if q["asme"] and not q["hor"] else text_width(q["t"], q["h"])


def linear(q):
    """hor: is it level? a < b: its ends. fa, fb: where the extension lines start. y: the dimension line. c: centre of the number. t: its text."""
    m, h, hor, asme, a, b, y, c = Mark(dims=q["dims"]), q["h"], q["hor"], q["asme"], q["a"], q["b"], q["y"], q["c"]
    put = (lambda along, away: (along, away)) if hor else (lambda along, away: (away, along))
    run, tail = _run(q), _tail(b - a)
    inside, low = a < c - run / 2 and c + run / 2 < b, c < a
    for v, foot in ((a, q["fa"]), (b, q["fb"])):
        out = 1 if y > foot else -1
        st = foot + out * EXT_GAP
        if (y - st) * out > 0:
            m.line(put(v, st), put(v, y + out * EXT_PAST))
    plus, minus = (0, math.pi) if hor else (math.pi / 2, -math.pi / 2)
    m.dimlines.append((put(a, y), put(b, y)))
    if asme and inside:                                  # ASME breaks the line for the number
        half = run / 2 + 1
        m.line(put(a, y), put(c - half, y))
        m.line(put(c + half, y), put(b, y))
    else:
        m.line(put(a, y), put(b, y))
    if tail:
        m.prims += [arrow(*put(a, y), plus), arrow(*put(b, y), minus)]
        m.line(put(a - tail, y), put(a, y))
        m.line(put(b, y), put(b + tail, y))
    else:
        m.prims += [arrow(*put(a, y), minus), arrow(*put(b, y), plus)]
    if not inside and not asme:
        m.line(put(c - run / 2 - 1 if low else b + tail, y), put(a - tail if low else c + run / 2 + 1, y))
    elif not inside:                                     # a number that has stepped over another line stays tied to its arrow
        p, r = (c + run / 2 + 1, a - tail) if low else (b + tail, c - run / 2 - 1)
        if r - p > 0.5:
            m.line(put(p, y), put(r, y))
    if hor:
        m.text(c, y - h / 2 if asme else y + 0.9, q["t"], h)
    elif asme:
        m.text(y, c - h / 2, q["t"], h)
    else:
        m.text(y - 0.9, c, q["t"], h, rot=90)
    return m


def _move_linear(q, dx, dy):
    along, away = (dx, dy) if q["hor"] else (dy, dx)
    return dict(q, y=q["y"] + away, c=_settle(q["c"] + along, _run(q), q["a"], q["b"]))


def ordinate(q):
    """p: the place that is measured. e: where the line starts. k: how far out it bends, ends its bend, and stops. s: where the number stands along the side."""
    m, h, hor, out, (k1, k2, k3) = Mark(dims=q["dims"]), q["h"], q["hor"], q["out"], q["k"]
    put = (lambda along, away: (along, away)) if hor else (lambda along, away: (away, along))
    m.line(put(q["p"], q["e"]), put(q["p"], k1))
    m.line(put(q["p"], k1), put(q["s"], k2))
    m.line(put(q["s"], k2), put(q["s"], k3))
    if hor:
        m.text(q["s"] + h / 2, k3 + out * 0.8, q["t"], h, "end" if out < 0 else "start", 90)
    else:
        m.text(k3 + out * 0.8, q["s"] - h / 2, q["t"], h, "end" if out < 0 else "start")
    return m


def _move_ordinate(q, dx, dy):
    along, away = (dx, dy) if q["hor"] else (dy, dx)
    away = max(away * q["out"], (q["e"] - q["k"][0]) * q["out"] + 0.5) * q["out"]
    return dict(q, s=q["s"] + along, k=[v + away for v in q["k"]])


# ------------------------------------------------------------- sloping and angular ones
def _slant(q):
    (x0, y0), (x1, y1) = q["p"], q["r"]
    L = math.hypot(x1 - x0, y1 - y0)
    return L, (x1 - x0) / L, (y1 - y0) / L


def aligned(q):
    """The distance of two points p and r along the line that joins them. off: how far beside them, to the left of the way from p to r when
    positive. c: place of the number along the line, 0 in the middle."""
    m, h, (L, ux, uy), off, c = Mark(dims=q["dims"]), q["h"], _slant(q), q["off"], q["c"]
    sg = 1 if off > 0 else -1
    nx, ny = -uy * sg, ux * sg
    a, b = ((e[0] + nx * abs(off), e[1] + ny * abs(off)) for e in (q["p"], q["r"]))
    rot = math.degrees(math.atan2(uy, ux))
    rot = (rot + 90) % 180 - 90                            # read from below or from the right
    rot = 90.0 if rot <= -89.9 else rot
    vx, vy = -math.sin(math.radians(rot)), math.cos(math.radians(rot))          # from the foot of the text to its head
    run, tail = text_width(q["t"], h), _tail(L)
    end = 0 if abs(c) + run / 2 < L / 2 else 1 if c > 0 else -1
    far = abs(c) + run / 2 + 1 if end else L / 2
    x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    lo, hi = -(far if end < 0 else L / 2 + tail), (far if end > 0 else L / 2 + tail)
    m.line((x + ux * lo, y + uy * lo), (x + ux * hi, y + uy * hi))
    for e in (q["p"], q["r"]):
        m.line((e[0] + nx * EXT_GAP, e[1] + ny * EXT_GAP), (e[0] + nx * (abs(off) + EXT_PAST), e[1] + ny * (abs(off) + EXT_PAST)))
    ang = math.atan2(uy, ux) + (math.pi if tail else 0)
    m.prims += [arrow(*a, ang + math.pi), arrow(*b, ang)]
    m.text(x + ux * c + vx * .9, y + uy * c + vy * .9, q["t"], h, rot=rot)
    m.dimlines.append((a, b))
    return m


def _move_aligned(q, dx, dy):
    L, ux, uy = _slant(q)
    return dict(q, off=q["off"] - dx * uy + dy * ux, c=_settle(q["c"] + dx * ux + dy * uy, text_width(q["t"], q["h"]), -L / 2, L / 2))


def angle(q):
    """at: the corner. a, b: directions of the legs in degrees, the angle is what lies between them. r: radius of the dimension line. c: centre of the number."""
    m, h, (x, y), a, b, r = Mark(dims=q["dims"]), q["h"], q["at"], q["a"], q["b"], q["r"]
    turn, at = b - a, lambda deg, r: (x + r * math.cos(math.radians(deg)), y + r * math.sin(math.radians(deg)))
    over = 0 if math.radians(abs(turn)) * r >= 2 * ARROW + 1 else math.degrees((ARROW + 3) / r)
    s0 = a - math.copysign(over, turn)
    s1 = s0 + turn + 2 * math.copysign(over, turn) if over else b
    for d in (a, b):                                       # along the edge itself nothing shows, past its end it is the extension
        m.line(at(d, 0.8), at(d, r + EXT_PAST))
    m.prims.append(Arc(x, y, r, min(s0, s1), max(s0, s1), "DIM"))
    sg = math.copysign(1, turn) * (-1 if over else 1)
    for deg, way in ((a, -sg), (b, sg)):
        e, lean = math.radians(deg), math.degrees(ARROW / 2 / r) * -way          # the arrow lies on the arc, not on its tangent
        m.prims.append(arrow(x + r * math.cos(e), y + r * math.sin(e), math.radians(deg + 90 * way + lean)))
    m.text(q["c"][0], q["c"][1] - h / 2, q["t"], h)
    return m


def _move_angle(q, dx, dy):
    (x, y), (cx, cy) = q["at"], q["c"]
    d = math.hypot(cx - x, cy - y) or 1
    r = max(8.0, q["r"] + math.hypot(cx + dx - x, cy + dy - y) - d)
    return dict(q, r=r, c=[cx + dx, cy + dy])


# --------------------------------------------------------------------- datums
def datum_box(p, d, h, stem):
    """Frame of a datum symbol, and its stem. The triangle stands at p, d points away from the surface."""
    (x, y), (dx, dy), t, b = p, d, 2.4, h * 1.75
    reach = b / 2 / max(abs(dx), abs(dy))                  # from the frame to its centre, also on a slant
    q = (x + dx * (t + stem), y + dy * (t + stem))
    cx, cy = q[0] + dx * reach, q[1] + dy * reach
    return (cx - b / 2, cy - b / 2, cx + b / 2, cy + b / 2), ((x + dx * 0.3, y + dy * 0.3), q)


def datum(q, m=None):
    """Filled triangle on the surface, stem and boxed letter (ISO 5459 / ASME Y14.5). ext: a line that carries the edge on to the triangle."""
    m, (x, y), (dx, dy), t, w = m or Mark(), q["p"], q["d"], 2.4, 1.4
    box, (_, e) = datum_box(q["p"], q["d"], q["h"], q["stem"])
    if q.get("ext"):
        m.line(q["ext"][:2], q["ext"][2:])
    m.prims += [Poly([(x - dy * w, y + dx * w), (x + dy * w, y - dx * w), (x + dx * t, y + dy * t)], "DIM", True, "#000000"),
                Poly([(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])], "DIM", True)]
    m.line((x + dx * t, y + dy * t), e)
    m.text((box[0] + box[2]) / 2, (box[1] + box[3]) / 2 - q["h"] / 2, q["letter"], q["h"], role="datum", box=box)
    m.datums.append(q["letter"])
    return m


def _move_datum(q, dx, dy):
    """The symbol slides along its edge, and its stem gets longer or shorter. On a dimension or a rim there is only the stem."""
    (x, y), (nx, ny) = q["p"], q["d"]
    out = dict(q, stem=max(2.0, q["stem"] + dx * nx + dy * ny))
    if q.get("edge"):
        (px, py), (rx, ry) = q["edge"]
        L = math.hypot(rx - px, ry - py)
        ux, uy = ((rx - px) / L, (ry - py) / L) if L > 1e-6 else (-ny, nx)
        k = (x - px) * ux + (y - py) * uy + dx * ux + dy * uy
        out["p"] = [px + ux * k, py + uy * k]
        end, sg = ((px, py), -1) if k < 0 else ((rx, ry), 1)
        out["ext"] = None if 0 <= k <= L else [end[0] + sg * ux * .8, end[1] + sg * uy * .8, out["p"][0] + sg * ux * 2, out["p"][1] + sg * uy * 2]
    return out


# --------------------------------------------------------------------- leaders
def note(q):
    """Text with a leader. at, r: the circle that it points at, r is 0 for a point. tip: the arrow. g: the elbow. sh: the shoulder, to the
    right when positive. lead: "note", "surface" (a dot, for a place inside an outline), "detail" (no arrow) or "flag" (the number of a note in a
    triangle)."""
    m, h, tip, g, sh = Mark(dims=q["dims"]), q["h"], tuple(q["tip"]), tuple(q["g"]), q["sh"]
    w, hh = (k * h for k in FLAG)
    flag = q["lead"] == "flag"
    m.line(tip, g)
    m.line(g, (g[0] + sh + (math.copysign(w / 4, sh) if flag else 0), g[1]))
    if q["lead"] == "surface":
        m.prims.append(Arc(*tip, 0.6, layer="DIM", fill="#000000"))
    elif q["lead"] != "detail":
        m.prims.append(arrow(*tip, math.atan2(tip[1] - g[1], tip[0] - g[0])))
    if flag:
        x, y = g[0] + sh - (0 if sh > 0 else w), g[1] - hh / 2
        m.prims += flag_symbol(x, y, q["lines"][0], h)
        m.boxes.append((x, y, x + w, y + hh))
    else:
        for i, t in enumerate(q["lines"]):
            m.text(g[0] + sh + (0.8 if sh > 0 else -0.8), g[1] - h / 2 - i * h * 1.5, t, h, "start" if sh > 0 else "end")
    if q.get("datum"):
        datum(dict(p=(g[0] + sh / 2, g[1]), d=(0, 1), letter=q["datum"], stem=DATUM_STEM, h=h), m)
    m.leaders.append((tip, g, q["lead"]))
    return m


def _move_note(q, dx, dy):
    (x, y), r, g, sh = q["at"], q["r"], [q["g"][0] + dx, q["g"][1] + dy], q["sh"]
    if (g[0] - x) * (q["g"][0] - x) < 0:                 # it has changed sides, so the text goes on outward
        sh = math.copysign(sh, g[0] - x)
    deg = math.degrees(math.atan2(g[1] - y, g[0] - x))
    if q.get("on") and r:                                # the view draws only a part of the circle: stay on it
        drawn, gap = (lambda t: any((t - a) % 360 <= b - a for a, b in q["on"])), lambda t: abs((t - deg + 180) % 360 - 180)
        if not drawn(deg):                               # from the other side the leader comes through the centre
            deg = deg + 180 if drawn(deg + 180) else min((e for ab in q["on"] for e in ab), key=gap)
    tip = [x + r * math.cos(math.radians(deg)), y + r * math.sin(math.radians(deg))]
    return dict(q, g=g, sh=sh, tip=tip) if math.dist(tip, g) > 2 else dict(q, sh=sh)      # a leader without length says nothing


def balloon(q):
    """n: item number. tip: the dot on the part. g, R: the circle."""
    m, h, tip, g, R = Mark(), q["h"], tuple(q["tip"]), tuple(q["g"]), q["R"]
    a = math.atan2(tip[1] - g[1], tip[0] - g[0])
    e = (g[0] + R * math.cos(a), g[1] + R * math.sin(a))
    m.line(e, tip)
    m.prims += [Arc(*tip, 0.7, layer="DIM", fill="#000000"), Arc(*g, R, layer="TABLE", fill="#ffffff")]      # a dot: the leader ends on a surface
    m.text(g[0], g[1] - h / 2, str(q["n"]), h, role="balloon", box=(g[0] - R, g[1] - R, g[0] + R, g[1] + R))
    m.balloons.append(q["n"])
    m.leaders.append((tip, e, "balloon"))
    return m


def tag(q):
    """Short name beside a hole. lead: [rim, label], the line between the two when they are far apart."""
    m = Mark()
    m.text(q["x"], q["y"], q["t"], q["h"], "start", role="tag")
    if q["lead"]:
        m.line(*q["lead"])
    return m


def _move_tag(q, dx, dy):
    x, y, (cx, cy), r = q["x"] + dx, q["y"] + dy, q["at"], q["r"]
    px, py = min(max(cx, x), x + text_width(q["t"], q["h"])), min(max(cy, y), y + q["h"])
    d = math.hypot(px - cx, py - cy)
    lead = [[cx + (px - cx) / d * r, cy + (py - cy) / d * r], [px, py]] if d > r + 3 else None
    return dict(q, x=x, y=y, lead=lead)


# --------------------------------------------------------------------- plain ones
def label(q):
    """Title of a view."""
    m = Mark()
    m.text(q["x"], q["y"], q["t"], q["h"], role="label")
    return m


def text(q):
    """Lines of text that stand on their own. x, y: foot of the first line on the left."""
    m = Mark()
    for i, t in enumerate(q["lines"]):
        m.text(q["x"], q["y"] - i * q["h"] * 1.5, t, q["h"], "start", role="note")
    return m


def axis(q):
    """Centre lines. lines: [[x1, y1, x2, y2]]"""
    return Mark([Line(*p, "CENTER", chain(math.hypot(p[2] - p[0], p[3] - p[1]))) for p in q["lines"]])


def stand(kind, q):
    """Where a mark stands, from the place on the part that it belongs to. A sheet that is drawn again has its marks at other places, but what a
    person has moved shall keep this distance."""
    if kind in ("linear", "ordinate"):
        along, away = (q["c"] - (q["a"] + q["b"]) / 2, q["y"] - q["fa"]) if kind == "linear" else (q["s"] - q["p"], q["k"][0] - q["e"])
        return (along, away) if q["hor"] else (away, along)
    if kind == "aligned":
        _, ux, uy = _slant(q)
        return q["c"] * ux - q["off"] * uy, q["c"] * uy + q["off"] * ux
    if kind == "datum":
        (x, y), (nx, ny), s = q["edge"][0] if q.get("edge") else q["p"], q["d"], q["stem"]
        return q["p"][0] - x + nx * s, q["p"][1] - y + ny * s
    if kind in ("note", "balloon", "angle"):
        (x, y), (gx, gy) = q["tip" if kind == "balloon" else "at"], q["c" if kind == "angle" else "g"]
        return gx - x, gy - y
    return (q["x"] - q["at"][0], q["y"] - q["at"][1]) if kind == "tag" else None


_shift = lambda q, dx, dy: dict(q, x=q["x"] + dx, y=q["y"] + dy)
DRAW = dict(linear=linear, ordinate=ordinate, aligned=aligned, angle=angle, datum=datum, note=note, balloon=balloon, tag=tag, label=label, text=text, axis=axis)
MOVE = dict(linear=_move_linear, ordinate=_move_ordinate, aligned=_move_aligned, angle=_move_angle, datum=_move_datum, note=_move_note, tag=_move_tag,
            label=_shift, text=_shift, balloon=lambda q, dx, dy: dict(q, g=[q["g"][0] + dx, q["g"][1] + dy]))
