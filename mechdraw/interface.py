"""Where an assembly meets the outside: mounting holes that stay empty, and shaft ends that stick out."""
from __future__ import annotations

import math
from collections import defaultdict
from types import SimpleNamespace

import numpy as np

from . import raster
from .features import others, r3
from .projection import DIRS, FRAMES, project
from .view import fmt

HARDWARE = ("screw", "nut", "washer", "pin", "key", "rivet", "ring", "spring", "belt")


def _slot(s):
    """A slot that can take a screw, in the words of a hole."""
    return SimpleNamespace(ax=s.ax, c=s.c, d=s.w, long=s.cc + s.w, dir=s.dir, lo=s.lo, hi=s.hi, thru=s.thru, depth=s.hi - s.lo, entry=s.entry,
                           core=0, odd=False, cbore=None, csk=None, spec=lambda: ("slot", s.ax, round(s.w, 3), round(s.cc, 3), s.thru, s.dir))


class Interfaces:
    """Reads the survey of an `AsmSheets` in sheet coordinates: x right, y up, z towards the reader."""

    def __init__(self, sheets):
        self.a, self.inst, self.mesh = sheets, sheets.asm.instances, sheets._rough()

    def place(self, i, ax, c, lo, hi):
        """An axis of the part `i` on the sheet: (axis, centre, from, to, sign). None when it is oblique."""
        M = raster.matrix(i.trsf)
        v = self.a.rot @ M[:, ax]
        k = int(np.argmax(np.abs(v)))
        if abs(v[k]) < 0.9999:
            return None
        p, (u, w) = [0.0] * 3, others(ax)
        p[u], p[w] = c
        q = self.a.rot @ (M[:, :3] @ p + M[:, 3] - self.a.mid)
        sg = 1 if v[k] > 0 else -1
        return k, tuple(float(q[j]) for j in others(k)), *sorted((float(q[k] + sg * lo), float(q[k] + sg * hi))), sg

    def blocked(self, ax, c, r, lo, hi, skip=None, soft=()):
        """Does a part come closer than r to this stretch of the axis? `skip`: index of one part, `soft`: kinds that do not count."""
        u, w = others(ax)
        for k, b in enumerate(self.a.boxes):
            if k == skip or b[ax] > hi or b[ax + 3] < lo or not (b[u] - r < c[0] < b[u + 3] + r and b[w] - r < c[1] < b[w + 3] + r) \
                    or self.inst[k].part.category in soft:
                continue
            V, T = self.mesh[k]
            P = V[T]
            P = P[(P[:, :, ax].max(1) > lo) & (P[:, :, ax].min(1) < hi)][:, :, [u, w]] - np.array(c)
            if not len(P):
                continue
            Q = np.roll(P, -1, 1)
            D = Q - P
            t = np.clip(-(P * D).sum(2) / np.maximum((D * D).sum(2), 1e-12), 0, 1)
            near = np.linalg.norm(P + t[..., None] * D, axis=2).min(1) < r
            s = P[..., 0] * Q[..., 1] - P[..., 1] * Q[..., 0]
            if (near | (s > 0).all(1) | (s < 0).all(1)).any():
                return True
        return False

    def mounting(self, views):
        """The main group of equal holes or slots that stay empty, end on an outer face and can be seen in one of these views."""
        a, groups = self.a, defaultdict(dict)
        eps = 0.002 * max(a.dims())
        for k, i in enumerate(self.inst):
            if i.part.category in HARDWARE:
                continue
            for h in [*a.survey[i.part.id].holes, *(_slot(s) for s in a.survey[i.part.id].slots if s.dir >= 0)]:
                q = self.place(i, h.ax, h.c, h.lo, h.hi)
                if q is None or h.core or h.odd or h.d < 1.5:
                    continue
                ax, c, lo, hi, sg = q
                faces = {s for s, v in ((-1, lo), (1, hi)) if abs(v - a.box[ax + 3 * (s > 0)]) < eps}
                for v in views:
                    vx, vs = DIRS[v]
                    if vx != ax or not faces or (not h.thru and (h.entry * sg != vs or vs not in faces)):
                        continue
                    if self.blocked(ax, c, 0.35 * h.d, lo - 0.3 * h.d, hi + 0.3 * h.d, k):
                        continue
                    end = hi + eps if vs > 0 else lo - eps
                    if self.blocked(ax, c, 0.3 * h.d, *sorted((end, vs * 1e9))):
                        continue
                    run = None                           # half the size of a slot along x and y of the view
                    if hasattr(h, "dir"):
                        t = a.rot @ raster.matrix(i.trsf)[:, h.dir]
                        run = tuple(abs(float(np.dot(t, FRAMES[v][k]))) * (h.long - h.d) / 2 + h.d / 2 for k in (1, 2))
                    groups[(v, min(faces), h.spec()[1:], run and r3(run[0]))][(round(c[0], 2), round(c[1], 2))] = SimpleNamespace(
                        hole=h, c=c, at=end, near=h.entry * sg == vs, run=run)
        best = None
        for (v, face, *_), g in groups.items():
            hs, n = list(g.values()), len(g)
            U, W = ([q[j] for q in g] for j in (0, 1))
            pcd = None
            if not 2 <= n <= 12:
                continue
            if len(set(U)) > 2 or len(set(W)) > 2:
                m = (sum(U) / n, sum(W) / n)
                R = [math.dist(q, m) for q in g]
                t = sorted(math.atan2(q[1] - m[1], q[0] - m[0]) for q in g)
                if n > 2 and max(R) - min(R) < 0.05 and max(abs(y - x - 2 * math.pi / n) for x, y in zip(t, t[1:])) < 0.01:
                    pcd = (m, 2 * sum(R) / n)
                elif len(set(U)) > 3 or len(set(W)) > 3:
                    continue
            score = n * hs[0].hole.d ** 2 * (2 if DIRS[v][0] == 1 else 1)
            if best is None or score > best[0]:
                best = (score, SimpleNamespace(view=v, holes=hs, pcd=pcd, face=face))
        return best and best[1]

    def shafts(self):
        """Free shaft ends: [(axis, centre, tip, side, radius)]."""
        out = {}
        for k, i in enumerate(self.inst):
            s = self.a.survey[i.part.id]
            if not s.solid or i.part.category in HARDWARE:
                continue
            ax0, c0 = s.axis
            on = [m for m in s.bosses if m.ax == ax0 and math.dist([m.loc[j] for j in others(ax0)], c0) < 1e-2]
            for m in ({id(m): m for m in (min(on, key=lambda m: m.lo), max(on, key=lambda m: m.hi))}.values() if on else ()):
                q = self.place(i, ax0, c0, m.lo, m.hi)
                if q is None:
                    continue
                ax, c, lo, hi, _ = q
                for sg in {1 if hi > self.a.boxes[k][ax + 3] - m.r else 0, -1 if lo < self.a.boxes[k][ax] + m.r else 0} - {0}:
                    tip, L = (hi if sg > 0 else lo), min((hi - lo) / 2, 2 * m.r)
                    if L > 0.4 * m.r and not self.blocked(ax, c, 1.2 * m.r, *sorted((tip - sg * L, sg * 1e9)), k, ("key", "ring", "pin")):
                        out[(ax, round(c[0], 1), round(c[1], 1), sg)] = (ax, c, tip, sg, m.r)
        return list(out.values())


