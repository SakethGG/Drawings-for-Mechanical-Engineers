"""What the neighbours in the assembly say about a part: threads and clearance holes from the screws, datums from the fits, seats
from faces that touch."""
from __future__ import annotations

import numpy as np
import shapely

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


def _screws(asm, feats):
    """Both ends of the thinnest part of every screw in the assembly, its diameter and its name."""
    out = []
    for i in asm.instances:
        if i.part.category != "screw":
            continue
        F = feats[i.part.id]
        if not F.bosses:
            continue
        ax = max(range(3), key=lambda k: sum(m.hi - m.lo for m in F.bosses if m.ax == k))
        m = min((m for m in F.bosses if m.ax == ax), key=lambda m: m.r)
        c = [(m.box[k] + m.box[k + 3]) / 2 for k in range(3) if k != ax]
        out.append((*_axis(raster.matrix(i.trsf), ax, c, m.lo, m.hi), 2 * m.r, i.part.name))
    return out


def find_screws(asm, feats):
    """Holes with a screw on their axis: {part id: {hole diameter: thread}} and {part id: {hole diameter: (screw diameter, screw name)}}.
    The first are tapped holes, the second are holes that the screw passes through."""
    threads, bolts, screws = {}, {}, _screws(asm, feats)
    for i in asm.instances if screws else ():
        if i.part.kind != "make":
            continue
        M = raster.matrix(i.trsf)
        for h in feats[i.part.id].holes:
            P, Q = _axis(M, h.ax, h.c, h.lo, h.hi)
            d = (Q - P) / max(np.linalg.norm(Q - P), 1e-9)
            for a, b, dia, name in screws:
                off = max(np.linalg.norm(np.cross(a - P, d)), np.linalg.norm(np.cross(b - P, d)))
                s = sorted(((a - P) @ d, (b - P) @ d))
                if off < 0.1 and min(s[1], np.linalg.norm(Q - P)) - max(s[0], 0) > 0.5:
                    t = thread_for(h.d, dia)
                    if t:
                        threads.setdefault(i.part.id, {})[round(h.d, 4)] = t
                    elif dia < h.d <= 1.35 * dia + 0.5:
                        bolts.setdefault(i.part.id, {})[round(h.d, 4)] = (dia, name)
    return threads, bolts


def _outline(feats, i, M, nrm, box, basis):
    """A flat face of an instance as a polygon in the plane given by `basis`, put together from the triangles of its mesh."""
    V, T = feats[i.part.id].mesh
    ax = int(np.argmax(np.abs(nrm)))
    P = V[T]
    on = (np.abs(P[:, :, ax] - box[ax]) < 2e-3).all(1)
    for k in range(3):
        on &= (P[:, :, k] > box[k] - 2e-3).all(1) & (P[:, :, k] < box[k + 3] + 2e-3).all(1)
    Q = (P[on] @ M[:, :3].T + M[:, 3]) @ basis.T
    return shapely.union_all(shapely.polygons(Q), grid_size=1e-3) if len(Q) else shapely.Polygon()


def find_seats(asm, feats, most=60):
    """part id -> [(point, normal, partner)]: flat faces that touch another part, in the frame of the part."""
    spots = {}
    for n, i in enumerate(asm.instances):
        if i.part.category in LOOSE or i.part.category == "screw":
            continue
        M = raster.matrix(i.trsf)
        for nrm, box in feats[i.part.id].planes[:most]:
            w = M[:, :3] @ np.array(nrm, float)
            c = np.array([M[:, :3] @ (box[x], box[y], box[z]) + M[:, 3] for x in (0, 3) for y in (1, 4) for z in (2, 5)])
            flip = 1 if tuple(np.round(w, 3) + 0.0) > (0, 0, 0) else -1          # both sides of a contact look at it the same way
            u = w * flip
            spots.setdefault(tuple(np.round(u, 2) + 0.0), []).append((float(c[0] @ u), flip, n, c, nrm, box, M))
    out = {}
    for u, faces in spots.items():
        ax = int(np.argmax(np.abs(u)))
        ab = [k for k in range(3) if k != ax]
        x = np.eye(3)[ab[0]] - np.array(u) * u[ab[0]]
        x /= np.linalg.norm(x)
        basis, seen = np.vstack([x, np.cross(u, x)]), {}
        faces.sort(key=lambda f: f[0])

        def outline(k):
            if k not in seen:
                _, _, n, _, nrm, box, M = faces[k]
                seen[k] = _outline(feats, asm.instances[n], M, nrm, box, basis)
            return seen[k]
        for j, (off, flip, n, c, nrm, box, _) in enumerate(faces):
            for k in range(j + 1, len(faces)):
                off2, flip2, m, c2, nrm2, box2, _ = faces[k]
                if off2 - off > 0.03:
                    break
                lap = np.minimum(c.max(0), c2.max(0)) - np.maximum(c.min(0), c2.min(0))
                kinds = asm.instances[n].part.kind, asm.instances[m].part.kind
                if n == m or flip == flip2 or min(lap[ab]) < 0.2 or "make" not in kinds:
                    continue
                if shapely.intersection(outline(j), outline(k), grid_size=1e-3).area < max(0.5, 0.01 * min(outline(j).area, outline(k).area)):
                    continue                             # the boxes meet, the faces do not: a ring around a smaller ring
                for a, b, normal, bx in ((n, m, nrm, box), (m, n, nrm2, box2)):
                    if asm.instances[a].part.kind == "make":
                        mid = tuple((bx[q] + bx[q + 3]) / 2 for q in range(3))
                        out.setdefault(asm.instances[a].part.id, set()).add((mid, normal, asm.instances[b].part.name))
    return {k: sorted(v) for k, v in out.items()}


def find_fits(asm, feats):
    """part id -> {diameter: (rank, area, name, id and diameter of the partner)} for round surfaces that sit in, or carry, another part.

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
            for part, dia, other, across in ((a, d, b, D[k[j]]), (b, D[k[j]], a, d)):
                if part.kind == "make":
                    own, key, new = out.setdefault(part.id, {}), round(float(dia), 4), (rank, float(lap[j] * dia), other.name, other.id, float(across))
                    own[key] = max(own.get(key, new), new)
    return out
