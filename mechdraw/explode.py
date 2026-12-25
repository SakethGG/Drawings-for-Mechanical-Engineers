"""Work out a real disassembly order, then spread the parts along it."""
from __future__ import annotations

import functools

import numpy as np

DIRV = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], float)


def _probe(V, T, n=170, seed=7):
    """Points just under the surface: at least one on every sizeable facet, the rest by area."""
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    N = np.cross(B - A, C - A)
    ar = np.linalg.norm(N, axis=1)
    N = N / np.maximum(ar, 1e-12)[:, None]
    rng = np.random.default_rng(seed)
    big = np.argsort(-ar)[:n // 2]
    pick = np.concatenate([big, rng.choice(len(T), n - len(big), p=ar / ar.sum())])
    u, v = rng.random(len(pick)) ** .5, rng.random(len(pick))
    u[:len(big)], v[:len(big)] = 2 / 3, .5            # centroids first
    P = A[pick] * (1 - u)[:, None] + B[pick] * (u * (1 - v))[:, None] + C[pick] * (u * v)[:, None]
    size = np.ptp(V, axis=0)
    return P - N[pick] * (0.015 * np.median(size) + 0.02), 0.015 * np.median(size) + 0.02


def _column(P, V, T, ax):
    """Depths of mesh (V, T) along `ax` over each point: (highest, lowest), +-inf where it is absent."""
    u, v = [i for i in range(3) if i != ax]
    t = V[T]
    lo, hi = t.min(1), t.max(1)
    p0, p1 = P.min(0), P.max(0)
    t = t[(lo[:, u] <= p1[u]) & (hi[:, u] >= p0[u]) & (lo[:, v] <= p1[v]) & (hi[:, v] >= p0[v])]
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    den = (b[:, u] - a[:, u]) * (c[:, v] - a[:, v]) - (b[:, v] - a[:, v]) * (c[:, u] - a[:, u])
    ok = np.abs(den) > 1e-9
    a, b, c, den = a[ok], b[ok], c[ok], den[ok]
    if not len(a):
        return np.full(len(P), -np.inf), np.full(len(P), np.inf)
    x, y = P[:, u][:, None], P[:, v][:, None]
    s = ((x - a[:, u]) * (c[:, v] - a[:, v]) - (y - a[:, v]) * (c[:, u] - a[:, u])) / den
    q = ((b[:, u] - a[:, u]) * (y - a[:, v]) - (b[:, v] - a[:, v]) * (x - a[:, u])) / den
    ins = (s >= 0) & (q >= 0) & (s + q <= 1)
    z = a[:, ax] + s * (b[:, ax] - a[:, ax]) + q * (c[:, ax] - a[:, ax])
    return np.where(ins, z, -np.inf).max(1), np.where(ins, z, np.inf).min(1)


def plan(bodies):
    """bodies: [(V, T, key, axis)] in assembly coordinates; equal keys move together where they can. `axis` is
    the axis index (0..2) of a fastener and None for anything else.

    Returns (offset vectors, legs) where a leg is (body, start offset, end offset) for the explosion lines.
    A body may leave along +-X/Y/Z when nothing left in place lies in its swept path.
    """
    N = len(bodies)
    lo = np.array([b[0].min(0) for b in bodies])
    hi = np.array([b[0].max(0) for b in bodies])
    A, B = lo.min(0), hi.max(0)
    diag = float(np.linalg.norm(B - A)) or 1
    hold = np.zeros((6, N, N))                       # hold[d, i, j]: share of i that runs into j when it leaves along d
    touch = np.full((6, N, N), np.inf)               # gap between i and the j behind it
    slim = []
    for i, (V, _, _, thr) in enumerate(bodies):      # a screw overlaps its tapped hole: slim it about its axis
        k = np.array([1.0 if thr is None or a == thr else 0.72 for a in range(3)])
        c = (lo[i] + hi[i]) / 2
        slim.append(V if thr is None else c + (V - c) * k)
    for i, (_, T, _, thr) in enumerate(bodies):
        P, inset = _probe(slim[i], T)
        tol = inset + 2e-3 * diag
        for ax in range(3):
            u, v = [k for k in range(3) if k != ax]
            for j in range(N):
                if j == i or hi[j, u] < lo[i, u] or lo[j, u] > hi[i, u] or hi[j, v] < lo[i, v] or lo[j, v] > hi[i, v]:
                    continue
                top, bot = _column(P, slim[j], bodies[j][1], ax)
                z = P[:, ax]
                hold[2 * ax, i, j] = (top > z + tol).mean()
                hold[2 * ax + 1, i, j] = (bot < z - tol).mean()
                g1, g2 = np.abs(z - top), np.abs(bot - z)
                touch[2 * ax, i, j] = np.where(np.isfinite(g1), g1, np.inf).min()
                touch[2 * ax + 1, i, j] = np.where(np.isfinite(g2), g2, np.inf).min()
    for d in range(6):                               # i cannot pass j one way when j cannot pass i the other way
        hold[d] = np.maximum(hold[d], hold[d ^ 1].T)
    # Parts joined by a fastener come apart along it, as they do on the bench.
    bolts = {f: {i for i in range(N) if bodies[i][3] is None and (lo[f] < hi[i] + 1e-3 * diag).all()
                 and (hi[f] > lo[i] - 1e-3 * diag).all()} for f in range(N) if bodies[f][3] is not None}

    def bolted(i):
        votes = [0, 0, 0]
        for f, joined in bolts.items():
            if i in joined and any(alive[k] for k in joined if k != i):
                votes[bodies[f][3]] += 1
        return [v > 0 and v == max(votes) for v in votes]

    @functools.lru_cache(None)
    def reach(i, j, ax):
        """How far j extends along ax (low, high) as far as i has to care: over i's own footprint, unless j wraps round i."""
        u, v = [k for k in range(3) if k != ax]
        t = bodies[j][0][bodies[j][1]]
        a, b, e = t.min(1), t.max(1), 1e-3 * diag
        beside = (a[:, ax] < hi[i, ax] - e) & (b[:, ax] > lo[i, ax] + e)
        round_ = sum(bool((beside & m).any()) for k in (u, v) for m in (a[:, k] < lo[i, k] - e, b[:, k] > hi[i, k] + e))
        if bodies[i][3] is None and round_ >= 3:
            return lo[j, ax], hi[j, ax]
        w = 0.15 * (hi[i] - lo[i]) if bodies[i][3] is not None else [-e] * 3
        m = np.ones(len(t), bool)
        for k in (u, v):
            m &= (a[:, k] < hi[i, k] + w[k]) & (b[:, k] > lo[i, k] - w[k])
        return (a[m, ax].min(), b[m, ax].max()) if m.any() else (np.inf, -np.inf)
    ctr = (lo + hi) / 2
    vol = np.prod(np.maximum(hi - lo, 1e-3), 1)
    core = int(np.argmax(vol))
    alive = np.ones(N, bool)
    order = []                                       # (body, direction, parent)
    keys = [b[2] for b in bodies]
    while alive.sum() > 1:
        opts, stuck = [], []
        for i in np.nonzero(alive)[0]:
            if i == core:
                continue
            joint = bolted(i)
            for d in range(6):
                worst = hold[d, i][alive].max()
                ax, sg = d // 2, 1 if d % 2 == 0 else -1
                exit_ = (B[ax] - lo[i, ax]) if sg > 0 else (hi[i, ax] - A[ax])
                # Prefer sliding along the part's own long axis, outward, over the shortest way.
                long_ = (hi[i, ax] - lo[i, ax]) / max((hi[i] - lo[i]).max(), 1e-9)
                outward = sg * (ctr[i, ax] - ctr[core, ax]) / diag
                cost = exit_ / diag - 0.6 * outward - 0.15 * long_ - 0.7 * joint[ax] + (0.05 if ax != 2 else 0)
                (opts if worst <= 0.025 else stuck).append((cost + (3 * worst if worst > 0.025 else 0), i, d))
        best = min(opts or stuck)                    # an interlocked group: pull out the part that is held least
        # Take every free twin of the chosen part in the same step.
        step = [(c, i, d) for c, i, d in opts if keys[i] == keys[best[1]]] or [best]
        done = set()
        for c, i, d in sorted(step):
            if i in done:
                continue
            done.add(i)
            near = np.where(alive, touch[d, i], np.inf)
            j = int(np.argmin(near))
            order.append((int(i), d, j if np.isfinite(near[j]) else core))
        for i in done:
            alive[i] = False
    off = np.zeros((N, 3))
    legs = []
    placed = [core]
    close = diag * 0.055
    dist = {}
    for i, d, par in reversed(order):
        base = off[par].copy()
        ax, sg = d // 2, 1 if d % 2 == 0 else -1
        t = dist.get((keys[i], d, tuple(np.round(base, 3))), 0.0)
        wide = max(hi[i, k] - lo[i, k] for k in range(3) if k != ax)
        gap = close                                      # a washer would stay hidden behind its plate: it moves by its own width
        if hi[i, ax] - lo[i, ax] < 0.25 * wide:
            gap = min(max(close, 0.9 * wide), 2.2 * close)
        for _ in range(60):
            o = base + DIRV[d] * t
            l, h = lo[i] + o, hi[i] + o
            push = 0
            for q in placed:
                lq, hq = lo[q] + off[q], hi[q] + off[q]
                g = np.full(3, 0.004 * diag)
                g[ax] = -gap
                if not ((l + g < hq) & (lq < h - g)).all():
                    continue
                need = (hq[ax] - l[ax] if sg > 0 else h[ax] - lq[ax]) + gap          # clear of the whole part
                if all(abs(base[k] - off[q, k]) < 1e-6 for k in range(3) if k != ax):  # still in line: look closer
                    a, b = (v + off[q, ax] for v in reach(i, q, ax))
                    tight = (b - l[ax] if sg > 0 else h[ax] - a) + gap
                    # Short moves keep the picture compact, but a fastener reads better beyond the part if that is near.
                    if bodies[i][3] is None or need > 3.2 * max(tight, hi[i, ax] - lo[i, ax]):
                        need = tight
                push = max(push, need)
            if push <= 1e-6:
                break
            t += push
        off[i] = base + DIRV[d] * t
        dist[(keys[i], d, tuple(np.round(base, 3)))] = t
        legs.append((i, base, off[i].copy()))
        placed.append(i)
    return off, legs