def hole_note(g, f):
    """Size of a group of mounting holes, in parentheses: the drawing of the part controls it."""
    q = g.holes[0]
    h = q.hole
    size = f"SLOT {f(h.d)} X {f(h.long)}" if q.run else f"Ø{f(h.d)}"
    L = [f"{len(g.holes)}X {size}" + (" THRU" if h.thru else f" ↧{f(h.depth)}")]
    if h.cbore and q.near:
        L.append(f"⌴ Ø{f(h.cbore[0])} ↧{f(h.cbore[1])}")
    if h.csk and q.near:
        L.append(f"⌵ Ø{f(h.csk[0])} X {h.csk[1]:g}°" + " BOTH ENDS" * h.csk_both)
    if g.pcd:
        L.append(f"EQ SP ON Ø{f(g.pcd[1])}")
    L[0] = "(" + L[0]
    L[-1] += ")"
    return L


def interface_dims(views, mount, shafts, box, opts):
    """Reference sizes that whoever installs the assembly needs: hole pattern, shaft diameter and height of the shaft."""
    f = lambda v: fmt(v, opts)
    third, busy = opts.projection == "third", set()
    if mount:
        view, fr, ax = views[mount.view], FRAMES[mount.view], DIRS[mount.view][0]
        q = mount.holes[0].hole
        R = max([q.d] + [t[0] for t in (q.cbore if mount.holes[0].near else None, q.csk) if t]) / 2
        run = mount.holes[0].run or (R, R)
        ends = [(k * (run[0] - R), k * (run[1] - R)) for k in ((-1, 1) if mount.holes[0].run else (0,))]
        P = []
        for h in mount.holes:
            p, (u, w) = [0.0] * 3, others(ax)
            p[ax], p[u], p[w] = h.at, *h.c
            P.append(project(p, fr))
            for x, y in ends:
                view.center_mark((P[-1][0] + x, P[-1][1] + y), R)
        view.callout([((p[0] + x, p[1] + y), R) for p in P for x, y in ends], hole_note(mount, f), [("Ø", round(q.d, 3))])
        if not mount.pcd:
            for i, side in ((0, "top" if third and mount.view == "top" else "bottom"), (1, "right" if mount.view != "front" else "left")):
                at = sorted({round(p[i], 2) for p in P})
                low = side in ("bottom", "left")
                e = [(min if low else max)(p[1 - i] for p in P if abs(p[i] - v) < 0.02) + (-run[1 - i] if low else run[1 - i]) for v in at]
                for k in range(1, len(at)):
                    view.dim(side, at[0], at[k], e[0], e[k], at[k] - at[0], axis=_axis(fr, i), ref=True)
    done = set()
    for ax, c, tip, sg, r in sorted(shafts, key=lambda s: (-s[4], -s[3])):
        v = "front" if ax == 0 else next((n for n in views if DIRS[n][0] == 0), None) if ax == 2 else None
        if v is None or (ax, round(r, 2)) in done or len(done) > 1:
            continue
        done.add((ax, round(r, 2)))
        view, fr = views[v], FRAMES[v]
        y = c[others(ax).index(1)]
        x = tip * (fr[1][ax])
        side = "right" if x > 0 else "left"
        view.dim(side, y - r, y + r, x, x, 2 * r, prefix="Ø", axis="Ø", ref=True)
        if mount and DIRS[mount.view][0] == 1 and mount.face < 0 and "y" not in busy:
            busy.add("y")                                # height of the shaft above the mounting face
            edge = view.body[2 if side == "right" else 0] / view.s
            view.dim(side, box[1], y, edge, x, y - box[1], axis="y", ref=True)


def _axis(fr, i):
    return "xyz"[max(range(3), key=lambda k: abs(fr[1 + i][k]))]
