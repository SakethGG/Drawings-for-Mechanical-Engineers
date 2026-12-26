"""Choose how a part sits on its sheet: the rotation from modelling axes to drawing axes."""
from __future__ import annotations

import itertools
import math
from collections import Counter

import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopoDS import TopoDS

from . import raster
from .features import analyse, others, read_faces, turned_axis
from .loader import explore
from .projection import transform


def _mat(x, z):
    x, z = np.array(x, float), np.array(z, float)
    return np.vstack([x, np.cross(z, x), z])


def _native_frame(faces):
    """Dominant face normals, for parts modelled at an angle to their own axes."""
    tot = sum(f.area for f in faces if f.kind == "plane") or 1
    if sum(f.area for f in faces if f.kind == "plane" and f.ax >= 0) / tot > 0.5:
        return None
    cand = [(f.area, np.array(f.n)) for f in faces if f.kind == "plane"]
    cand += [(f.area, np.array(f.axis)) for f in faces if f.kind == "cyl"]
    if not cand:
        return None
    acc = []
    for a, n in cand:
        for c in acc:
            if abs(abs(c[1] @ n) - 1) < 1e-4:
                c[0] += a
                break
        else:
            acc.append([a, n])
    acc.sort(key=lambda c: -c[0])
    z = acc[0][1]
    x = next((c[1] for c in acc[1:] if abs(c[1] @ z) < 1e-3), None)
    if x is None:
        t = np.array([1, 0, 0]) if abs(z[0]) < 0.9 else np.array([0, 1, 0])
        x = np.cross(t, z)
    x = x - (x @ z) * z
    return x / np.linalg.norm(x), z / np.linalg.norm(z)


AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


def _side_score(F):
    """How much of the detail faces the viewer, the top and the right in this orientation."""
    # What faces up or down counts little: a view from below costs nothing, a part on its head is hard to read.
    w = {2: 3.0, 1: 0.6, 0: 1.0}
    s = 0.0
    kinds = {(h.ax, h.entry if not h.thru or h.cbore or h.csk else 0, h.spec()): h for h in F.holes}       # equal holes count once
    for h in kinds.values():
        k = 1.0 + (1.5 if h.cbore or h.csk or not h.thru else 0)
        s += w[h.ax] * k * (1 if h.entry > 0 else -1 if (not h.thru or h.cbore or h.csk) else 0)
    for q in F.slots:
        s += w[q.ax] * 2 * (1 if q.entry > 0 else -1) * (0 if q.thru else 1)
    b = F.box
    for f in F.faces:                               # pocket floors and steps that face the viewer
        if f.kind == "plane" and f.ax >= 0:
            ext = b[f.ax + 3] if f.n[f.ax] > 0 else b[f.ax]
            if abs(f.off - ext) > 1e-3:
                s += w[f.ax] * 0.4 * (1 if f.n[f.ax] > 0 else -1)
    return s


def _silhouettes(shape, F):
    """Fraction of the bounding rectangle covered when looking along x, y, z. L, T and U shapes score low."""
    V, T = raster.mesh(shape, 0.01, 0.5)
    out = []
    for ax in range(3):
        a, b = others(ax)
        fr = [np.zeros(3) for _ in range(3)]
        fr[0][ax] = fr[1][a] = fr[2][b] = 1
        ID, *_ = raster.render([(V, T)], fr, max(F.size) / 200)
        out.append(float((ID >= 0).sum()) * (max(F.size) / 200) ** 2 / max(F.size[a] * F.size[b], 1e-9))
    return [min(1.0, v) for v in out]


def _turn(shape, F, x, z, o=(0, 0, 0)):
    """Transform and analyse again. The bounding box is carried over when the turn is a multiple of 90 degrees."""
    s, R = transform(shape, o, x, z), _mat(x, z)
    box = None
    if np.abs(np.abs(R).max(1) - 1).max() < 1e-9:
        p, q = R @ (np.array(F.box[:3]) - o), R @ (np.array(F.box[3:]) - o)
        box = tuple(map(float, (*np.minimum(p, q), *np.maximum(p, q))))
    return s, analyse(s, box, [f.area for f in F.faces])


