"""One annotated view: projected geometry plus dimensions, callouts, datums and centre lines.

Coordinates here are paper millimetres measured from the projected model origin, so views that share an
axis stay aligned when the layout moves them.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import shapely
from numba import njit
from shapely.affinity import scale

from .frame import FLAG, flag_symbol
from .canvas import Arc, Image, Line, Poly, Text, bounds, chain, specks, text_width
from .projection import hatch_lines, tidy
from .standards import DIM_FIRST, DIM_LANES, DIM_STEP, DIM_STEP_TIGHT, EXT_GAP, EXT_PAST, SPECK

ARROW = 3.0
DATUM_STEM = 1.6                                 # stem of a datum symbol that stands on a leader


def seg_hit_rect(p, q, r):
    """Does segment pq touch rectangle r? (Liang-Barsky)"""
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for d, a in ((-dx, p[0] - r[0]), (dx, r[2] - p[0]), (-dy, p[1] - r[1]), (dy, r[3] - p[1])):
        if abs(d) < 1e-12:
            if a < 0:
                return False
        else:
            t = a / d
            if d < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def segs_cross(a, b, c, d):
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(a, b, c) * o(a, b, d) < -1e-9 and o(c, d, a) * o(c, d, b) < -1e-9


@njit(cache=True)
def _touch(P, Q, R, out):
    for i in range(len(P)):
        for j in range(len(R)):
            t0, t1, ok = 0.0, 1.0, True
            for k in range(2):
                d = Q[i, k] - P[i, k]
                for dd, a in ((-d, P[i, k] - R[j, k]), (d, R[j, k + 2] - P[i, k])):
                    if abs(dd) < 1e-12:
                        ok = ok and a >= 0
                    elif dd < 0:
                        t0 = max(t0, a / dd)
                    else:
                        t1 = min(t1, a / dd)
            out[i, j] = ok and t0 <= t1


def _hits(P, Q, R):
    """Boolean matrix: does segment i (P[i], Q[i]) touch rectangle j? Liang-Barsky, compiled."""
    out = np.zeros((len(P), len(R)), np.bool_)
    if out.size:
        _touch(*(np.ascontiguousarray(k, np.float64) for k in (P, Q, R)), out)
    return out


def _crosses(P, Q, S):
    """Boolean matrix: does segment i (P[i], Q[i]) properly cross segment j (S[j] = x1 y1 x2 y2)?"""
    if not len(S) or not len(P):
        return np.zeros((len(P), len(S)), bool)
    C, D = S[None, :, :2], S[None, :, 2:]
    A, B = P[:, None, :], Q[:, None, :]
    o = lambda a, b, c: (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])
    return (o(A, B, C) * o(A, B, D) < -1e-9) & (o(C, D, A) * o(C, D, B) < -1e-9)


def chords(prims, layers):
    """Geometry on these layers as an N x 4 array of short straight segments, arcs and curves included."""
    out = []
    for p in prims:
        if getattr(p, "layer", None) not in layers:
            continue
        if isinstance(p, Line):
            out.append((p.x1, p.y1, p.x2, p.y2))
        elif isinstance(p, Arc):
            n = max(2, int(abs(p.a1 - p.a0) / 12) + 1)
            t = [math.radians(p.a0 + (p.a1 - p.a0) * i / n) for i in range(n + 1)]
            q = [(p.cx + p.r * math.cos(a), p.cy + p.r * math.sin(a)) for a in t]
            out += [(*a, *b) for a, b in zip(q, q[1:])]
        elif isinstance(p, Poly):
            out += [(*a, *b) for a, b in zip(p.pts, p.pts[1:])]
    return np.array(out, float).reshape(-1, 4)


def rects_hit(a, b, pad=0.0):
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def fmt(v, opts):
    """Number formatting: ISO drops trailing zeros; inch drawings drop the leading zero instead."""
    if opts.units == "in":
        s = f"{v / 25.4:.{max(opts.decimals, 2)}f}"
        return s[1:] if s.startswith("0.") else s
    s = f"{v:.{opts.decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def arrow(x, y, ang, size=ARROW, layer="DIM"):
    """Filled 1:3 arrowhead with its tip at (x, y), pointing along `ang` radians."""
    c, s = math.cos(ang), math.sin(ang)
    w = size / 6
    return Poly([(x, y), (x - size * c - w * s, y - size * s + w * c), (x - size * c + w * s, y - size * s - w * c)],
                layer, True, "#000000")


class View:
    def __init__(self, name, proj, scale, opts, h=3.5, label="", hidden=False, smooth=False,
                 hatch=None, black_below=0.9, image=None):
        self.name, self.proj, self.s, self.opts, self.h, self.label = name, proj, scale, opts, h, label
        self.prims, self.lines, self.texts, self.dims_out, self.leaders, self.balloons = [], [], [], [], [], []
        self.tol, self.signs = None, {}                  # approved tolerances of the part, and which way its axes run in this view
        self.linear = {k: [] for k in ("bottom", "top", "left", "right")}
        self.ords = {k: [] for k in self.linear}
        self.reserve = {k: 0.0 for k in self.linear}
        self.reach = dict(self.reserve)
        self.calls, self.datum_req, self.datums = [], [], []
        self.dropped, self.show_hidden = [], hidden
        self.tags, self.circles, self.lanes_used, self.axes = [], [], {}, []
        self.dimlines = []                       # dimension lines proper: leaders keep off these
        self.rings = []                          # circles around the areas of detail views: text keeps off these
        self.marks = []                          # boxes around the arrows of cutting planes: leaders keep off these
        self.slants, self.angles = [], []        # aligned and angular dimensions
        self.center_lines = []                   # (vertical?, position, low, high) of the axes that are drawn already
        self.near = None                         # for a view that is placed freely: (view, point there) it belongs to
        self._edges = None
        b = proj.bounds()
        self.body = tuple(v * scale for v in b)
        if image:                                # (png, x, y, w, h) in model units
            png, x, y, w, hh = image
            self.prims.append(Image(x * scale, y * scale, w * scale, hh * scale, png))
        for k, (key, pg) in enumerate(proj.hatches):
            self._hatch(key, pg, (hatch or {}).get(key, (45, 3.0)), black_below)
        if smooth:
            self._geo(proj.smooth, "SMOOTH")
        if hidden:
            self._geo(proj.hidden, "HIDDEN")
        self._geo(proj.visible, "VISIBLE")
        stray = {id(p) for p in specks(self.prims, SPECK)}
        self.prims = [p for p in self.prims if id(p) not in stray]

    # ------------------------------------------------------------- geometry
    def P(self, p):
        return (p[0] * self.s, p[1] * self.s)

    def _geo(self, curves, layer):
        s = self.s
        for c in curves:
            if c.kind == "line":
                (a, b), (d, e) = c.pts[0], c.pts[-1]
                if layer == "HIDDEN" and math.hypot(a - d, b - e) * s < 0.6:
                    continue
                self.prims.append(Line(a * s, b * s, d * s, e * s, layer))
            elif c.kind == "arc":
                self.prims.append(Arc(c.c[0] * s, c.c[1] * s, c.r * s, c.a0, c.a1, layer))
            else:
                self.prims.append(Poly([(x * s, y * s) for x, y in c.pts], layer))

    def _hatch(self, key, pg, style, black_below):
        ang, sp = style
        g = tidy(scale(pg, self.s, self.s, origin=(0, 0)))
        for part in getattr(g, "geoms", [g]):
            if part.is_empty:
                continue
            if part.buffer(-black_below / 2).is_empty:      # thin section: solid black, as for gaskets
                self.prims.append(Poly(list(part.exterior.coords), "HATCH", True, "#000000"))
                continue
            x0, y0, x1, y1 = part.bounds
            gap = min(sp, max(1.0, min(x1 - x0, y1 - y0) / 2.5))
            for a, b in hatch_lines(part, gap, ang):
                self.prims.append(Line(*a, *b, "HATCH"))

    def add_line(self, x1, y1, x2, y2, layer="DIM", block=True):
        self.prims.append(Line(x1, y1, x2, y2, layer))
        if block:
            self.lines.append(((x1, y1), (x2, y2)))

    def add_text(self, x, y, s, anchor="middle", rot=0, h=None, role="dim"):
        t = Text(x, y, s, h or self.h, anchor, rot, role)
        self.prims.append(t)
        self.texts.append(bounds([t]))
        return t

    def center_mark(self, c, r, extra=2.0):
        x, y = self.P(c)
        L = r * self.s + extra
        if r * self.s < 2.5:                               # small circle: plain cross, no dashes
            self.prims += [Line(x - L, y, x + L, y, "DIM"), Line(x, y - L, x, y + L, "DIM")]
        else:
            self.prims += [Line(x - L, y, x + L, y, "CENTER"), Line(x, y - L, x, y + L, "CENTER")]

    def tag(self, c, r, text):
        """Short label beside a hole, for hole tables."""
        self.tags.append((self.P(c), r * self.s, text))

    def _finish_tags(self):
        """Hole tags go right beside their hole. Where that is not possible or not clear, a short leader ties them to it."""
        h = self.h * 0.9
        S, axes = chords(self.prims, ("VISIBLE", "DIM")), chords(self.prims, ("CENTER", "CUTTING"))
        rims = np.array([(a, b, q) for (a, b), q, _ in self.tags]).reshape(-1, 3)
        gap, turn = np.repeat((0.8, 2.0, 3.5, 5.5, 8.0, 11.0, 15.0, 20.0), 16), np.tile(np.arange(16), 8)
        dx, dy = np.cos(np.radians(45 + 22.5 * turn)), np.sin(np.radians(45 + 22.5 * turn))
        px, py = (np.where(k > 0.3, 0.0, np.where(k < -0.3, 1.0, 0.5)) for k in (dx, dy))     # which end of the label is near the hole
        for i in sorted(range(len(self.tags)), key=lambda i: self.tags[i][1]):
            (x, y), r, t = self.tags[i]
            w = text_width(t, h)
            cx, cy = x + dx * (r + gap), y + dy * (r + gap)              # nearest points of the 128 positions to try
            box = np.stack([cx - w * px, cy - h * py, cx - w * px + w, cy - h * py + h], 1)
            reach = r + gap[-1] + w + 1
            win = (x - reach, y - reach, x + reach, y + reach)
            near_by = lambda A: A[(np.minimum(A[:, 0], A[:, 2]) < win[2]) & (np.maximum(A[:, 0], A[:, 2]) > win[0]) &
                                  (np.minimum(A[:, 1], A[:, 3]) < win[3]) & (np.maximum(A[:, 1], A[:, 3]) > win[1])]
            texts, seg, ax = near_by(np.array(self.texts, float).reshape(-1, 4)), near_by(S), near_by(axes)
            c = gap * 0.8 + (turn % 4 > 0) * 0.5 + (turn % 2) * 0.5
            c += 100 * ((box[:, None, :2] < texts[None, :, 2:] + 0.4) & (texts[None, :, :2] < box[:, None, 2:] + 0.4)).all(2).sum(1)
            o = rims[(np.arange(len(rims)) != i) & (np.hypot(rims[:, 0] - x, rims[:, 1] - y) < 1.5 * reach + rims[:, 2])]
            q = o[None, :, 2]
            u0, u1 = box[:, None, :2] - o[None, :, :2], box[:, None, 2:] - o[None, :, :2]
            lo = np.hypot(*np.moveaxis(np.maximum(0, np.maximum(u0, -u1)), 2, 0))        # nearest and farthest point of the label
            hi = np.hypot(*np.moveaxis(np.maximum(np.abs(u0), np.abs(u1)), 2, 0))        # from the centre of each other hole
            on_rim = (lo < q + 0.3) & (hi > q - 0.3)
            c += 40 * (on_rim | (hi <= q - 0.3) & (np.hypot(x - o[:, 0], y - o[:, 1]) >= o[:, 2])[None]).sum(1)
            c += 15 * _hits(seg[:, :2], seg[:, 2:], box).sum(0) + 6 * _hits(ax[:, :2], ax[:, 2:], box).sum(0)
            other = np.where(lo > q, lo - q, q - hi).min(1, initial=1e9)
            lead = (gap > 3.5) | (other < gap + 0.5)                     # closer to another hole than to its own
            rim = np.stack([x + dx * r, y + dy * r], 1)
            c += np.where(lead, 3 + 25 * _hits(rim, np.stack([cx, cy], 1), texts).sum(1) + 6 * (gap < 3), 0)
            k = int(np.argmin(c))
            if c[k] >= 40:
                self.dropped.append(f"hole tag {t}")
                continue
            self.add_text(box[k, 0], box[k, 1], t, "start", h=h, role="tag")
            if lead[k]:
                self.add_line(*rim[k], cx[k], cy[k])

    def origin_mark(self, p):
        """Small X-Y arrows at the zero point of a hole table. Returns the positive directions, right and up = +1."""
        x, y = self.P(p)
        L = 9.0
        sx = 1 if abs(x - self.body[0]) <= abs(x - self.body[2]) else -1
        sy = 1 if abs(y - self.body[1]) <= abs(y - self.body[3]) else -1
        o = (x - sx * 3.5, y - sy * 3.5)
        for d, t in (((sx, 0), "X"), ((0, sy), "Y")):
            e = (o[0] + d[0] * L, o[1] + d[1] * L)
            self.add_line(*o, *e)
            self.prims.append(arrow(*e, math.atan2(d[1], d[0])))
            self.axes.append((o, d, L, t))
        for side in (("left" if sx > 0 else "right"), ("bottom" if sy > 0 else "top")):
            self.reserve[side] = max(self.reserve[side], 6.0)
        return sx, sy

    def _finish_axes(self):
        """The X and Y of the zero point: at the arrow head, or beside the arrow where a line would run through the letter."""
        h = self.h
        for (x, y), (dx, dy), L, t in self.axes:
            w, S = text_width(t, h), chords(self.prims, ("VISIBLE", "DIM", "CENTER", "CUTTING"))
            best = None
            for i, (along, side) in enumerate([(L + 1, 0)] + [(L - q, k) for q in (4, 2, 6, 0, 8) for k in (-1, 1)] + [(L + q, 0) for q in (2, 3, 4, 5)]):
                cx, cy = x + dx * along, y + dy * along
                if side:
                    cx, cy = cx + abs(dy) * side * (1.2 + w / 2), cy + abs(dx) * side * (1.2 + h / 2)
                else:
                    cx, cy = cx + dx * w / 2, cy + dy * h / 2
                bx, by = cx - w / 2, cy - h / 2
                box = np.array([[bx, by, bx + w, by + h]])
                c = i * 0.1 + 5 * int(_hits(S[:, :2], S[:, 2:], box).sum()) + 20 * sum(rects_hit(tuple(box[0]), q, 0.3) for q in self.texts)
                if best is None or c < best[0]:
                    best = (c, bx, by)
            self.add_text(best[1], best[2], t, "start")

    def detail_mark(self, c, r, letter):
        """Thin circle around the region a detail view enlarges."""
        x, y = self.P(c)
        self.prims.append(Arc(x, y, r * self.s, layer="DIM"))
        self.rings += [tuple(q) for q in chords(self.prims[-1:], ("DIM",))]
        self.callout([(c, r)], [letter], kind="detail")

    def center_line(self, a, b, extra=2.5):
        (x1, y1), (x2, y2) = self.P(a), self.P(b)
        d = math.hypot(x2 - x1, y2 - y1) or 1
        if min(abs(x2 - x1), abs(y2 - y1)) < 1e-6:         # one line for an axis, however many features sit on it
            up = abs(x2 - x1) < 1e-6
            at, lo, hi = (x1, *sorted((y1, y2))) if up else (y1, *sorted((x1, x2)))
            if any(u == up and abs(at - q) < 0.05 and p <= lo + 0.1 and hi - 0.1 <= r for u, q, p, r in self.center_lines):
                return
            self.center_lines.append((up, at, lo, hi))
        ux, uy = (x2 - x1) / d * extra, (y2 - y1) / d * extra
        self.prims.append(Line(x1 - ux, y1 - uy, x2 + ux, y2 + uy, "CENTER"))

    def cut_line(self, vertical, at, letter, sight):
        """Cutting-plane line across the view. sight=+1/-1: arrows point to +/- on the cross axis."""
        x0, y0, x1, y1 = self.body
        v, e, k = at * self.s, 5.0, 4.0
        self.center_lines.append((vertical, v, y0, y1) if vertical else (vertical, v, x0, x1))      # it also stands for an axis under it
        ends = ((v, y0 - e), (v, y1 + e)) if vertical else ((x0 - e, v), (x1 + e, v))
        self.prims.append(Line(*ends[0], *ends[1], "CUTTING"))
        for i, (px, py) in enumerate(ends):
            o = -1 if i == 0 else 1
            inner = (px, py - o * k) if vertical else (px - o * k, py)
            self.prims.append(Line(px, py, *inner, "VISIBLE"))
            tip = (px + sight * 6, py) if vertical else (px, py + sight * 6)
            self.add_line(px, py, *tip, "DIM")
            self.marks.append((min(px, tip[0]) - 1, min(py, tip[1]) - 1, max(px, tip[0]) + 1, max(py, tip[1]) + 1))
            self.prims.append(arrow(*tip, (0 if sight > 0 else math.pi) if vertical else math.copysign(math.pi / 2, sight), 3.6))
            hh = self.h * 1.4
            if vertical:
                self.add_text(px + sight * 3, py + (1.2 if o > 0 else -1.2 - hh), letter, h=hh, role="section")
            else:
                self.add_text(px + (1.5 if o > 0 else -1.5), py + sight * 3 - hh / 2, letter, "start" if o > 0 else "end", h=hh, role="section")
        for side in (("top", "bottom") if vertical else ("left", "right")):
            self.reserve[side] = max(self.reserve[side], 5.0 + self.h * 1.4 + 1)

    def sight(self, spots, n, letter):
        """Arrow and letter of an auxiliary view: it points square at the sloping face, from where the reader stands. spots: points
        on the face, n: the direction it looks. The arrow takes the place that is free of lines and sticks out least."""
        L = math.hypot(*n)
        nx, ny, hh, S, best = n[0] / L, n[1] / L, self.h * 1.4, chords(self.prims, ("VISIBLE", "CENTER", "CUTTING")), None
        w = text_width(letter, hh)
        x0, y0, x1, y1 = self.body
        for i, p in enumerate(spots):
            x, y = self.P(p)
            for gap in (2.0, 5.0, 9.0):
                for sg in (1, -1):
                    tip, tail = (x + nx * gap, y + ny * gap), (x + nx * (gap + 11), y + ny * (gap + 11))
                    c = (tail[0] - ny * sg * (1.5 + (w * abs(ny) + hh * abs(nx)) / 2) - nx * 3, tail[1] + nx * sg * (1.5 + (w * abs(ny) + hh * abs(nx)) / 2) - ny * 3)
                    box = (c[0] - w / 2, c[1] - hh / 2, c[0] + w / 2, c[1] + hh / 2)
                    all_ = (min(box[0], tip[0], tail[0]), min(box[1], tip[1], tail[1]), max(box[2], tip[0], tail[0]), max(box[3], tip[1], tail[1]))
                    over = (max(0, x0 - all_[0]), max(0, y0 - all_[1]), max(0, all_[2] - x1), max(0, all_[3] - y1))
                    cost = sum(over) + i * 0.5 + gap * 0.5 + self._clash(box, [(tip, tail)], S)
                    for k, sides in enumerate((("left", "right"), ("bottom", "top"))):       # extension lines that will pass here
                        for side, q in zip(sides, (over[k], over[k + 2])):
                            at = [d["p"] for d in self.ords[side]] + [v for d in self.linear[side] for v in (d["a"], d["b"])] if q else []
                            cost += 8 * sum(all_[1 - k] - 0.5 < v < all_[3 - k] + 0.5 for v in set(at))
                    if best is None or cost < best[0]:
                        best = (cost, tip, tail, c, all_, over)
        _, tip, tail, c, all_, over = best
        self.add_line(*tail, *tip)
        self.prims.append(arrow(*tip, math.atan2(-ny, -nx), 3.6))
        self.add_text(c[0], c[1] - hh / 2, letter, h=hh, role="section")
        self.marks.append((all_[0] - 1, all_[1] - 1, all_[2] + 1, all_[3] + 1))
        for side, q in zip(("left", "bottom", "right", "top"), over):
            if q > 0:
                self.reserve[side] = max(self.reserve[side], q)

    # ---------------------------------------------------------- dimensions
    def dim(self, side, a, b, ea, eb, value, prefix="", suffix="", axis="", ref=False, datum=None, origin=0, each=1):
        """Linear dimension. a, b: model coordinates along the side. ea, eb: where extension lines start.
        origin: 0 when neither end is a baseline, -1 when a is the baseline, +1 when b is.
        each: number of equal steps that the distance is made of."""
        span = tuple(sorted((a * self.signs[axis], b * self.signs[axis]))) if axis in self.signs else None
        own = self.tol.length("xyz".index(axis), *span) if span and each == 1 and not ref else ""
        t = f"{prefix}{fmt(value, self.opts)}{suffix}{own}"
        if each > 1:
            t = f"{each}X {fmt(value / each, self.opts)} (={t})"
        if span and not (own or ref or prefix) and self.tol.is_exact("xyz".index(axis), span):
            t = f"│{t}│"
        s = self.s
        self.linear[side].append(dict(a=a * s, b=b * s, ea=ea * s, eb=eb * s, t=f"({t})" if ref else t, datum=datum,
                                      value=value, axis=axis, origin=origin, pre=prefix, span=span if each == 1 and not ref else None))

    def ordinate(self, side, at, start, value, axis=""):
        span, t = None, fmt(abs(value), self.opts)
        if axis in self.signs and value:
            v = at * self.signs[axis]
            span = tuple(sorted((v - value, v)))
            own = self.tol.length("xyz".index(axis), *span)
            t = t + own if own or not self.tol.is_exact("xyz".index(axis), span) else f"│{t}│"
        self.ords[side].append(dict(p=at * self.s, e=start * self.s, t=t, value=abs(value), axis=axis, span=span))

    def _record(self, axis, value, text, kind):
        self.dims_out.append(dict(axis=axis, value=round(value, 3), text=text, view=self.name, kind=kind))

    def _foot(self, v, e, hor):
        """Where an extension line starts: `e`, or the nearest end of a drawn edge on the same line when `e` is not on an edge."""
        if self._edges is None:
            self._edges = chords(self.prims, ("VISIBLE", "HIDDEN"))
        S = self._edges if hor else self._edges[:, [1, 0, 3, 2]]
        if len(S) and not _hits(S[:, :2], S[:, 2:], np.array([[v - .2, e - .4, v + .2, e + .4]])).any():
            ends = np.concatenate([S[:, :2], S[:, 2:]])
            ends = ends[np.abs(ends[:, 0] - v) < 0.05, 1]
            if len(ends):
                return float(ends[np.abs(ends - e).argmin()])
        return e

    def _finish_side(self, side):
        hor = side in ("bottom", "top")
        out = -1 if side in ("bottom", "left") else 1
        x0, y0, x1, y1 = self.body
        edge = {"bottom": y0, "top": y1, "left": x0, "right": x1}[side]
        off = self.reserve[side]
        h, asme = self.h, self.opts.standard == "ASME"
        put = (lambda along, away: (along, away)) if hor else (lambda along, away: (away, along))

        if self.ords[side]:
            items = sorted(self.ords[side], key=lambda d: d["p"])
            gap, pos = h * 1.45, [d["p"] for d in items]
            for _ in range(200):                           # spread labels apart, keeping them centred
                moved = False
                for i in range(len(pos) - 1):
                    lack = gap - (pos[i + 1] - pos[i])
                    if lack > 1e-3:
                        pos[i] -= lack / 2
                        pos[i + 1] += lack / 2
                        moved = True
                if not moved:
                    break
            w = max(text_width(d["t"], h) for d in items)
            k1, k2, k3 = (edge + out * (off + v) for v in (3, 7, 9))
            for d, q in zip(items, pos):
                e = min(d["e"] * out, edge * out) * out + out * 0.8
                self.add_line(*put(d["p"], e), *put(d["p"], k1))
                self.add_line(*put(d["p"], k1), *put(q, k2))
                self.add_line(*put(q, k2), *put(q, k3))
                if hor:
                    self.add_text(q + h / 2, k3 + out * 0.8, d["t"], "end" if out < 0 else "start", 90)
                else:
                    self.add_text(k3 + out * 0.8, q - h / 2, d["t"], "end" if out < 0 else "start")
                self._record(d["axis"], d["value"], d["t"], "ordinate")
                self.dims_out[-1]["span"] = d["span"]
            off += 10 + w

        reqs = sorted(self.linear[side], key=lambda d: abs(d["b"] - d["a"]))
        if reqs:
            first = DIM_FIRST if not self.ords[side] else 6.0
            widest = max(text_width(d["t"], h) for d in reqs)
            ends = sorted((v, k) for d in reqs for v, k in ((min(d["a"], d["b"]) + 1e-3, 1), (max(d["a"], d["b"]) - 1e-3, -1)))
            depth = max(np.cumsum([k for _, k in ends]))           # so many dimension lines have to stand above each other
            step = max(DIM_STEP if depth <= DIM_LANES else DIM_STEP_TIGHT, h * 2.0) if hor or not asme else widest + 4
            if not hor and asme:
                first = max(first, widest / 2 + 4)
            lanes, axes = [], set()
            if asme and not hor:                         # level numbers are wide: they step aside for an axis that reaches them
                near = edge + out * (off + first - widest / 2 - 1.5)
                axes = {p.y1 for p in self.prims if isinstance(p, Line) and p.layer in ("CENTER", "CUTTING") and abs(p.y1 - p.y2) < 1e-6
                        and (max(p.x1, p.x2) > near if out > 0 else min(p.x1, p.x2) < near)}
            placed = []                                  # (lane, low, high) of the dimensions that have their place
            for n, d in enumerate(reqs):
                a, b = min(d["a"], d["b"]), max(d["a"], d["b"])
                ea, eb = (d["ea"], d["eb"]) if d["a"] <= d["b"] else (d["eb"], d["ea"])
                base_low = d["origin"] < 0 if d["a"] <= d["b"] else d["origin"] > 0
                L = b - a
                run = h if (not hor and asme) else text_width(d["t"], h)
                inside = run + 2 * ARROW + 1.5 <= L
                arrows_in = L >= 2 * ARROW + 0.8
                tail = 0 if arrows_in else ARROW + 2
                through = axes | {v for q in reqs[n + 1:] for v in (q["a"], q["b"])}      # extension lines of the longer ones
                k, c, (lo, hi), inside = self._lane(lanes, a, b, run, tail, inside, base_low, d["t"], hor,
                                                    lambda k: edge + out * (off + first + k * step), put, through, placed)
                low = c < a
                placed.append((k, a, b))
                while len(lanes) <= k:
                    lanes.append([])
                lanes[k].append((lo, hi))
                y = edge + out * (off + first + k * step)
                for v, e in ((a, ea), (b, eb)):
                    st = min(self._foot(v, e, hor) * out, edge * out) * out + out * EXT_GAP
                    if (y - st) * out > 0:
                        self.add_line(*put(v, st), *put(v, y + out * EXT_PAST))
                up = math.pi / 2
                dplus, dminus = (0, math.pi) if hor else (up, -up)
                self.dimlines.append((put(a, y), put(b, y)))
                split = asme and inside                      # ASME breaks the line for the number
                if split:
                    half = run / 2 + 1
                    self.add_line(*put(a, y), *put(c - half, y))
                    self.add_line(*put(c + half, y), *put(b, y))
                else:
                    self.add_line(*put(a, y), *put(b, y))
                if arrows_in:
                    self.prims += [arrow(*put(a, y), dminus), arrow(*put(b, y), dplus)]
                else:
                    self.prims += [arrow(*put(a, y), dplus), arrow(*put(b, y), dminus)]
                    self.add_line(*put(a - tail, y), *put(a, y))
                    self.add_line(*put(b, y), *put(b + tail, y))
                if not inside and not asme:
                    self.add_line(*put(c - run / 2 - 1 if low else b + tail, y), *put(a - tail if low else c + run / 2 + 1, y))
                elif not inside:                         # a number that has stepped over another line stays tied to its arrow
                    p, q = (c + run / 2 + 1, a - tail) if low else (b + tail, c - run / 2 - 1)
                    if q - p > 0.5:
                        self.add_line(*put(p, y), *put(q, y))
                g = 0.9
                if hor:
                    self.add_text(c, y - h / 2 if asme else y + g, d["t"])
                elif asme:
                    self.add_text(y, c - h / 2, d["t"])
                else:
                    self.add_text(y - g, c, d["t"], rot=90)
                if d["datum"]:
                    # Aligned with a diameter dimension, the symbol means the axis of that diameter.
                    lo_, hi_ = put(-1, 0), put(1, 0)
                    self.datum_req.insert(0, (d["datum"], [(put(a, y), lo_), (put(b, y), hi_)], None, tail))
                self._record(d["axis"], d["value"], d["t"], "linear")
                self.dims_out[-1] |= dict(at=(round(a, 1), round(b, 1)), span=d["span"])
            off += first + (len(lanes) - 1) * step + 2
            self.lanes_used[side] = len(lanes)
        self.reach[side] = off

    def _lane(self, lanes, a, b, run, tail, inside, base_low, text, hor, at, put, through=(), placed=()):
        """First free lane for a dimension. Returns the lane, the centre of the number, the span that is now taken, and whether
        the number stands between the arrows.

        The number keeps clear of the extension lines that pass `through` the lane, those of dimensions `placed` further out
        included: it slides along its own line, or stands outside the arrows."""
        h, asme = self.h, self.opts.standard == "ASME"
        between = []
        if inside:
            slack = max(0.0, (b - a - run) / 2 - ARROW - 0.7)
            between = [(a + b) / 2 + sg * slack * q / 6 for q in range(7) for sg in ((1, -1) if q else (1,))]
            between += [(a + b) / 2 + sg * (slack + 0.6) for sg in (1, -1)]                  # close to an arrow, when that clears a line
        ends = (a - tail - 1 - run / 2, -1), (b + tail + 1 + run / 2, 1)
        beyond = [c + sg * q for q in (0, 3, 6, 9) for c, sg in (ends if base_low else ends[::-1])]
        beyond += [e + sg * (run / 2 + 0.7) for c, sg in ends for e in through if 0 < sg * (e - c) + run / 2 + 0.7 < 18]      # just past them
        for k in range(len(lanes) + 4):
            lines = {*through, *(v for q, lo, hi in placed if q > k for v in (lo, hi))}
            cuts = lambda c: sum(c - run / 2 - 0.5 < e < c + run / 2 + 0.5 for e in lines)
            spots = [(cuts(c), i, c, True) for i, c in enumerate(between)]
            if not inside or min(spots)[0]:
                spots += [(cuts(c), 100 + i, c, False) for i, c in enumerate(beyond)]
            spots.sort()
            for _, _, c, inside_ in spots:
                lo, hi = a, b                            # two sizes in a row share their extension line
                if not inside_:
                    lo, hi = (c - run / 2 - 1.5, b + tail) if c < a else (a - tail, c + run / 2 + 1.5)
                if k < len(lanes) and not all(hi <= p + 1e-3 or lo >= q - 1e-3 for p, q in lanes[k]):
                    continue
                y = at(k)
                if asme:
                    w = text_width(text, h) if not hor else h
                    p, q = put(c - run / 2, y - w / 2), put(c + run / 2, y + w / 2)
                else:
                    p, q = (put(c - run / 2, y), put(c + run / 2, y + h + 1)) if hor else (put(c - run / 2, y - h - 1), put(c + run / 2, y))
                box = (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
                if k < len(lanes) + 3 and any(rects_hit(box, t, 1.0) for t in self.texts):
                    continue
                return k, c, (lo, hi), inside_
        return len(lanes) + 3, spots[0][2], (a, b), spots[0][3]

    # ------------------------------------------- sloping features: aligned and angular dimensions
    def aligned(self, p, q, value, prefix=""):
        """The distance between two points of the view, along the line that joins them."""
        self.slants.append((self.P(p), self.P(q), f"{prefix}{fmt(value, self.opts)}", value))

    def angle(self, options, value):
        """Angle between a sloping edge and the direction it leans away from. options: [(corner, degrees of the edge, degrees of
        the other leg)]; the place that is freest is taken."""
        self.angles.append(([(self.P(c), a, b) for c, a, b in options], value))

    def _clash(self, box, segs, S):
        """Cost of a text box and some lines at this place: texts, drawn lines and dimension lines that they would meet."""
        pad = np.array([(box[0] - .5, box[1] - .5, box[2] + .5, box[3] + .5)])
        A, B = np.array([s[0] for s in segs], float), np.array([s[1] for s in segs], float)
        c = 80 * sum(rects_hit(box, t, 1.0) for t in self.texts) + 30 * int(_hits(S[:, :2], S[:, 2:], pad).sum())
        c += 50 * sum(seg_hit_rect(a, b, t) for a, b in segs for t in self.texts)
        return c + 4 * int(_crosses(A, B, S).sum())

    def _finish_slants(self):
        h = self.h
        for p, q, t, value in self.slants:
            L = math.dist(p, q)
            if L < 1e-6:
                continue
            ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
            run, best, S = text_width(t, h), None, chords(self.prims, ("VISIBLE", "DIM", "HATCH"))
            inside, arrows_in = run + 2 * ARROW + 0.8 <= L, L >= 2 * ARROW + 0.8
            rot = math.degrees(math.atan2(uy, ux))
            rot = (rot + 90) % 180 - 90                    # read from below or from the right
            rot = 90.0 if rot <= -89.9 else rot
            vx, vy = -math.sin(math.radians(rot)), math.cos(math.radians(rot))      # from the foot of the text to its head
            for sg in (1, -1):
                nx, ny = -uy * sg, ux * sg
                for off in (DIM_FIRST, 14, 18, 24, 30, 37, 45):
                    a, b = (p[0] + nx * off, p[1] + ny * off), (q[0] + nx * off, q[1] + ny * off)
                    tail = 0 if arrows_in else ARROW + 2
                    for end in ((0,) if inside else (1, -1)):
                        reach = L / 2 + tail + 1 + run / 2 if end else 0
                        m = ((a[0] + b[0]) / 2 + ux * end * reach, (a[1] + b[1]) / 2 + uy * end * reach)
                        text = Text(m[0] + vx * .9, m[1] + vy * .9, t, h, "middle", rot, "dim")
                        far = reach + run / 2 + 1 if end else L / 2
                        c0, c1 = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                        lo, hi = -(far if end < 0 else L / 2 + tail), (far if end > 0 else L / 2 + tail)
                        line = ((c0 + ux * lo, c1 + uy * lo), (c0 + ux * hi, c1 + uy * hi))
                        ext = [((e[0] + nx * EXT_GAP, e[1] + ny * EXT_GAP), (e[0] + nx * (off + EXT_PAST), e[1] + ny * (off + EXT_PAST))) for e in (p, q)]
                        c = off * 0.5 + self._clash(bounds([text]), [line, *ext], S)
                        if best is None or c < best[0]:
                            best = (c, a, b, text, line, ext)
            _, a, b, text, line, ext = best
            for s in [line, *ext]:
                self.add_line(*s[0], *s[1])
            ang = math.atan2(uy, ux) + (0 if arrows_in else math.pi)
            self.prims += [arrow(*a, ang + math.pi), arrow(*b, ang), text]
            self.texts.append(bounds([text]))
            self.dimlines.append((a, b))
            self._record("aligned", value, t, "aligned")

    def _finish_angles(self):
        h = self.h
        for options, value in self.angles:
            t, best, S = f"{fmt(value, SimpleNamespace(units='mm', decimals=2))}°", None, chords(self.prims, ("VISIBLE", "DIM", "HATCH"))
            w = text_width(t, h)
            for (x, y), a, b in options:
                turn = (b - a + 180) % 360 - 180           # the short way from the edge to the other leg
                at = lambda deg, r: (x + r * math.cos(math.radians(deg)), y + r * math.sin(math.radians(deg)))
                for r in (14, 18, 23, 29, 36, 44):
                    arc = math.radians(abs(turn)) * r
                    wide = arc >= 2 * ARROW + 1
                    over = 0 if wide else math.degrees((ARROW + 3) / r)
                    mid = a + turn / 2
                    spots = [(at(mid, r + 1.2 + (w * abs(math.cos(math.radians(mid))) + h * abs(math.sin(math.radians(mid)))) / 2), 0)] if wide else []
                    for sg, end in ((-1, a), (1, b)):      # no room between the legs: beside the arrow on either side
                        e = end + math.copysign(1, turn) * sg * over
                        spots.append((at(e + math.copysign(1, turn) * sg * math.degrees((max(w, h) / 2 + 1.5) / r), r), sg))
                    legs = [(at(d, 0.8), at(d, r + EXT_PAST)) for d in (a, b)]
                    for (cx, cy), sg in spots:
                        box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                        n = max(3, int((abs(turn) + 2 * over) / 6))
                        s0, s1 = a - math.copysign(over, turn), b + math.copysign(over, turn)
                        s1 = s0 + turn + 2 * math.copysign(over, turn) if over else a + turn
                        ring = [at(s0 + (s1 - s0) * i / n, r) for i in range(n + 1)]
                        c = r * 0.3 + (3 if sg else 0) + self._clash(box, [*zip(ring, ring[1:]), legs[1]], S)
                        if best is None or c < best[0]:
                            best = (c, (x, y), a, a + turn, r, over, s0, s1, box, legs)
            _, (x, y), a, b, r, over, s0, s1, box, legs = best
            for leg in legs:                               # along the edge itself nothing shows, past its end it is the extension
                self.add_line(*leg[0], *leg[1])
            self.prims.append(Arc(x, y, r, min(s0, s1), max(s0, s1), "DIM"))
            sg = math.copysign(1, b - a) * (-1 if over else 1)
            for deg, way in ((a, -sg), (b, sg)):
                e, lean = math.radians(deg), math.degrees(ARROW / 2 / r) * -way      # the arrow lies on the arc, not on its tangent
                self.prims.append(arrow(x + r * math.cos(e), y + r * math.sin(e), math.radians(deg + 90 * way + lean)))
            self.add_text((box[0] + box[2]) / 2, box[1], t)
            self._record("°", value, t, "angle")

    # -------------------------------------------------------------- datums
    def _datum_symbol(self, p, d, letter, stem=2.5, test=False):
        """Filled triangle on the surface, stem and boxed letter (ISO 5459 / ASME Y14.5)."""
        (x, y), (dx, dy) = p, d
        t, w, b = 2.4, 1.4, self.h * 1.75
        reach = b / 2 / max(abs(dx), abs(dy))              # from the frame to its centre, also on a slant
        tri = Poly([(x - dy * w, y + dx * w), (x + dy * w, y - dx * w), (x + dx * t, y + dy * t)], "DIM", True, "#000000")
        q = (x + dx * (t + stem), y + dy * (t + stem))
        cx, cy = q[0] + dx * reach, q[1] + dy * reach
        box = (cx - b / 2, cy - b / 2, cx + b / 2, cy + b / 2)
        if test:
            return box, ((x + dx * 0.3, y + dy * 0.3), q)
        self.prims += [tri, Poly([(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])], "DIM", True)]
        self.add_line(x + dx * t, y + dy * t, *q)
        self.add_text(cx, cy - self.h / 2, letter, role="datum")
        self.texts[-1] = box
        self.datums.append(letter)

    def _tight(self, p, d):
        """Would the triangle of a datum symbol stand right beside a number?"""
        (x, y), (dx, dy) = p, d
        xs, ys = (x - dy * 1.4, x + dy * 1.4, x + dx * 2.4), (y + dx * 1.4, y - dx * 1.4, y + dy * 2.4)
        return any(rects_hit((min(xs), min(ys), max(xs), max(ys)), t, 0.8) for t in self.texts)

    def datum(self, letter, p, q, normal):
        """Attach a datum symbol to the edge pq (model view coordinates); `normal` points out of the part."""
        self.datum_req.append((letter, self.P(p), self.P(q), normal))

    def datum_round(self, letter, points):
        """Attach a datum symbol to the outline of a hole or boss. points: [(rim point, direction)] in model units."""
        self.datum_req.append((letter, [(self.P(p), d) for p, d in points], "rim", None))

    def _finish_datums(self):
        for letter, p, q, n in self.datum_req:
            best = None
            if q == "rim":
                S = chords(self.prims, ("VISIBLE", "DIM"))
                for e, d in p:
                    for stem in (2.5, 5, 8, 12, 17, 23, 30):
                        box, seg = self._datum_symbol(e, d, letter, stem, test=True)
                        pad = np.array([(box[0] - .8, box[1] - .8, box[2] + .8, box[3] + .8)])
                        c = stem + 80 * sum(rects_hit(box, t, 0.6) for t in self.texts) + 25 * int(_hits(S[:, :2], S[:, 2:], pad).sum()) \
                            + 40 * sum(seg_hit_rect(*seg, t) for t in self.texts) \
                            + 3 * int(_crosses(np.array([seg[0]]), np.array([seg[1]]), S).sum()) + (0 if 0 in (round(d[0], 3), round(d[1], 3)) else 2)
                        if best is None or c < best[0]:
                            best = (c, e, d, stem)
                if best and best[0] < 60:
                    self._datum_symbol(best[1], best[2], letter, best[3])
                else:
                    self.dropped.append(f"datum {letter}")
                continue
            if q is None:                                  # on a diameter dimension: in line with its arrows
                for i, (e, d) in enumerate(p):
                    for stem in (2.5, 5, 8, 12, 17, 23, 30):
                        box, seg = self._datum_symbol(e, d, letter, stem + n, test=True)
                        pad = (box[0] - .8, box[1] - .8, box[2] + .8, box[3] + .8)
                        c = stem + 3 * i + 80 * sum(rects_hit(box, t, 0.6) for t in self.texts) \
                            + 25 * sum(seg_hit_rect(a, b, pad) for a, b in self.lines) \
                            + 40 * sum(seg_hit_rect(*seg, t) for t in self.texts) + 6 * sum(segs_cross(*seg, a, b) for a, b in self.lines)
                        if best is None or c < best[0]:
                            best = (c, e, d, stem + n)
                self._datum_symbol(best[1], best[2], letter, best[3])
                continue
            L = math.dist(p, q)
            ux, uy = ((q[0] - p[0]) / L, (q[1] - p[1]) / L) if L > 1e-6 else (0, 0)
            cands = [(p[0] + ux * L * t, p[1] + uy * L * t, n, abs(t - 0.3) * 4, None) for t in (.5, .3, .7, .2, .8, .12, .88, .05, .95)]
            for k in (5, 9, 14, 20, 28, 36):               # or on an extension of the edge
                for sg, (ox, oy) in ((-1, p), (1, q)):
                    x, y = ox + sg * ux * k, oy + sg * uy * k
                    for m in (n, (-n[0], -n[1])):
                        cands.append((x, y, m, 6 + k / 3, (ox + sg * ux * .8, oy + sg * uy * .8, x + sg * ux * 2, y + sg * uy * 2)))
            for x, y, m, cost, ext in cands:
                cost += 6 * self._tight((x, y), m)
                for stem in (2.0, 5.0, 9.0, 14.0, 20.0):
                    box, seg = self._datum_symbol((x, y), m, letter, stem, test=True)
                    if any(rects_hit(box, t, 0.6) for t in self.texts):
                        continue
                    c = cost + stem * 0.8
                    if rects_hit(box, self.body, 0.6):
                        c += 60
                    pad = (box[0] - .8, box[1] - .8, box[2] + .8, box[3] + .8)
                    c += 25 * sum(seg_hit_rect(a, b, pad) for a, b in self.lines)
                    c += 8 * sum(segs_cross(*seg, a, b) for a, b in self.lines)
                    c += 40 * sum(seg_hit_rect(*seg, t) for t in self.texts)
                    if ext:
                        c += 40 * sum(seg_hit_rect(ext[:2], ext[2:], t) for t in self.texts)
                    if best is None or c < best[0]:
                        best = (c, x, y, m, stem, ext)
            if best and best[0] < 60:
                _, x, y, m, stem, ext = best
                if ext:
                    self.add_line(*ext)
                self._datum_symbol((x, y), m, letter, stem)
            else:
                self.dropped.append(f"datum {letter}")

    # ------------------------------------------------------------ callouts
    def callout(self, targets, lines, covers=(), kind="note", balloon=None, datum=None):
        """Leader note. targets: [(centre, radius)] in model units; the best-placed one is used. A target may carry a third
        item: the direction in which the open side lies, so that the leader does not come through the material.
        datum: letter of a datum symbol that stands on the shoulder of the leader."""
        self.calls.append(dict(t=targets, lines=lines, covers=covers, kind=kind, balloon=balloon, datum=datum))

    def _drawn(self, p, r):
        """At which degrees this view draws the circle around p. None: all round, or it is no circle of the part."""
        hit = np.zeros(360, bool)
        for c in self.proj.visible:
            if c.kind == "arc" and math.dist(c.c, p) < 0.02 and abs(c.r - r) < 0.03:
                a, b = c.a0, c.a1
            elif c.kind == "poly" and all(abs(math.dist(q, p) - r) < 0.03 for q in c.pts):
                t = np.degrees(np.unwrap([math.atan2(q[1] - p[1], q[0] - p[0]) for q in c.pts]))
                a, b = t.min(), t.max()
            else:
                continue
            hit[np.arange(math.ceil(a), math.floor(b) + 1) % 360] = True
        if not hit.any() or hit.all():
            return None
        inner = np.all([np.roll(hit, k) for k in range(-3, 4)], axis=0)      # not at the very end of an arc
        return inner if inner.any() else hit

    def _finish_callouts(self):
        h = self.h
        geo = np.array([(p.x1, p.y1, p.x2, p.y2) for p in self.prims if isinstance(p, Line) and p.layer == "VISIBLE"][:400],
                       float).reshape(-1, 4)
        x0, y0, x1, y1 = self.body
        # Targets nearest the outline go first: they have the fewest alternatives.
        def slack(c):
            return min(min(p[0] * self.s - x0, x1 - p[0] * self.s, p[1] * self.s - y0, y1 - p[1] * self.s) for p, *_ in c["t"])
        for c in sorted(self.calls, key=slack):
            if c["balloon"] is not None:
                R = h * 1.35
                w = hh = 2 * R
            elif c["kind"] == "flag":
                w, hh = (k * h for k in FLAG)
            else:
                w = max(text_width(t, h) for t in c["lines"])
                hh = len(c["lines"]) * h * 1.5 - h * 0.5
            cands, spare = [], []
            for p, r, *open_ in c["t"][:8]:
                px, py = self.P(p)
                drawn = self._drawn(p, r) if r else None
                r *= self.s
                for ring in (5, 9, 13, 18, 24, 31, 39, 48, 60, 75):
                    X0, Y0, X1, Y1 = x0 - ring, y0 - ring, x1 + ring, y1 + ring
                    nx, ny = max(6, int((X1 - X0) / 7)), max(6, int((Y1 - Y0) / 6))
                    ring_pts = [(X0 + (X1 - X0) * i / nx, Y, v) for i in range(nx + 1) for Y, v in ((Y0, -1), (Y1, 1))]
                    ring_pts += [(X, Y0 + (Y1 - Y0) * i / ny, 0) for i in range(ny + 1) for X in (X0, X1)]
                    for t in (30, 45, 60, 75):               # the angles a drafter would choose
                        ct, st = math.cos(math.radians(t)), math.sin(math.radians(t))
                        for qx, qy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                            kx, ky = ((X1 if qx > 0 else X0) - px) / (qx * ct), ((Y1 if qy > 0 else Y0) - py) / (qy * st)
                            if min(kx, ky) > 0:
                                ring_pts.append((px + qx * ct * min(kx, ky), py + qy * st * min(kx, ky), qy if ky < kx else 0))
                    for gx, gy, v in ring_pts:
                        for sg in ((1, -1) if v else ((1,) if gx > px else (-1,))):
                            sh = 0 if c["balloon"] is not None else 3 * sg
                            if c["balloon"] is not None:
                                box = (gx - R, gy - R, gx + R, gy + R)
                            elif c["kind"] == "flag":
                                bx = gx + sh if sg > 0 else gx + sh - w
                                box = (bx, gy - hh / 2, bx + w, gy + hh / 2)
                            else:
                                bx = gx + sh + sg * 0.8 if sg > 0 else gx + sh - 0.8 - w
                                box = (bx, gy + h / 2 - hh, bx + w, gy + h / 2)
                                if c["datum"]:           # room for the symbol above the shoulder
                                    sx, b = gx + sh / 2, h * 1.75
                                    box = (min(box[0], sx - b / 2), box[1], max(box[2], sx + b / 2), gy + 2.4 + DATUM_STEM + b)
                            d = math.hypot(gx - px, gy - py)
                            cost = d + ring * 0.5
                            ang = abs(math.degrees(math.atan2(gy - py, gx - px))) % 90
                            if min(ang, 90 - ang) < 8:
                                cost += 12
                            if open_ and (gx - px) * open_[0][0] + (gy - py) * open_[0][1] < 0.2 * d * math.hypot(*open_[0]):
                                cost += 25
                            meets = drawn is None or drawn[round(math.degrees(math.atan2(gy - py, gx - px))) % 360]
                            (cands if meets else spare).append((cost, gx, gy, sh, box, px, py, r, d))
            if self.proj.hatches and any(len(t) > 2 for t in c["t"]):
                cands, spare = self._through_air(cands), self._through_air(spare)
            for part in (cands, spare):                  # the arrow has to meet a line that is drawn, if there is any room for that
                part.sort(key=lambda t: t[0])
            best = self._best_leader(cands, geo) or spare and self._best_leader(spare, geo) or None
            if best is None:
                self.dropped.append(("flag note " if c["kind"] == "flag" else "") + " ".join(c["lines"]) if c["lines"] else f"balloon {c['balloon']}")
                if c["datum"]:
                    self.dropped.append(f"datum {c['datum']}")
                continue
            _, tip, g, sh, box, r = best
            if c["balloon"] is not None:
                a = math.atan2(tip[1] - g[1], tip[0] - g[0])
                e = (g[0] + R * math.cos(a), g[1] + R * math.sin(a))
                self.add_line(*e, *tip)
                self.prims.append(Arc(*tip, 0.6, layer="DIM", fill="#000000"))      # dot: leader ends on a surface
                self.prims.append(Arc(*g, R, layer="DIM", fill="#ffffff"))
                self.add_text(g[0], g[1] - h / 2, str(c["balloon"]), role="balloon")
                self.texts[-1] = box
                self.balloons.append(c["balloon"])
            else:
                self.add_line(*tip, *g)
                self.add_line(*g, g[0] + sh + (math.copysign(w / 4, sh) if c["kind"] == "flag" else 0), g[1])
                if c["kind"] != "detail":
                    self.prims.append(arrow(*tip, math.atan2(tip[1] - g[1], tip[0] - g[0])))
                if c["kind"] == "flag":                  # number of a note in a triangle
                    self.prims += flag_symbol(box[0], box[1], c["lines"][0], h)
                    self.texts.append(box)
                    c["lines"] = []
                for i, t in enumerate(c["lines"]):
                    self.add_text(g[0] + sh + (0.8 if sh > 0 else -0.8), g[1] - h / 2 - i * h * 1.5, t, "start" if sh > 0 else "end")
                if c["datum"]:
                    self._datum_symbol((g[0] + sh / 2, g[1]), (0, 1), c["datum"], DATUM_STEM)
            self.leaders.append((tip, g, c["kind"]))
            for ax, v in c["covers"]:
                self._record(ax, v, " ".join(c["lines"]), "callout")

    def _through_air(self, cands):
        """A leader to a surface inside a section comes through the opening, not through the material, when there is room for it."""
        if not cands:
            return cands
        cut = shapely.union_all([scale(pg, self.s, self.s, origin=(0, 0)) for _, pg in self.proj.hatches])
        inside = shapely.length(shapely.intersection(shapely.linestrings([[(c[5], c[6]), (c[1], c[2])] for c in cands]), cut))
        return [(c[0] + (25 if n > 1 else 0), *c[1:]) for c, n in zip(cands, inside)]

    def _best_leader(self, cands, geo):
        """Cheapest candidate that touches no text and no dimension line. Returns (cost, tip, elbow, shoulder, box, r)."""
        T = np.array(self.texts, float).reshape(-1, 4)
        Ls = np.array([(*a, *b) for a, b in self.lines], float).reshape(-1, 4)
        Ld = np.array([(*a, *b) for a, b, _ in self.leaders], float).reshape(-1, 4)
        Lm = np.array([(*a, *b) for a, b in self.dimlines], float).reshape(-1, 4)
        best = None
        for i in range(0, len(cands), 200):
            part = cands[i:i + 200]
            if best and part[0][0] >= best[0]:
                break
            cost = np.array([c[0] for c in part])
            G = np.array([c[1:3] for c in part], float)
            E = G + np.array([[c[3], 0.0] for c in part])                    # end of the shoulder
            box = np.array([c[4] for c in part], float)
            ctr = np.array([c[5:7] for c in part], float)
            r, d = np.array([c[7] for c in part], float), np.array([c[8] for c in part], float)
            tip = ctr + (G - ctr) / np.maximum(d, 1e-9)[:, None] * r[:, None]
            G1 = G + (G - tip) / np.maximum(d - r, 1e-9)[:, None] * 0.3       # an elbow that touches a line counts as crossing it
            across = lambda S: _crosses(tip, G1, S).sum(1) + _crosses(G, E, S).sum(1)
            ok = d >= r + 2
            hit = lambda B, R, pad: ((B[:, None, 0] < R[None, :, 2] + pad) & (R[None, :, 0] < B[:, None, 2] + pad)
                                     & (B[:, None, 1] < R[None, :, 3] + pad) & (R[None, :, 1] < B[:, None, 3] + pad)).any(1)
            ok &= ~hit(box, np.array([self.body]), 1.0)
            if len(T):                                   # side by side, two notes would read as one
                ok &= ~hit(box, T + np.array([-3.0, 0, 3.0, 0]), 1.2)
                ok &= ~_hits(tip, G, T).any(1)
            if len(Ls):
                pad = box + np.array([-.6, -.6, .6, .6])
                ok &= ~_hits(Ls[:, :2], Ls[:, 2:], pad).any(0)
                cost = cost + 10 * across(Ls)
            if self.rings:                               # text stays off the circle of a detail, a leader may cross it
                Lr = np.array(self.rings, float)
                ok &= ~_hits(Lr[:, :2], Lr[:, 2:], box + np.array([-.6, -.6, .6, .6])).any(0)
            if self.marks:                               # a leader that meets such an arrow reads as part of it
                K = np.array(self.marks, float)
                ok &= ~(_hits(tip, G, K) | _hits(G, E, K)).any(1)
            if len(Lm):                                  # text close to a dimension line would read as its number
                ok &= ~_hits(Lm[:, :2], Lm[:, 2:], box + np.array([-1.8, -1.8, 1.8, 1.8])).any(0)
                cost = cost + 14 * across(Lm)
            if len(Ld):
                ok &= ~_hits(Ld[:, :2], Ld[:, 2:], box).any(0)
                ok &= (np.hypot(G[:, None, 0] - Ld[None, :, 2], G[:, None, 1] - Ld[None, :, 3]) > 5).all(1)      # no shared elbow
                cost = cost + 60 * across(Ld)
            if len(geo):
                cost = cost + 2 * _crosses(tip, G, geo).sum(1)
            cost = np.where(ok, cost, np.inf)
            j = int(np.argmin(cost))
            if np.isfinite(cost[j]) and (best is None or cost[j] < best[0]):
                best = (float(cost[j]), tuple(tip[j]), tuple(G[j]), part[j][3], tuple(box[j]), float(r[j]))
        return best

    # -------------------------------------------------------------- finish
    def _join_axes(self):
        """Centre lines on one line become one line: dashes of two lines on top of each other cannot be read."""
        rows, rest = {}, []
        for p in self.prims:
            up = isinstance(p, Line) and p.layer in ("CENTER", "CUTTING") and (abs(p.x1 - p.x2) < 1e-6, abs(p.y1 - p.y2) < 1e-6)
            if not up or up[0] == up[1]:
                rest.append(p)
                continue
            at, lo, hi = (p.x1, *sorted((p.y1, p.y2))) if up[0] else (p.y1, *sorted((p.x1, p.x2)))
            rows.setdefault((up[0], round(at, 1)), []).append((lo, hi, at, p.layer))
        for (up, _), q in rows.items():
            out = []
            for lo, hi, at, layer in sorted(q):
                if out and lo <= out[-1][1] + 1.0:
                    out[-1] = (out[-1][0], max(out[-1][1], hi), out[-1][2], "CUTTING" if "CUTTING" in (layer, out[-1][3]) else layer)
                else:
                    out.append((lo, hi, at, layer))
            rest += [Line(at, lo, at, hi, layer) if up else Line(lo, at, hi, at, layer) for lo, hi, at, layer in out]
        for p in rest:
            if isinstance(p, Line) and p.layer in ("CENTER", "CUTTING"):
                p.dash = chain(math.hypot(p.x2 - p.x1, p.y2 - p.y1))
        self.prims = rest

    def finish(self):
        self._join_axes()
        for side in ("bottom", "top", "left", "right"):
            self._finish_side(side)
        self._finish_axes()
        self._finish_slants()
        self._finish_angles()
        self._finish_tags()
        self._finish_datums()
        self._finish_callouts()
        self.bbox = b = bounds(self.prims)
        if self.label:
            hh = self.h * 1.3
            cx = (self.body[0] + self.body[2]) / 2
            for i, t in enumerate(self.label.split("\n")):
                n = self.label.count("\n")
                y = b[1] - 3 - hh - i * hh * 1.5 if self.opts.standard == "ASME" else b[3] + 3 + (n - i) * hh * 1.5
                self.add_text(cx, y, t, h=hh, role="label")
            self.bbox = bounds(self.prims)
        return self
