"""Hidden-line removal for many parts at once.

The kernel's own HLR drops or invents edges where parts share a face, which is everywhere in an assembly.
So each part is projected alone with exact HLR, and its lines are then clipped against a depth buffer of the
whole scene. Touching faces tie, and a tie counts as visible.
"""
from __future__ import annotations

import math

import numpy as np

from shapely.ops import unary_union

from . import raster
from .jobs import run_many
from .loader import bbox
from .projection import (EXACT_FACES, Curve, Projection, _dedupe_arcs, _merge_lines, cut_and_project,
                         face_count, hlr_task, tidy)


def _near(Z, op):
    """3x3 neighbourhood max or min."""
    pad = np.pad(Z, 1, constant_values=-np.inf if op is np.maximum else np.inf)
    out = pad[1:-1, 1:-1].copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            out = op(out, pad[1 + dy:pad.shape[0] - 1 + dy, 1 + dx:pad.shape[1] - 1 + dx])
    return out


def _clip(c, visible, step):
    """Split a curve into its visible pieces."""
    if c.kind == "arc":
        n = max(8, int(math.radians(c.a1 - c.a0) * c.r / step))
        t = np.linspace(c.a0, c.a1, n + 1)
        P = np.stack([c.c[0] + c.r * np.cos(np.radians(t)), c.c[1] + c.r * np.sin(np.radians(t))], 1)
    else:
        q = np.array(c.pts, float)
        L = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
        n = max(4, int(L[-1] / step))
        t = np.linspace(0, L[-1], n + 1)
        P = np.stack([np.interp(t, L, q[:, 0]), np.interp(t, L, q[:, 1])], 1)
    vis = visible(P)
    if vis.all():
        return [c]
    # Close one- and two-sample gaps, and drop specks: both are pixel noise.
    v = vis.astype(int)
    for val, m in ((0, 3), (1, 3)):
        i = 0
        while i <= n:
            j = i
            while j < n and v[j + 1] == v[i]:
                j += 1
            if v[i] == val and j - i + 1 <= m and (val == 1 or (i > 0 and j < n)):
                v[i:j + 1] = 1 - val
            i = j + 1
    out, i = [], 0
    while i <= n:
        if not v[i]:
            i += 1
            continue
        j = i
        while j < n and v[j + 1]:
            j += 1
        if j > i:
            if i == 0 and j == n:
                return [c]
            if c.kind == "arc":
                out.append(Curve("arc", c=c.c, r=c.r, a0=float(t[i]), a1=float(t[j])))
            elif c.kind == "line":
                out.append(Curve("line", [tuple(P[i]), tuple(P[j])]))
            else:
                mid = [tuple(p) for p, l in zip(q, L) if t[i] < l < t[j]]
                out.append(Curve("poly", [tuple(P[i])] + mid + [tuple(P[j])]))
        i = j + 1
    if c.kind == "arc" and c.a1 - c.a0 > 359.9 and len(out) > 1 and v[0] and v[n]:
        a, b = out[0], out.pop()                      # rejoin across the seam
        out[0] = Curve("arc", c=c.c, r=c.r, a0=b.a0 - 360, a1=a.a1)
    return out


