"""What the neighbours in the assembly say about a part: threads from the screws, datums from the fits."""
from __future__ import annotations

import numpy as np

from . import raster
from .features import thread_for

LOOSE = ("screw", "nut", "washer", "rivet", "ring", "spring", "key", "pin", "belt")      # these do not locate a part


def _axis(M, ax, c, lo, hi):
    """End points of a cylinder axis in assembly coordinates."""
    p = [0.0] * 3
    u, v = [k for k in range(3) if k != ax]
    p[u], p[v], p[ax] = c[0], c[1], lo
    q = list(p)
    q[ax] = hi
    return M[:, :3] @ p + M[:, 3], M[:, :3] @ q + M[:, 3]


def infer_threads(asm, feats):
    """part id -> {hole diameter: thread}, where a fastener in the assembly sits on that hole's axis."""
    screws = []
    for i in asm.instances:
        if i.part.category != "screw":
            continue
        F = feats[i.part.id]
        if not F.bosses:
            continue
        ax = max(range(3), key=lambda k: sum(m.hi - m.lo for m in F.bosses if m.ax == k))
        m = min((m for m in F.bosses if m.ax == ax), key=lambda m: m.r)
        c = [(m.box[k] + m.box[k + 3]) / 2 for k in range(3) if k != ax]
        screws.append((*_axis(raster.matrix(i.trsf), ax, c, m.lo, m.hi), 2 * m.r))
    out = {}
    if not screws:
        return out
    for i in asm.instances:
        if i.part.kind != "make":
            continue
        M = raster.matrix(i.trsf)
        for h in feats[i.part.id].holes:
            P, Q = _axis(M, h.ax, h.c, h.lo, h.hi)
            d = (Q - P) / max(np.linalg.norm(Q - P), 1e-9)
            for a, b, dia in screws:
                off = max(np.linalg.norm(np.cross(a - P, d)), np.linalg.norm(np.cross(b - P, d)))
                s = sorted(((a - P) @ d, (b - P) @ d))
                if off < 0.1 and min(s[1], np.linalg.norm(Q - P)) - max(s[0], 0) > 0.5:
                    t = thread_for(h.d, dia)
                    if t:
                        out.setdefault(i.part.id, {})[round(h.d, 4)] = t
    return out


def find_fits(asm, feats):
    """part id -> {diameter: (rank, area, partner)} for round surfaces that sit in, or carry, another part.

    These locate the part, so they are the first choice for a round datum. Rank 2 is a bearing, 1 any other part.
    """
    pins, bores = [], []
    for n, i in enumerate(asm.instances):
        if i.part.category in LOOSE:
            continue
        M, F = raster.matrix(i.trsf), feats[i.part.id]
        for m in F.bosses:
            pins.append((n, 2 * m.r, *_axis(M, m.ax, [m.loc[k] for k in range(3) if k != m.ax], m.lo, m.hi)))
        for h in F.holes:
            bores += [(n, d, *_axis(M, h.ax, h.c, lo, hi)) for d, lo, hi in h.steps]
    out = {}
    if not pins or not bores:
        return out
    N, D = np.array([b[0] for b in bores]), np.array([b[1] for b in bores])
    A, B = np.array([b[2] for b in bores]), np.array([b[3] for b in bores])
    for n, d, p, q in pins:
        L = float(np.linalg.norm(q - p))
        if L < 0.5:
            continue
        u = (q - p) / L
        k = np.nonzero((N != n) & (D > d - 0.06) & (D < d + max(0.3, 0.012 * d)))[0]        # an interference to a running fit
        if not len(k):
            continue
        off = np.maximum(np.linalg.norm(np.cross(A[k] - p, u), axis=1), np.linalg.norm(np.cross(B[k] - p, u), axis=1))
        s, t = (A[k] - p) @ u, (B[k] - p) @ u
        lap = np.minimum(np.maximum(s, t), L) - np.maximum(np.minimum(s, t), 0)
        for j in np.nonzero((off < 0.05) & (lap > np.maximum(0.5, 0.2 * np.minimum(L, np.abs(t - s)))))[0]:
            a, b = asm.instances[n].part, asm.instances[int(N[k[j]])].part
            rank = 2 if "bearing" in (a.category, b.category) else 1
            for part, dia, other in ((a, d, b), (b, D[k[j]], a)):
                if part.kind == "make":
                    own, key, new = out.setdefault(part.id, {}), round(float(dia), 4), (rank, float(lap[j] * dia), other.name)
                    own[key] = max(own.get(key, new), new)
    return out