def orient(shape, plan=None, up="z"):
    """Returns (shape in drawing frame, Features)."""
    plan = plan or {}
    base = None
    first = read_faces(shape)
    if not plan.get("front"):
        fr = _native_frame(first)
        if fr:
            base = fr
            shape = transform(shape, (0, 0, 0), *fr)
    F = analyse(shape, None, [f.area for f in first])
    if plan.get("front"):
        z = AXES[plan["front"]]
        y = AXES[plan.get("up") or next(k for k in ("+z", "+y") if abs(np.dot(AXES[k], z)) < .5)]
        x = np.cross(y, z)
        return _turn(shape, F, tuple(x), z)
    ta = turned_axis(F)
    best = None
    if ta:
        ax, ctr = ta
        a, c = others(ax)
        o = [0, 0, 0]
        o[a], o[c] = ctr
        # Off-axis detail (keyways, cross holes) decides the roll about the turning axis.
        off = [(h.ax, h.entry, 0) for h in F.holes if h.ax != ax] + [(s.ax, s.entry, 1) for s in F.slots if s.ax != ax]
        bored = any(h.ax == ax and h.d > 0.12 * max(F.size[a], F.size[c]) for h in F.holes)
        for xs in (1, -1):
            x = [0, 0, 0]
            x[ax] = xs
            zs = [[0, 0, 0] for _ in range(4)]
            for i, (k, v) in enumerate(itertools.product((a, c), (1, -1))):
                zs[i][k] = v
            for i, z in enumerate(zs):
                y = np.cross(z, x)
                sc = 0.0
                for k, e, _ in off:
                    # keyway toward the viewer on solid shafts, to the top when the view is a section
                    sc += (3 * e * (y[k] if bored else z[k])) + 0.2 * (z[k] * e + y[k] * e)
                # Heavier end to the left, as it sits in the chuck.
                m = sum((f.lo + f.hi) / 2 * xs * f.r ** 2 * (f.hi - f.lo) for f in F.bosses if f.ax == ax)
                v = sum(f.r ** 2 * (f.hi - f.lo) for f in F.bosses if f.ax == ax) or 1
                mid = (F.box[ax] + F.box[ax + 3]) / 2 * xs
                sc += -0.5 if m / v > mid + 1e-6 else 0.5
                ends = [h.entry * xs for h in F.holes if h.ax == ax and (h.cbore or not h.thru)]
                sc += 0.2 * sum(ends) - 0.001 * i
                if best is None or sc > best[0] + 1e-9:
                    best = (sc, tuple(x), tuple(z), tuple(o))
    else:
        S = F.size
        native = {"z": 2, "y": 1}[up] if not base else -1        # which model axis the designer drew as upright
        fill = _silhouettes(shape, F)
        cand = []
        for zax in range(3):
            a, b = others(zax)
            thin = S[zax] < 0.34 * min(S[a], S[b])
            # Equal holes are one thing to say, so a long row of them does not outweigh the shape of the part.
            kinds = Counter(h.spec() for h in F.holes if h.ax == zax) + Counter((s.w, s.cc) for s in F.slots if s.ax == zax)
            n_h = sum(min(n, 3) for n in kinds.values()) + sum(1 for s in F.slots if s.ax == zax)
            prof = sum(1 for f in F.faces if f.kind == "plane" and f.ax not in (zax, -1)) * 0.25 \
                + sum(1 for r in F.rounds if r.ax == zax) * 0.6 + sum(1 for q, _ in F.angled if q == zax) * 1.5 \
                + sum(1 for c in F.chamfers if c[0] == zax) * 0.4 + sum(2 for m in F.bosses if m.ax == zax) \
                + sum(4 for c in F.cyclic if c.ax == zax)
            area = S[a] * S[b] / max(S[0] * S[1], S[1] * S[2], S[0] * S[2])
            # A part is drawn in its position of use: the front view looks at it from the side, not from above.
            upright = 3 if native >= 0 and zax != native else 0
            cand.append((min(n_h, 12) * 0.7 + min(prof, 20) + 4 * area + 9 * (1 - fill[zax]) + (9 if thin else 0) + upright, zax))
        zax = max(cand)[1]
        a, b = others(zax)
        xax = a if S[a] >= S[b] * 0.999 else b
        # Unless the part is long and slim, the axis the designer drew upright stays upright.
        if native in (a, b) and xax == native and S[native] < 1.6 * S[a + b - native]:
            xax = a + b - native
        best = None
        for zs, xs in itertools.product((1, -1), (1, -1)):
            x, z = [0, 0, 0], [0, 0, 0]
            x[xax], z[zax] = xs, zs
            G = _turn(shape, F, x, z)[1]
            top = np.cross(z, x)
            sc = _side_score(G) + (1.5 if native >= 0 and top[native] > 0 else 0) + (0.25 if xs > 0 else 0) + (0.2 if zs > 0 else 0)
            # Gravity: a big flat base reads best at the bottom of the front view.
            pl = [f for f in G.faces if f.kind == "plane" and f.ax == 1]
            lo = sum(f.area for f in pl if f.n[1] < 0 and abs(f.off - G.box[1]) < 1e-3)
            hi = sum(f.area for f in pl if f.n[1] > 0 and abs(f.off - G.box[4]) < 1e-3)
            sc += 2.5 * ((lo > hi * 1.05) - (hi > lo * 1.05))
            if best is None or sc > best[0] + 1e-9:
                best = (sc, tuple(x), tuple(z), (0, 0, 0))
    _, x, z, o = best
    if ta:
        # Nothing radial to face: roll a hole of the main pattern onto the cutting plane.
        ax, ctr = ta
        a, c = others(ax)
        ring = [h for h in F.holes if h.ax == ax and math.hypot(h.c[0] - ctr[0], h.c[1] - ctr[1]) > 0.01]
        radial = [1 for h in F.holes if h.ax != ax] + [1 for s in F.slots if s.ax != ax] + \
            [1 for f in F.faces if f.kind == "plane" and f.ax not in (ax, -1) and id(f) not in F.taken]
        if ring and not radial:
            h = max(ring, key=lambda h: (sum(1 for g in ring if g.spec() == h.spec()), h.d))
            y = np.zeros(3)
            y[a], y[c] = h.c[0] - ctr[0], h.c[1] - ctr[1]
            y /= np.linalg.norm(y)
            z = tuple(np.cross(np.array(x, float), y))
    return _turn(shape, F, x, z, o)


def frame_map(before, after):
    """(R, t) with after = R @ before + t for two copies of one shape, found from points on their edges. None when it is not clear."""
    def points(shape):
        out = []
        for e in itertools.islice(explore(shape, TopAbs_EDGE), 200):
            try:
                c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
                a, b = c.FirstParameter(), c.LastParameter()
                out += [(q.X(), q.Y(), q.Z()) for q in (c.Value(a + k * (b - a)) for k in (0.0, 0.3, 0.7))]
            except Exception:                            # an edge without a curve, as at the tip of a cone
                out += [(0.0, 0.0, 0.0)] * 3
        return np.array(out)
    P, Q = points(before), points(after)
    if len(P) < 3 or P.shape != Q.shape:
        return None
    good = np.abs(P).sum(1) + np.abs(Q).sum(1) > 0
    P, Q = P[good], Q[good]
    p, q = P.mean(0), Q.mean(0)
    U, _, Vt = np.linalg.svd((P - p).T @ (Q - q))
    R = Vt.T @ np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))]) @ U.T
    t = q - R @ p
    return (R, t) if np.abs(P @ R.T + t - Q).max() < 1e-3 else None
