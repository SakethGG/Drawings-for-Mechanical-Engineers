"""Check finished sheets against the drafting rules. Every finding names the sheet and the rule.

error   = the sheet must not be issued as is
warning = a person should look, or some information is still missing
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import replace

import numpy as np

from .canvas import Arc, Line, Poly, Text, bounds, specks, supported, within
from .standards import DIM_CLEAR, DIM_STEP_TIGHT, SCALES, SPECK, THREAD_GAP, usable_scales
from .tolerances import TOLERANCE, exact_size
from .view import _crosses, _hits, rects_hit, segs_cross


COATED = r"ANODI|PLATE|PLATING|COAT|PAINT|ZINC|NICKEL|CHROM|GALVANI|PHOSPHAT"        # finishes that add thickness


def plural(n, w):
    return f"{n} {w}" + ("" if n == 1 else "es" if w.endswith("s") else "s")


def segments(sh, layers):
    """All straight pieces on the given layers, as an N x 4 array. The iso picture is left out."""
    skip = [v["bbox"] for v in sh.views if v["name"] in ("iso", "exploded")]
    out = []
    for p in sh.prims:
        if getattr(p, "layer", None) not in layers:
            continue
        if isinstance(p, Line):
            q = [(p.x1, p.y1), (p.x2, p.y2)]
        elif isinstance(p, Poly) and not p.fill:
            q = p.pts + ([p.pts[0]] if p.closed else [])
        elif isinstance(p, Arc) and not p.fill:
            n = max(8, int((p.a1 - p.a0) / 8))
            q = [(p.cx + p.r * math.cos(math.radians(p.a0 + (p.a1 - p.a0) * i / n)),
                  p.cy + p.r * math.sin(math.radians(p.a0 + (p.a1 - p.a0) * i / n))) for i in range(n + 1)]
        else:
            continue
        if any(b[0] <= q[0][0] <= b[2] and b[1] <= q[0][1] <= b[3] for b in skip):
            continue
        out += [(*a, *b) for a, b in zip(q, q[1:])]
    return np.array(out, float).reshape(-1, 4)


def _gap(p, S):
    """Distance from a point to the nearest of these segments."""
    a, d = S[:, :2], S[:, 2:] - S[:, :2]
    t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
    return float(np.hypot(*(a + t[:, None] * d - p).T).min())


def _close_lanes(D, least, overlap=2.0):
    """Pairs of parallel dimension lines that run side by side with less than `least` between them. Two in one row do not count."""
    if len(D) < 2:
        return []
    d = D[:, 2:] - D[:, :2]
    n = np.hypot(*d.T)
    D, d, n = D[n > 0.5], d[n > 0.5], n[n > 0.5]
    u, out = d / n[:, None], []
    for i in range(len(D)):
        for j in range(i):
            if abs(u[i][0] * u[j][1] - u[i][1] * u[j][0]) > 1e-3:
                continue
            a, b = D[j, :2] - D[i, :2], D[j, 2:] - D[i, :2]
            gap = abs(a[0] * u[i][1] - a[1] * u[i][0])
            lo, hi = sorted((float(a @ u[i]), float(b @ u[i])))
            if 0.05 < gap < least and min(hi, n[i]) - max(lo, 0) > overlap:
                out.append(float(gap))
    return out


def _along(D, V, overlap=2.0):
    """For every dimension line that runs along an outline, the distance of the two."""
    out = []
    for d in D if len(V) else ():
        n = float(np.hypot(*(d[2:] - d[:2])))
        if n < overlap:
            continue
        u = (d[2:] - d[:2]) / n
        a, b, w = V[:, :2] - d[:2], V[:, 2:] - d[:2], np.array([-u[1], u[0]])
        lo, hi = np.minimum(a @ u, b @ u), np.maximum(a @ u, b @ u)
        near = (np.abs(a @ w - b @ w) < 0.05) & (np.minimum(hi, n) - np.maximum(lo, 0) > overlap)
        if near.any():
            out.append(float(np.abs(a @ w)[near].min()))
    return out


def _through(H, V, inside=0.6):
    """Outlines that run through hatch lines. Hatching ends at an outline, so none may cross it in between."""
    d = H[:, 2:] - H[:, :2]
    n = np.hypot(*d.T)
    H, u = H[n > 2.5 * inside], (d / np.maximum(n, 1e-9)[:, None])[n > 2.5 * inside]
    if not len(H) or not len(V):
        return 0
    return int(_crosses(H[:, :2] + inside * u, H[:, 2:] - inside * u, V).any(0).sum())


def _unmarked(sh, b):
    """The centres of the full circles in this part of a sheet where no thin or chain lines cross, both ways and out past the circle."""
    turns = Counter()
    for p in sh.prims:
        if isinstance(p, Arc) and p.layer == "VISIBLE" and b[0] - 1 < p.cx < b[2] + 1 and b[1] - 1 < p.cy < b[3] + 1:
            turns[(round(p.cx, 1), round(p.cy, 1), round(p.r, 1))] += p.a1 - p.a0
    S, out = segments(sh, ("DIM", "CENTER", "CUTTING")), set()
    lo, hi = np.minimum(S[:, :2], S[:, 2:]), np.maximum(S[:, :2], S[:, 2:])
    for (x, y, r), a in turns.items():
        c = np.array((x, y))
        through = [((hi[:, 1 - i] - lo[:, 1 - i] < 0.01) & (abs(lo[:, 1 - i] - c[1 - i]) < 0.1) & (lo[:, i] < c[i] - 0.4) & (hi[:, i] > c[i] + 0.4)).any() for i in (0, 1)]
        if a > 359 and not all(through):
            out.add((x, y))
    return out


def _in_one(p, q, near):
    """Two lines in one line, or two arcs of one circle, with this much between them."""
    if isinstance(p, Arc) or isinstance(q, Arc):
        return isinstance(p, Arc) and isinstance(q, Arc) and math.hypot(p.cx - q.cx, p.cy - q.cy) < 0.3 and abs(p.r - q.r) < near
    dx, dy = p.x2 - p.x1, p.y2 - p.y1
    return max(abs(dx * (y - p.y1) - dy * (x - p.x1)) for x, y in ((q.x1, q.y1), (q.x2, q.y2))) < near * math.hypot(dx, dy)


def _left_out(sh, v):
    """How many axes, pitch circles and threads the detail v lacks, although its view shows them inside the circle that is enlarged."""
    b, (x0, y0) = v["body"], v["origin"]
    x, y, r = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, (b[2] - b[0]) / 2
    of = lambda w, layer: [p for p in sh.prims if getattr(p, "layer", "") == layer and p.of.split("/")[0] == w["name"]]
    for w in sh.views:
        k, (x1, y1) = v["scale"] / w["scale"], w["origin"]
        X, Y = lambda q: x0 + (q - x1) * k, lambda q: y0 + (q - y1) * k           # from the paper of the view to that of the detail
        if w is v or not any(isinstance(p, Arc) and math.dist((X(p.cx), Y(p.cy), p.r * k), (x, y, r)) < 0.3 for p in of(w, "DIM")):
            continue
        large = lambda p: replace(p, cx=X(p.cx), cy=Y(p.cy), r=p.r * k) if isinstance(p, Arc) else replace(p, x1=X(p.x1), y1=Y(p.y1), x2=X(p.x2), y2=Y(p.y2))
        n = 0
        for layer, least, near in (("CENTER", 5.0, 0.3), ("THREAD", 1.0, 0.3 + THREAD_GAP * k)):         # an axis runs a few mm past the hole, whatever the scale
            have = of(v, layer)
            n += sum(not any(_in_one(piece, q, near) for q in have) for p in of(w, layer) for piece in within(large(p), x, y, r, least * k))
        return n
    return 0


def check_sheet(sh, opts):
    out = []

    def add(level, rule, msg):
        out.append(dict(sheet=sh.number, title=sh.title, page=sh.meta.get("sheet_no"), level=level, rule=rule, message=msg))
    x0, y0, x1, y1 = sh.frame

    # ---- legibility
    texts = [(p, bounds([p])) for p in sh.prims if isinstance(p, Text)]
    body = [(p, b) for p, b in texts if p.role not in ("zone",)]
    for p, b in body:
        if b[0] < x0 - .1 or b[1] < y0 - .1 or b[2] > x1 + .1 or b[3] > y1 + .1:
            add("error", "inside-frame", f"text {p.s!r} runs outside the border")
        bad = [c for c in p.s if not supported(c)]
        if bad:
            add("warning", "glyphs", f"text {p.s!r} has characters the drawing font lacks: {''.join(bad)}")
    note = [(p, b) for p, b in body if p.role in ("dim", "note", "balloon", "datum", "label", "section")]
    for i in range(len(note)):
        for j in range(i):
            (p, a), (q, b) = note[i], note[j]
            if rects_hit(a, b, -0.35):
                add("error", "text-overlap", f"{p.s!r} overlaps {q.s!r}")
    for p, b in note:
        if p.role != "note" and p.h < 1.8:
            add("error", "text-height", f"text {p.s!r} is only {p.h:.1f} mm high")

    # ---- layout
    items = [(v["name"], v["bbox"]) for v in sh.views] + list(sh.blocks)
    for i in range(len(items)):
        n, b = items[i]
        if b[0] < x0 - .6 or b[1] < y0 - .6 or b[2] > x1 + .6 or b[3] > y1 + .6:
            add("error", "inside-frame", f"{n} runs outside the border")
        for j in range(i):
            m, c = items[j]
            if rects_hit(b, c, -0.8):
                add("error", "block-overlap", f"{n} overlaps {m}")
    if not any(abs(sh.scale - s) < 1e-6 for s in SCALES):
        add("warning", "standard-scale", f"scale {sh.scale:g} is not a standard scale")
    elif not any(abs(sh.scale - s) < 1e-6 for s in usable_scales(opts.standard)) and opts.scale == "auto" and \
            not ((opts.parts.get(sh.meta.get("part")) or {}).get("plan") or {}).get("scale"):
        add("warning", "standard-scale", f"scale {sh.scale:g} is standard, but not one of the recommended ones")
    marks = Counter(p.s for p, _ in texts if p.role in ("section", "dim"))
    for v in sh.views:                                   # the reader has to find where a section, a detail or an arrow view belongs
        m = re.match(r"(SECTION|DETAIL|VIEW) ([A-Z])\b", v.get("label") or "")
        if m and marks[m[2]] < (2 if m[1] == "SECTION" else 1):
            add("error", "view-letters", f"{m[0]} has no {'cutting line with two letters' if m[1] == 'SECTION' else 'letter'} on another view")
    vs = {v["name"]: v for v in sh.views}
    f = vs.get("front")
    if f:
        for n, k in (("top", 0), ("bottom", 0), ("left", 1), ("right", 1)):
            if n in vs and (abs(vs[n]["origin"][k] - f["origin"][k]) > .01 or vs[n]["scale"] != f["scale"]):
                add("error", "view-alignment", f"{n} view is not aligned with the front view")
        third = opts.projection == "third"
        for n, k, sg in (("top", 1, 1), ("bottom", 1, -1), ("right", 0, 1), ("left", 0, -1)):
            if n in vs:
                d = (vs[n]["body"][k] + vs[n]["body"][k + 2] - f["body"][k] - f["body"][k + 2]) / 2
                if d * sg * (1 if third else -1) <= 0:
                    add("error", "projection", f"{n} view is on the wrong side for {opts.projection}-angle projection")

    if sh.meta.get("kind") == "part" and sh.views:
        big = max(max(v["body"][2] - v["body"][0], v["body"][3] - v["body"][1]) for v in sh.views if v["name"] in vs and v["name"] != "iso")
        if big < 18:
            add("error", "view-size", f"the largest view is only {big:.0f} mm on paper: use a larger scale or sheet")
        elif big < 0.09 * sh.size[0]:
            add("warning", "view-size", f"the largest view is only {big:.0f} mm on paper: consider a larger sheet")
    if sh.meta.get("lanes", 0) > 9:
        add("error", "crowding", f"{sh.meta['lanes']} stacked dimension lines on one side of a view")
    ends = segments(sh, ("HATCH",)).reshape(-1, 1, 2)
    if len(ends):
        B = np.array([v["body"] for v in sh.views])
        if not ((ends > B[:, :2] - .5) & (ends < B[:, 2:] + .5)).all(2).any(1).all():
            add("error", "hatching", "hatch lines run outside of their view")
    geo = segments(sh, ("VISIBLE",))
    n = len(specks(sh.prims, SPECK))
    if n:
        add("warning", "stray-line", f"{plural(n, 'speck')} of outline too short to show anything")
    if sh.meta.get("kind") == "part" and not sh.meta.get("limited"):
        for v in sh.views:                               # a full circle is a bore, a boss or the outline of a round part
            name = (v["label"] or f"the {v['name']} view").split("\n")[0]
            n = 0 if v["name"] == "iso" else len(_unmarked(sh, v["body"]))
            if n:
                add("warning", "centre-marks", f"{plural(n, 'circle')} without a centre mark in {name}")
            n = _left_out(sh, v) if v["name"].startswith("detail ") else 0
            if n:
                add("warning", "centre-marks", f"{name} leaves out {n} of the axes and threads that its view shows there")
    if sh.meta.get("kind") == "part":
        cut = (sh.meta.get("plan") or {}).get("sections") or {}
        for v in sh.views:
            if not (v.get("label") or "").startswith("SECTION") and v["name"] not in cut:
                continue
            b, at = v["body"], ends.reshape(-1, 4)
            H = at[((at[:, :2] > [b[0] - .5, b[1] - .5]) & (at[:, :2] < [b[2] + .5, b[3] + .5])).all(1)]
            if not len(H):
                add("error", "empty-section", f"{v['label'] or 'the ' + v['name'] + ' view'} shows no cut face: the hatching is missing")
            n = _through(H, geo)
            if n:
                add("error", "line-in-section", f"{plural(n, 'outline')} run across the hatching of {v['label'] or 'the ' + v['name'] + ' view'}")
    thin = segments(sh, ("DIM",))
    boxes = [(p, b) for p, b in note if p.role != "section"] + [(p, b) for p, b in body if p.role == "tag"]
    R = max((p.r for p in sh.prims if isinstance(p, Arc) and p.layer == "TABLE" and p.fill), default=0)
    for p, _ in boxes:                                   # nothing runs into the circle of a balloon; its own leader ends at the rim
        if p.role == "balloon" and len(thin):
            c, d = np.array((p.x, p.y + p.h / 2)), thin[:, 2:] - thin[:, :2]
            u = np.clip(((c - thin[:, :2]) * d).sum(1) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
            if (np.hypot(*(thin[:, :2] + d * u[:, None] - c).T) < R - 0.4).any():
                add("warning", "text-on-line", f"a thin line runs into balloon {p.s}")
    half = lambda p: {"balloon": R * 0.7, "datum": p.h * 0.875}.get(p.role)  # nor into the frame of a datum
    boxes = [(p, (p.x - half(p), p.y + p.h / 2 - half(p), p.x + half(p), p.y + p.h / 2 + half(p)) if half(p) else b) for p, b in boxes]
    slant = [(p, b) for p, b in boxes if p.rot % 90]
    boxes = [(p, b) for p, b in boxes if not p.rot % 90]
    for p, _ in slant:                                   # text along a sloping dimension line: look at it square on
        t = math.radians(p.rot)
        turn = np.array([(math.cos(t), -math.sin(t)), (math.sin(t), math.cos(t))])
        x0_, y0_, x1_, y1_ = bounds([Text(0, 0, p.s, p.h, p.anchor, 0, p.role)])
        box = np.array([(x0_ + .3, y0_ + .45, x1_ - .3, y1_ - .3)])
        for S, level, rule, say in ((geo, "error", "text-on-geometry", f"{p.s!r} sits on the outline of the part"),
                                    (thin, "warning", "text-on-line", f"a thin line runs through {p.s!r}")):
            if len(S) and _hits((S[:, :2] - (p.x, p.y)) @ turn, (S[:, 2:] - (p.x, p.y)) @ turn, box).any():
                add(level, rule, say)
    if boxes:
        R = np.array([(b[0] + .3, b[1] + .45, b[2] - .3, b[3] - .3) if not p.rot else (b[0] + .3, b[1] + .3, b[2] - .45, b[3] - .3) for p, b in boxes])
        for k, n in enumerate(_hits(geo[:, :2], geo[:, 2:], R).sum(0)):
            if n:
                add("error", "text-on-geometry", f"{boxes[k][0].s!r} sits on the outline of the part")
        for k, n in enumerate(_hits(thin[:, :2], thin[:, 2:], R).sum(0)):
            if n and boxes[k][0].role != "balloon":
                add("warning", "text-on-line", f"a thin line runs through {boxes[k][0].s!r}")

    # ---- leaders
    L = [l for l in sh.leaders]
    cross = sum(segs_cross(a[0], a[1], b[0], b[1]) for i, a in enumerate(L) for b in L[:i])
    if cross:
        add("warning", "leaders-cross", f"{cross} pair(s) of leaders cross")
    over = sum(segs_cross(a[0], a[1], b, c) for a in L for b, c in sh.dimlines)
    if over:
        add("warning", "leaders-cross", f"{over} dimension line(s) are crossed by a leader")
    drawn = segments(sh, ("VISIBLE", "SMOOTH", "HIDDEN", "THREAD"))
    lost = [t for t in {l[0] for l in L if l[2] == "note"} if not len(drawn) or _gap(t, drawn) > 0.6]
    if lost:
        add("error", "leader-target", f"{plural(len(lost), 'leader')} end where the view shows no line: "
            + ", ".join(f"x {a:.0f} y {b:.0f} mm" for a, b in sorted(lost)))
    D = np.array([(*a, *b) for a, b in sh.dimlines], float).reshape(-1, 4)
    n = int(np.triu(_crosses(D[:, :2], D[:, 2:], D)).sum())
    if n:
        add("warning", "dimensions-cross", f"{n} pair(s) of dimension lines cross")
    near = _close_lanes(D, DIM_STEP_TIGHT - 0.1)
    if near:
        add("warning", "dimension-spacing", f"{len(near)} pair(s) of dimension lines are only {min(near):.1f} mm apart")

    tight = [g for g in _along(D, geo) if g < DIM_CLEAR]
    if tight:
        add("error" if min(tight) < 1 else "warning", "dimension-on-outline", f"{plural(len(tight), 'dimension line')} too close to an outline: {min(tight):.1f} mm")

    # ---- dimensions
    seen = Counter((d["axis"], d["value"], d["view"], tuple(d.get("at") or ())) for d in sh.dims if d["kind"] == "linear")
    for (ax, v, view, _), n in seen.items():             # equal sizes at two different places are two sizes
        if n > 1:
            add("warning", "duplicate-dimension", f"{ax} {v:g} is given {n} times in the {view} view")
    have = [(d["axis"], d["value"]) for d in sh.dims]
    for ax, val, what in sh.meta.get("required", []):
        if not any(a == ax and abs(v - val) < 6e-3 for a, v in have):
            add("error" if not sh.meta.get("limited") else "warning", "dimension-missing", f"no dimension for {what} {ax} {val:g}")
    if sh.meta.get("limited"):
        n = Counter(q["what"] for q in sh.meta.get("no_size", []))
        add("warning", "limited-dimension", "complex shape: the sheet refers to the CAD model"
            + (f" for {sum(n.values())} item(s): " + ", ".join(plural(k, w) for w, k in n.most_common()) if n else "")
            + ". Issue the STEP file with the drawing")
    for u in sh.meta.get("unplaced", []):
        add("warning", "needs-view", f"given as a note, because there is no view or no room for it: {u}")
    for u in sh.meta.get("buried", []):
        add("warning", "needs-view", f"hidden in every view, a section would show it: {u}")
    for u in sh.meta.get("unseen", []):
        add("warning", "needs-view", f"no view shows the true shape of a sloping or round wall: a section across {u['axis']} at {u['at']:g} would")
    for t in sh.meta.get("notes", []):
        if re.match(r"UNMARKED [A-Z ]+:.*(,| TO )", t):
            add("warning", "unclear-size", f"the note gives several sizes and does not say which belongs where: {t}")
    if sh.meta.get("kind") == "part" and opts.datums and not sh.datums:
        add("warning", "datums", "no flat or cylindrical surface was suitable as a datum")
    plan = sh.meta.get("plan") or {}
    want = {**plan.get("datums", {}), **plan.get("round_datums", {}), **({"A": 0} if plan.get("axis_datum") else {})}
    lost = sorted(set(want) - set(sh.datums)) if opts.datums else []
    if lost:
        add("warning", "datums", f"datum {', '.join(lost)} belongs to a surface that no view shows")
    dup = [k for k, n in Counter(sh.datums).items() if n > 1]
    if dup:
        add("error", "datums", f"datum letter used twice: {', '.join(dup)}")

    # ---- tolerances: what was approved is on the sheet, and nothing else is
    written = [p.s for p, _ in body if p.role in ("dim", "table")]
    wanted = sh.meta.get("tolerances", [])
    have_ids = {q.get("id") for q in sh.meta.get("features", [])}
    on_sheet, exact = {*sh.datums}, sh.meta.get("exact", {})
    for q in wanted:
        if not any(q["text"] in t for t in written):
            what = "the part has no such feature" if q["feature"] not in have_ids and not q["feature"].startswith("length:") else \
                "no dimension between these two places" if q["feature"].startswith("length:") else "no view shows it, or no room"
            add("error", "tolerance-missing", f"approved, but not on the sheet: {q['text']} for {q['feature']} ({what})")
        lost = [L for L in q["datums"] if L not in on_sheet]
        if lost:
            add("error", "tolerance-datum", f"{q['text']} refers to datum {', '.join(lost)}, which is not on this sheet")
    by_hand = sh.meta.get("hand") or {}
    for t in written:
        if t in by_hand.get("texts", ()):                # the person has typed this one, see edit.py
            continue
        rest = t
        for q in sorted(wanted, key=lambda q: -len(q["text"])):
            rest = rest.replace(q["text"], "")
        if exact:                                        # boxed sizes belong to a position tolerance
            rest = re.sub(r"│([^│]*)│", r"\1", rest)
        if TOLERANCE.search(rest):
            add("error", "tolerance-not-approved", f"{t!r} carries a tolerance that nobody has approved")
    for q in sh.dims:
        places, held = (sh.meta.get(k, {}).get(q.get("axis"), ()) for k in ("exact", "held"))
        if not q.get("span") or "│" in q["text"] or not any(abs(v - w) < 6e-3 for v in q["span"] for w in places):
            continue
        if not exact_size(q["span"], places, held):
            if not TOLERANCE.search(q["text"]):
                add("warning", "position-datum", f"{q['text']} leads from an edge to holes with a position tolerance that does not refer to this edge. "
                                                 "So the general tolerance holds here. Name the edge as a datum in the frame if the holes have to be exact from it")
        else:
            add("warning", "tolerance-exact", f"{q['text']} leads to a hole with a position tolerance and has a tolerance of its own. One of the two is too much")

    # ---- changes by hand
    gone = [q["name"].removeprefix("the size ").removeprefix("the note ") for q in by_hand.get("removed", ()) if q["size"]]
    if gone:
        add("warning", "taken-off", f"{plural(len(gone), 'size')} taken off by hand, so the sheet does not say {'it' if len(gone) == 1 else 'them'} any more: {', '.join(gone[:12])}")
    for old, new in by_hand.get("reworded", ()):
        add("warning", "reworded", new if old == "notes" else f"written by hand: {new!r}. The model gave {old!r}")
    for _, t in by_hand.get("lost", ()):
        add("error", "edit-lost", f"{t}. This change could not be done again: repeat it, or forget it")

    # ---- title block
    if sh.meta.get("kind") == "part" and not sh.meta.get("material"):
        add("warning", "material", "material is not specified")
    said = " ".join([str(sh.meta.get("finish") or "")] + sh.meta.get("notes", [])).upper()
    if sh.meta.get("kind") == "part" and re.search(COATED, str(sh.meta.get("finish") or "").upper()) and not re.search(r"(BEFORE|AFTER|PRIOR TO) ", said):
        add("warning", "coating", "a coating is given, but not whether the sizes apply before or after it. Set the option `coating`")
    if sh.meta.get("kind") == "part" and not opts.general_tolerance:
        add("warning", "general-tolerance", "no general tolerance is given, so sizes without one of their own are open")
    if not opts.drawn_by or not opts.company:
        add("warning", "title-block", "company or drawn-by field is empty")
    for i in sh.issues:
        add("error" if "no room for" in i and "balloon" not in i else "warning", "layout", i)
    return out


def check_set(sheets, asm, opts):
    """Per-sheet checks, agreement between the sheets, and copies of a part in the same place."""
    return [f for s in sheets for f in check_sheet(s, opts)] + agreement(sheets, asm.parts, opts) + same_place(asm)


def _of_set(level, rule, msg):
    return dict(sheet="SET", title="", page=None, level=level, rule=rule, message=msg)


def agreement(sheets, parts, opts):
    """Do the parts list, the balloons and the detail sheets say the same? parts: anything with id, item, name and kind."""
    out = []
    add = lambda *a: out.append(_of_set(*a))
    nums = Counter(s.number + str(s.meta.get("sheet_no")) for s in sheets)
    for n, k in nums.items():
        if k > 1:
            add("error", "sheet-number", f"sheet number {n} is used {k} times")
    if any(s.bom for s in sheets):
        listed = Counter(i for s in sheets for i in s.bom)
        for p in parts:
            if listed[p.item] != 1:
                add("error", "parts-list", f"item {p.item} ({p.name}) appears {listed[p.item]} times in the parts list")
        if any(s.meta.get("expect_balloons") for s in sheets):
            seen = {b for s in sheets for b in s.balloons}
            for p in parts:
                if p.item not in seen:
                    add("warning", "balloons", f"item {p.item} ({p.name}) has no balloon: it is hidden in the exploded view")
            for b in seen - {p.item for p in parts}:
                add("error", "balloons", f"balloon {b} has no parts list row")
    if opts.part_sheets:
        drawn = {s.meta.get("part") for s in sheets}
        for p in parts:
            if p.kind == "make" and p.id not in drawn:
                add("error", "detail-missing", f"{p.name} is a made part without a detail drawing")
    return out


def same_place(asm):
    out, place = [], Counter((i.part.id, *(round(i.trsf.Value(r, c), 3) + 0.0 for r in (1, 2, 3) for c in (1, 2, 3, 4))) for i in asm.instances)
    for p in asm.parts:
        n = sum(k - 1 for (pid, *_), k in place.items() if pid == p.id)
        if n:
            out.append(_of_set("warning", "same-place", f"item {p.item} ({p.name}) lies {n} time(s) exactly on another copy of itself: check the model and the quantity"))
    return out