def scene(items, frame, target=1800, colors=None, keep=None):
    """items: [dict(shape, mesh=(V, T), key=cache key or None, proj=ready Projection or None)].

    Returns (Projection, picture) where picture carries the id and depth buffers. `keep` caches single-part
    HLR between calls: instances that differ only by a shift reuse the result.
    """
    meshes = [i["mesh"] for i in items]
    n, r, u = (np.array(a, float) for a in frame)
    ok = [k for k, (V, T) in enumerate(meshes) if len(T)]
    ext = max(max(float((meshes[k][0] @ a).max()) for k in ok) - min(float((meshes[k][0] @ a).min()) for k in ok) for a in (r, u))
    px = ext / target
    ID, S, lo, Z = raster.render(meshes, frame, px)
    H, W = Z.shape
    Zmin = _near(Z, np.minimum)
    tol = 2.5 * px
    out = Projection(frame=frame)
    keep = {} if keep is None else keep
    seen = [k for k in ok if (ID == k).any()]             # the rest are completely hidden
    jobs = {}
    for k in seen:
        it = items[k]
        key = it.get("key")
        if it.get("proj") is None and (key is None or key not in keep):
            jobs.setdefault(key if key is not None else ("#", k), k)
    res = run_many([hlr_task(items[k]["shape"], frame, False) for k in jobs.values()])
    ready = {}
    for (key, k), pr in zip(jobs.items(), res):
        (ready if key[0] == "#" else keep)[key] = (pr, meshes[k][0][0])
    for k in seen:
        it, (V, T) = items[k], meshes[k]
        if it.get("proj") is not None:
            pr, dx, dy = it["proj"], 0.0, 0.0
        else:
            pr, a0 = keep[it["key"]] if it.get("key") is not None else ready[("#", k)]
            d = V[0] - a0
            dx, dy = float(d @ r), float(d @ u)
        own, x0, y0 = raster.depth(V, T, frame, lo, px, W, H)
        own = _near(_near(own, np.maximum), np.maximum)      # chords of a faceted arc fall just inside it
        hh, ww = own.shape

        def visible(P):
            ix, iy = ((P[:, 0] - lo[0]) / px).astype(int), ((P[:, 1] - lo[1]) / px).astype(int)
            jx, jy = ix - x0, iy - y0
            a = own[np.clip(jy, 0, hh - 1), np.clip(jx, 0, ww - 1)]
            over = np.isfinite(a) & (jx >= 0) & (jx < ww) & (jy >= 0) & (jy < hh)      # the kernel sometimes draws an edge past its part
            return over & (a >= Zmin[np.clip(iy, 0, H - 1), np.clip(ix, 0, W - 1)] - tol)
        for src, dst in ((pr.visible, out.visible), (pr.smooth, out.smooth)):
            for c in src:
                m = Curve(c.kind, [(x + dx, y + dy) for x, y in c.pts], (c.c[0] + dx, c.c[1] + dy), c.r, c.a0, c.a1)
                dst += _clip(m, visible, px)
        out.approx |= pr.approx
    out.visible = _dedupe_arcs(_merge_lines(out.visible))
    out.smooth = _dedupe_arcs(_merge_lines(out.smooth, out.visible), out.visible)
    pic = dict(ID=ID, Z=Z, lo=lo, px=px, S=S)
    if colors:
        png = raster.shade_png(ID, S, colors)
        pic["img"] = (png, lo[0], lo[1], W * px, H * px)
    return out, pic


def section_scene(items, axis, value, frame, target=1800, keep=None):
    """items: [dict(part, shape, mesh, key, cut)]. Cuts part by part, then projects the scene.

    Parts with cut=False (fasteners, shafts) stay whole, and the hatching of their neighbours stops at them.
    """
    sign = 1 if frame[0][axis] > 0 else -1
    kept, cut, whole = [], [], []
    for n, it in enumerate(items):
        it["n"] = n
        b = bbox(it["shape"])
        lo, hi = b[axis], b[axis + 3]
        front, back = (hi, lo) if sign > 0 else (lo, hi)
        if (front - value) * sign <= 1e-6:
            kept.append(it)
        elif (back - value) * sign < -1e-6:
            (cut if it["cut"] else whole).append(it)
    kept += whole
    args = [(it["shape"], axis, value, frame, False) for it in cut + whole]
    fine = [face_count(it["shape"]) <= EXACT_FACES for it in cut + whole]
    V = [it["mesh"][0] for it in items if len(it["mesh"][0])]
    floor = float((np.max([v.max(0) for v in V], 0) - np.min([v.min(0) for v in V], 0)).max()) / 5000
    res = run_many([(cut_and_project, (*a, f, floor), cut_and_project, (*a, False, floor)) for a, f in zip(args, fine)], 40)
    hatches, mask = [], []
    for it, (pr, pg, m) in zip(cut, res):
        if pr is not None:
            kept.append(dict(shape=None, mesh=m, key=None, proj=pr, n=it["n"]))
            if pg is not None:
                hatches.append((it["part"], pg))
    for pr, pg, m in res[len(cut):]:
        if pg is not None:
            mask.append(pg)
    if mask:
        m = unary_union(mask)
        hatches = [(k, tidy(g.difference(m))) for k, g in hatches]
        hatches = [(k, g) for k, g in hatches if g.area > 1e-6]
    pr, pic = scene(kept, frame, target, keep=keep)
    pic["ID"] = np.append(np.array([it["n"] for it in kept], int), -1)[np.where(pic["ID"] < 0, len(kept), pic["ID"])]      # numbered like the items
    pr.hatches = hatches
    return pr, pic
