"""Portions of a part that stand at an angle, such as an inclined plate with holes in it.

No principal view shows them in true size: circles turn into ellipses and lengths are foreshortened. So they get an auxiliary
view, square to their face. The solid is turned until that face looks at the reader. Then the usual feature recognition and
dimensioning work on it. The view it is seen from edge-on (the parent) gets the angle, the thickness and the arrow of the view.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import replace

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .features import analyse, others, r3
from .loader import bbox
from .projection import FRAMES, clip, cut_faces, transform

MAX_VIEWS = 2


def line_ends(ax, f):
    """The two ends of a plane that is seen edge-on along `ax`, as 3D points."""
    u, v = others(ax)
    down = f.n[u] * f.n[v] > 0
    out = []
    for end in (0, 1):
        p = [0.0] * 3
        p[ax] = (f.box[ax] + f.box[ax + 3]) / 2
        p[u], p[v] = f.box[u + 3 * end], f.box[v + 3 * ((1 - end) if down else end)]
        out.append(tuple(p))
    return out


class Tilt:
    """One inclined portion, in a frame of its own: Z towards the reader, X and Y in its face."""

    turned, removed, tilts, over, sections, datum_round, axis_datum = None, [], [], {}, {}, {}, None        # what Dims asks a plan for

    def __init__(self, shape, F, p, n, opts):
        self.opts, self.p, self.n = opts, p, tuple(n)
        e = np.eye(3)[p]
        if p == 1:                                       # the upright axis stays upright
            u, self.pi = np.array((0.0, 1.0, 0.0)), 1
        else:
            u, self.pi = np.cross(n, e), 0
            u = u if (u[1], u[0]) > (1e-9, 0) or abs(u[1]) < 1e-9 and u[0] > 0 else -u
        r = np.cross(u, n)
        self.qi, self.r, self.u = 1 - self.pi, tuple(r), tuple(u)
        self.frame = (self.n, self.r, self.u)
        self.shape, self.seen = transform(shape, (0, 0, 0), self.r, self.n), ({}, {})
        G = analyse(self.shape, None, [f.area for f in F.faces])
        flat, exact = defaultdict(float), {}
        for f in G.planes(2):
            if f.n[2] > 0:
                flat[f.off] += f.area
                exact[f.off] = f.loc[2]
        self.ok, best = False, None
        for z, area in flat.items():
            pg = cut_faces(self.shape, 2, exact[z], FRAMES["front"])
            if pg is None:
                continue
            solid = unary_union([Polygon(q.exterior) for q in getattr(pg, "geoms", [pg])])
            near = solid.buffer(0.02)
            on = [h for h in G.holes if h.ax == 2 and near.contains(Point(h.c)) and h.lo - 0.02 <= z <= h.hi + 0.02]
            on += [s for s in G.slots if s.ax == 2 and near.contains(Point(s.c)) and s.lo - 0.02 <= z <= s.hi + 0.02]
            on += [m for m in G.bosses if m.ax == 2 and near.contains(Point(m.loc[0], m.loc[1])) and m.lo - 0.02 <= z <= m.hi + 0.02]
            if on and (best is None or area > best[0]):
                best = (area, z, solid, near)
        if not best:
            return
        self.ok, (_, self.z, self.solid, self.near) = True, best
        in_ = lambda x, y: self.near.contains(Point(x, y))
        size = [bbox(f.topo, optimal=True) for f in G.planes(2) if f.off == self.z and f.n[2] > 0 and self.near.contains(
            Point((f.box[0] + f.box[3]) / 2, (f.box[1] + f.box[4]) / 2))]
        x0, y0, x1, y1 = [f(b[k] for b in size) for k, f in ((0, min), (1, min), (3, max), (4, max))] if size else self.solid.bounds
        # So much of the part stands in front of the face.
        self.blocked = max([0.0] + [f.box[5] - self.z for f in G.faces if f.box[0] < x1 - 0.1 and f.box[3] > x0 + 0.1
                                    and f.box[1] < y1 - 0.1 and f.box[4] > y0 + 0.1])
        holes = [h for h in G.holes if h.ax == 2 and in_(*h.c)]
        slots = [s for s in G.slots if s.ax == 2 and in_(*s.c)]
        bosses = [m for m in G.bosses if m.ax == 2 and in_(m.loc[0], m.loc[1])]
        rounds = [q for q in G.rounds if q.ax == 2 and in_(*q.a_mid) and q.at <= self.z + 0.02]
        self.entries = sum(h.entry for h in holes if not h.thru or h.cbore or h.csk) + sum(s.entry for s in slots if not s.thru)
        back = defaultdict(float)
        for f in G.planes(2):
            if f.n[2] < 0 and f.off < self.z and in_((f.box[0] + f.box[3]) / 2, (f.box[1] + f.box[4]) / 2):
                back[f.off] += f.area
        self.back = max(back, key=back.get) if back and max(back.values()) > 0.15 * self.solid.area else None
        edge = [f for f in G.faces if f.kind == "plane" and f.ax in (0, 1) and f.box[2] < self.z - 0.02 and f.box[5] > self.z - 0.05
                and self.near.boundary.distance(Point((f.box[0] + f.box[3]) / 2, (f.box[1] + f.box[4]) / 2)) < 0.05]
        self.F = replace(G, box=(x0, y0, self.back if self.back is not None else self.z - 1, x1, y1, self.z),
                         size=(x1 - x0, y1 - y0, self.z - (self.back if self.back is not None else self.z - 1)),
                         faces=edge, holes=holes, slots=slots, bosses=bosses, rounds=rounds, chamfers=[], angled=[], cones=[], corners=[],
                         skew=[], cyclic=[], taken=set(), freeform=0.0, tiny=0)
        under = cut_faces(self.shape, 2, next(f.loc[2] for f in G.planes(2) if f.off == self.back), FRAMES["front"]) if self.back is not None else None
        self.whole = self.solid if under is None else unary_union([self.solid, under])
        # what of the part this view explains
        self.planes = {id(f) for ax, f in F.angled if ax == p and self._touches(ax, f)}
        self.cyls = {id(f) for f in F.skew if f.kind == "cyl" and abs(np.dot(f.axis, n)) > 1 - 1e-6 and self._has(f, holes, slots, bosses, rounds)}

    def map(self, P):
        """A point of the part in this frame."""
        return tuple(float(np.dot(P, k)) for k in (self.r, self.u, self.n))

    def world(self, x, y, z):
        return tuple(float(v) for v in np.array(self.r) * x + np.array(self.u) * y + np.array(self.n) * z)

    def _touches(self, ax, f):
        """Is this sloping plane one of the faces of the inclined portion: its front, its back or one of its ends?"""
        along = abs(float(np.dot(f.n, self.n)))
        if 1e-6 < along < 1 - 1e-6:
            return False
        a, b = (self.map(P) for P in line_ends(ax, f))
        lo, hi = self.F.box[2] - 0.05, self.z + 0.05
        return max(a[2], b[2]) > lo and min(a[2], b[2]) < hi and LineString([a[:2], (b[0] + 1e-6, b[1])]).intersects(self.whole.buffer(0.05))

    def _has(self, f, holes, slots, bosses, rounds):
        x, y, _ = self.map(f.loc)
        return any(math.dist(h.c, (x, y)) < 0.02 for h in holes) or any(math.dist(m.loc[:2], (x, y)) < 0.02 for m in bosses) or \
            any(math.dist(q.c, (x, y)) < 0.02 for q in rounds) or any(abs(math.dist(s.c, (x, y)) - s.cc / 2) < 0.02 for s in slots)

    def set_origin(self, parent_origin):
        """Zero for the dimensions of this view: the free end of the slope, and the middle or the datum of the part across it."""
        F, o = self.F, [0.0, 0.0, 0.0]
        x0, x1 = F.box[self.pi], F.box[self.pi + 3]
        at = lambda k: [h.c[k] for h in F.holes] + [s.c[k] for s in F.slots] + [m.loc[k] for m in F.bosses]
        mid, sign = (x0 + x1) / 2, (self.r if self.pi == 0 else self.u)[self.p]
        given = parent_origin[self.p] * sign
        c = sorted(at(self.pi))
        even = all(any(abs(a + b - 2 * mid) < 0.02 for b in c) for a in c)
        ends = [f.off for f in F.planes(self.pi)]
        o[self.pi] = r3(given if any(abs(given - q) < 0.02 for q in ends) or not even else mid)
        q0, q1 = F.box[self.qi], F.box[self.qi + 3]
        self.free = q1 if self._out(q1) <= self._out(q0) else q0
        flat = [f.off for f in F.planes(self.qi) if min(abs(f.off - q0), abs(f.off - q1)) < 0.02]
        big = max(F.holes, key=lambda h: h.d, default=None)
        o[self.qi] = r3(min(flat, key=lambda v: abs(v - self.free)) if flat else big.c[self.qi] if big else q0)
        self.origin = o

    def _out(self, q):
        """How far this end of the slope is from the outside of the whole part."""
        P = self.world(*((q, 0) if self.qi == 0 else (0, q)), self.z)
        return min(min(abs(P[k] - self.outer[k]), abs(P[k] - self.outer[k + 3])) for k in others(self.p))

    def corner(self, q, z):
        """End point of the slope at depth z, in the part."""
        m = (self.F.box[self.pi] + self.F.box[self.pi + 3]) / 2
        return self.world(*((q, m) if self.qi == 0 else (m, q)), z)

    def crop(self, pr):
        """Only the face itself is drawn. What lies behind it, also behind an opening, is in the other views."""
        area = self.solid.buffer(0.03, join_style=2)
        for h in self.F.holes:
            if h.thru:
                area = area.difference(Point(h.c).buffer(h.d / 2 * 0.99, 64))
        for s in self.F.slots:
            if s.thru:
                e = [math.cos(a) * s.cc / 2 for a in (0, math.pi)]
                ends = [(s.c[0] + d, s.c[1]) for d in e] if s.dir == 0 else [(s.c[0], s.c[1] + d) for d in e]
                area = area.difference(LineString(ends).buffer(s.w / 2 * 0.99, 64)) if s.dir in (0, 1) else area
        return clip(pr, area)


def find(shape, F, opts):
    """Inclined portions with holes, slots or bosses in them, the largest first."""
    ways = defaultdict(float)
    for f in F.skew:
        if f.kind != "cyl" or f.sweep < 1.5 or not f.axis:
            continue
        z = [k for k in range(3) if abs(f.axis[k]) < 1e-6]
        if len(z) != 1:                                  # at an angle in two views: that needs more than one auxiliary view
            continue
        d = np.array(f.axis) * (1 if next(v for v in f.axis if abs(v) > 1e-6) > 0 else -1)
        ways[(z[0], tuple(round(float(v), 6) + 0.0 for v in d))] += f.area
    out = []
    for (p, d), _ in sorted(ways.items(), key=lambda kv: -kv[1]):
        exact = next(np.array(f.axis) for f in F.skew if f.kind == "cyl" and abs(abs(np.dot(f.axis, d)) - 1) < 1e-5)
        both = [t for t in (Tilt(shape, F, p, sg * exact, opts) for sg in (1, -1)) if t.ok]
        if both and len(out) < MAX_VIEWS:                # from where nothing is in the way, blind holes open, and rather from above
            t = max(both, key=lambda t: (t.entries, -round(t.blocked, 1), t.n[1] > 0.2, t.solid.area))
            t.outer = F.box
            out.append(t)
    return out
