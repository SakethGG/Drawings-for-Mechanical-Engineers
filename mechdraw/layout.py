"""Place annotated views, tables and notes on a sheet without overlaps."""
from __future__ import annotations

from .canvas import shift
from .view import rects_hit

GAP = 6.0


def translate(v, dx, dy):
    v.origin = (dx, dy)
    v.placed = (v.bbox[0] + dx, v.bbox[1] + dy, v.bbox[2] + dx, v.bbox[3] + dy)
    return v.placed


def commit(sh, v):
    dx, dy = v.origin
    for p in v.prims:
        sh.add(shift(p, dx, dy))
        sh.prims[-1].of = f"{v.name}/{p.of}" if p.of else v.name
    sh.items += [dict(i, id=f"{v.name}/{i['id']}", view=v.name) for i in v.items]
    sh.views.append(dict(name=v.name, label=v.label, bbox=v.placed, scale=v.s, origin=v.origin,
                         body=(v.body[0] + dx, v.body[1] + dy, v.body[2] + dx, v.body[3] + dy)))
    sh.dims += v.dims_out
    sh.datums += v.datums
    sh.balloons += v.balloons
    sh.leaders += [((a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy), k) for a, b, k in v.leaders]
    sh.dimlines += [((a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy)) for a, b in v.dimlines]
    sh.issues += [f"{v.name}: no room for {d}" for d in v.dropped]


def arrange(front, others_, third, stack=False):
    """Projected-view grid. others_: {name: view}. Sets relative origins; returns the group rectangle.

    stack: put the rear view under the column instead of at the end of the row, which suits long parts."""
    pos = {"right": 1, "left": -1} if third else {"right": -1, "left": 1}
    ver = {"top": 1, "bottom": -1} if third else {"top": -1, "bottom": 1}
    translate(front, 0, 0)
    col = [front] + [others_[k] for k in ver if k in others_]
    row = [front] + [others_[k] for k in pos if k in others_]
    cx0, cx1 = min(v.bbox[0] for v in col), max(v.bbox[2] for v in col)
    ry0, ry1 = min(v.bbox[1] for v in row), max(v.bbox[3] for v in row)
    for k, v in sorted(others_.items(), key=lambda kv: kv[0] == "back"):        # the rear view comes after the side view
        if k in pos:
            translate(v, cx1 + GAP - v.bbox[0] if pos[k] > 0 else cx0 - GAP - v.bbox[2], 0)
        elif k in ver:
            translate(v, 0, ry1 + GAP - v.bbox[1] if ver[k] > 0 else ry0 - GAP - v.bbox[3])
        elif stack:
            low = min(o.placed[1] for n, o in others_.items() if n != k) if len(others_) > 1 else front.placed[1]
            translate(v, (front.body[0] + front.body[2] - v.body[0] - v.body[2]) / 2, min(low, front.placed[1]) - GAP - v.bbox[3])
        else:                                      # rear view: beyond the right-hand column
            side = [o for n, o in others_.items() if n in pos and pos[n] > 0]
            x = max([o.placed[2] for o in side] + [cx1])
            translate(v, x + GAP - v.bbox[0], 0)
    vs = [front] + list(others_.values())
    return tuple(f(v.placed[i] for v in vs) for i, f in enumerate((min, min, max, max)))


def centre(boxes, area, taken):
    """Shift (dx, dy) that puts a rigid group of boxes in the middle of the free space around it."""
    B, out = [list(b) for b in boxes], [0.0, 0.0]
    for k in (0, 1, 0):
        j = 1 - k
        lo = min(b[k] for b in B) - area[k]
        hi = area[k + 2] - max(b[k + 2] for b in B)
        for b in B:
            for t in taken:
                if b[j] < t[j + 2] + GAP and b[j + 2] > t[j] - GAP:
                    if t[k + 2] <= b[k] + 1e-6:
                        lo = min(lo, b[k] - t[k + 2] - GAP)
                    elif t[k] >= b[k + 2] - 1e-6:
                        hi = min(hi, t[k] - b[k + 2] - GAP)
        d = (max(hi, 0) - max(lo, 0)) / 2
        out[k] += d
        for b in B:
            b[k] += d
            b[k + 2] += d
    return tuple(out)


def free_spot(w, h, area, taken, prefer=(1, 1), step=4.0):
    """Bottom-left corner of a free w x h rectangle nearest the preferred corner, or None.

    prefer: a corner as (0..1, 0..1), or a list of points on the sheet to stay close to. In line with a point is better than beside it."""
    x0, y0, x1, y1 = area
    if w > x1 - x0 or h > y1 - y0:
        return None
    xs = {x0, x1 - w} | {t[2] + GAP for t in taken} | {t[0] - GAP - w for t in taken}
    ys = {y0, y1 - h} | {t[3] + GAP for t in taken} | {t[1] - GAP - h for t in taken}
    n, m = int((x1 - x0 - w) / step), int((y1 - y0 - h) / step)
    xs |= {x0 + i * (x1 - x0 - w) / max(n, 1) for i in range(0, n + 1, 3)}
    ys |= {y0 + i * (y1 - y0 - h) / max(m, 1) for i in range(0, m + 1, 3)}
    if isinstance(prefer, list):
        aims, slant = prefer, 3.0
        xs, ys = xs | {t[0] for t in aims}, ys | {t[1] for t in aims}
    else:
        aims, slant = [(x0 + prefer[0] * (x1 - x0 - w), y0 + prefer[1] * (y1 - y0 - h))], 1.0
    best = None
    for x in xs:
        if x < x0 - 1e-6 or x + w > x1 + 1e-6:
            continue
        for y in ys:
            if y < y0 - 1e-6 or y + h > y1 + 1e-6:
                continue
            d = min(slant * abs(x - tx) + abs(y - ty) for tx, ty in aims)
            if best and d >= best[0]:
                continue
            if any(rects_hit((x, y, x + w, y + h), t, GAP * 0.6) for t in taken):
                continue
            best = (d, x, y)
    return best[1:] if best else None
