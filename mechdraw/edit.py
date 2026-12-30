"""Changes that a person makes to a finished set by hand: move, take off, add, reword.

    sheets.json.gz  the sheets as the generator made them, with the numbers that every mark is made from (marks.py)
    edits.json      what the person has changed. `apply` lays it over the sheets, and drawing the set again does the same

Nobody draws an outline here, and nobody types a size: outlines come from the solid, and a size that is added runs between places of the
drawn part, so its number is measured. Words around a number, notes and tolerances are the person's own. What a change does to a sheet
is told by the checker (qa.py), and a change that no longer finds its place is reported, never dropped.
"""
from __future__ import annotations

import dataclasses
import functools
import gzip
import json
import math
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from . import marks
from .canvas import Arc, Image, Line, Poly, Sheet, Text, bounds, shift, supported
from .files import put_in_place
from .frame import notes_block, parts_list, revision_block, title_block
from .projection import FRAMES
from .standards import mass_sum, mass_text
from .tolerances import TOLERANCE, TYPED, deviations, exact_size, size_text

FILE, STORE = "edits.json", "sheets.json.gz"
SIZES = ("linear", "ordinate", "aligned", "angle")
WORDS = ("before", "after", "tol", "ref")                # what may stand around a number
MAY = {**dict.fromkeys(SIZES, ("move", "gone", *WORDS)), "note": ("move", "gone", "lines"), "text": ("move", "gone", "lines"), "datum": ("move", "gone"),
       "balloon": ("move", "gone"), "tag": ("move",), "label": ("move",), "axis": ("gone",), "notes": ("move", "lines"), "revisions": ("rows",), "block": ("move",),
       "view": ("move", "gone"), "title": (), "parts": ()}
NEW = {"linear": ("dir", "p", "r", "off", "c"), "aligned": ("p", "r", "off", "c"), "round": ("at", "radius", "as", "g"), "angle": ("lines", "c"),
       "note": ("at", "g", "lines"), "text": ("at", "lines"), "axis": ("p", "r"), "cross": ("at", "radius")}
NEAR = 5e-3                                              # mm on the part: how well a stored place has to meet the drawn one
KINDS = {"L": Line, "P": Poly, "A": Arc, "T": Text, "I": Image}


# ------------------------------------------------------------------- the sheets as they were made
def key(sh, before=()):
    """Name of a sheet that stays the same when the set is drawn again: the id of the part, or its kind with a number. before: the keys used so far."""
    k = sh.meta.get("part") or sh.meta.get("kind") or "sheet"
    return next(i for i in (k, *(f"{k}:{n}" for n in range(2, 999))) if i not in before)


def keyed(sheets):
    out = {}
    for s in sheets:
        out[key(s, out)] = s
    return out


def _flat(o):
    """For json: numbers of numpy and sets."""
    return o.item() if hasattr(o, "item") else list(o) if isinstance(o, (set, frozenset)) else str(o)


def _pack(sh):
    import base64
    prims = []
    for p in sh.prims:
        k = next(k for k, c in KINDS.items() if isinstance(p, c))
        v = [getattr(p, f.name) for f in dataclasses.fields(p)]
        if k == "I":
            v[4] = base64.b64encode(p.png).decode()
        prims.append([k, *v])
    return {f.name: getattr(sh, f.name) for f in dataclasses.fields(sh)} | dict(prims=prims)


def _unpack(d):
    import base64
    prims = []
    for k, *v in d["prims"]:
        if k == "I":
            v[4] = base64.b64decode(v[4])
        elif k == "P":
            v[0] = [tuple(q) for q in v[0]]
        elif k == "L" and v[5]:
            v[5] = tuple(v[5])
        prims.append(KINDS[k](*v))
    pair = lambda rows: [tuple(tuple(q) if isinstance(q, list) else q for q in r) for r in rows]
    return Sheet(**d | dict(prims=prims, leaders=pair(d["leaders"]), dimlines=pair(d["dimlines"]), blocks=pair(d["blocks"]), size=tuple(d["size"]), frame=tuple(d["frame"])))


def store(out, sheets, name, parts, found):
    """parts: rows of the manifest with `volume` and `cad`, what the CAD file says itself. found: findings that only the model can give."""
    f = Path(out) / STORE
    data = json.dumps(dict(version=1, name=name, parts=parts, found=found, sheets=[_pack(s) for s in sheets]), default=_flat, separators=(",", ":"))
    t = f.with_suffix(".tmp")
    t.write_bytes(gzip.compress(data.encode(), 5))
    put_in_place(t, f)


def base(out):
    """What `store` has written: SimpleNamespace(name, parts, found, sheets). Do not change it: it is shared."""
    f = Path(out) / STORE
    if not f.is_file():
        raise ValueError("This set was drawn by an older version of Mechdraw, which did not save what the editor needs. Draw it again first")
    return _base(f, f.stat().st_mtime_ns)


@functools.lru_cache(4)
def _base(f, _):
    d = json.loads(gzip.decompress(f.read_bytes()))
    return SimpleNamespace(name=d["name"], parts=d["parts"], found=d["found"], sheets=[_unpack(s) for s in d["sheets"]])


def editable(out):
    return (Path(out) / STORE).is_file()


# ------------------------------------------------------------------- the list of changes
def load(out):
    f = Path(out) / FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else dict(version=1, sheets={})


def save(out, edits):
    f = Path(out) / FILE
    edits = dict(version=1, sheets={k: v for k, v in edits["sheets"].items() if v.get("changes") or v.get("added")})
    if not edits["sheets"]:
        f.unlink(missing_ok=True)
        return edits
    t = f.with_suffix(".tmp")
    t.write_text(json.dumps(edits, indent=1, ensure_ascii=False), encoding="utf-8")
    put_in_place(t, f)
    return edits


def _need(ok, msg):
    if not ok:
        raise ValueError(msg)


def _numbers(v, n=None):
    return isinstance(v, (list, tuple)) and (n is None or len(v) == n) and all(type(q) in (int, float) and math.isfinite(q) and abs(q) < 1e5 for q in v)


def _said(t, most=200):
    _need(isinstance(t, str) and len(t) <= most, f"A text may have at most {most} characters")
    odd = "".join(sorted({c for c in t if not supported(c)}))
    _need(not odd, f"The drawing font has no {' '.join(odd)}")
    return t


def check_change(kind, c):
    """Is this change of a thing of this kind well formed? ValueError says what is wrong."""
    _need(isinstance(c, dict), "A change has to be an object")
    odd = set(c) - set(MAY.get(kind, ())) - ({"from"} if "move" in c else set())
    _need(not odd, f"{', '.join(sorted(odd))} cannot be changed on {THINGS.get(kind, 'this')}")
    _need("move" not in c or _numbers(c["move"], 2), "move takes two numbers: to the right and up, in millimetres")
    _need("from" not in c or _numbers(c["from"], 2), "from takes two numbers")
    _need(all(isinstance(c.get(k, False), bool) for k in ("gone", "ref")), "gone and ref are true or false")
    for k in ("before", "after", "tol"):
        _said(c.get(k, ""), 40)
    if "lines" in c:
        _need(isinstance(c["lines"], list) and len(c["lines"]) <= 40, "lines takes a list of texts")
        [_said(t) for t in c["lines"]]
        _need(kind == "notes" or any(t.strip() for t in c["lines"]), "A note without words cannot be seen. Remove it instead")
    if "rows" in c:
        _need(isinstance(c["rows"], list) and 1 <= len(c["rows"]) <= 20 and all(isinstance(r, list) and len(r) == 4 for r in c["rows"]), "rows takes 1 to 20 rows of four texts")
        [_said(t, 60) for r in c["rows"] for t in r]


def check(change):
    """One sheet of the list of changes: {"changes": {id: change}, "added": [...]}. The kinds are looked up when it is applied."""
    _need(isinstance(change, dict) and set(change) <= {"changes", "added"}, "The changes of a sheet have the parts `changes` and `added`")
    _need(isinstance(change.get("changes", {}), dict) and all(isinstance(c, dict) for c in change.get("changes", {}).values()), "changes has to be an object of objects")
    added = change.get("added", [])
    _need(isinstance(added, list) and len(added) <= 500, "added has to be a list")
    for a in added:
        _need(isinstance(a, dict) and a.get("kind") in NEW, f"New things are of the kinds {', '.join(NEW)}")
        kind, must = a["kind"], NEW[a["kind"]]
        _need(isinstance(a.get("id"), str) and re.fullmatch(r"new:[\w-]{1,20}", a["id"]) and isinstance(a.get("view"), str), "A new thing needs an id such as new:1, and a view")
        _need(all(k in a for k in must), f"A new {kind} needs {', '.join(must)}")
        odd = set(a) - {"id", "kind", "view", *must, *(WORDS if kind in (*SIZES, "round") else ())}
        _need(not odd, f"A new {kind} has no {', '.join(sorted(odd))}")
        _need(all(_numbers(a[k], 2) for k in ("p", "r", "at", "g") if k in must) and all(_numbers([a[k]]) for k in ("off", "radius") if k in must), "The places of a new thing are numbers")
        _need(kind not in ("linear", "aligned") or _numbers([a["c"]]), "c has to be a number")
        _need(kind != "linear" or a["dir"] in ("h", "v"), "dir is h or v")
        _need(kind != "round" or a["as"] in ("dia", "rad"), "as is dia or rad")
        _need(kind != "angle" or _numbers(a["c"], 2) and isinstance(a["lines"], list) and len(a["lines"]) == 2 and all(_numbers(q, 4) for q in a["lines"]), "An angle needs two lines")
        check_change({"round": "linear", "cross": "axis"}.get(kind, kind), {k: v for k, v in a.items() if k in WORDS or k == "lines" and kind != "angle"})
    _need(len({a["id"] for a in added}) == len(added), "Two new things have the same id")
    return change


# --------------------------------------------------------------------------- places on the part
def measurable(sh, view):
    """Sizes are measured in the views of a part. Pictures show it aslant, and in an assembly the lines end where another part begins."""
    return sh.meta.get("kind") == "part" and view != "iso"


def places(sh, view):
    """What a size can start from in this view: (points [(x, y, what)], circles [(x, y, r, from, to)], lines [(x1, y1, x2, y2)]), in millimetres of
    the part from the origin of the view. Only outlines count, seen or hidden: no hatching, and no thread, which is drawn by a rule."""
    memo = sh.__dict__.setdefault("_places", {})
    if view in memo:
        return memo[view]
    v = next(v for v in sh.views if v["name"] == view)
    (ox, oy), s = v["origin"], v["scale"]
    P = lambda x, y: (round((x - ox) / s, 5), round((y - oy) / s, 5))
    pts, circles, lines = {}, {}, {}
    ring = None
    if view.startswith("detail"):                        # where the circle of a detail cuts a line, the part does not end
        b = v["body"]
        ring = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, (b[2] - b[0]) / 2)

    def end(x, y, what):
        if not ring or abs(math.hypot(x - ring[0], y - ring[1]) - ring[2]) > 0.05:
            pts.setdefault(P(x, y), what)
    for p in sh.prims:
        if p.of != view or getattr(p, "layer", None) not in ("VISIBLE", "HIDDEN", "SMOOTH"):
            continue
        if isinstance(p, Line):
            end(p.x1, p.y1, "corner"), end(p.x2, p.y2, "corner")
            lines[(*P(p.x1, p.y1), *P(p.x2, p.y2))] = True
        elif isinstance(p, Poly) and not p.fill:
            end(*p.pts[0], "corner"), end(*p.pts[-1], "corner")
        elif isinstance(p, Arc) and not p.fill:
            c = (*P(p.cx, p.cy), round(p.r / s, 5))
            full = p.a1 - p.a0 >= 359.99
            circles.setdefault(c, []).append([p.a0, p.a1])
            for t in (0, 90, 180, 270):
                if full or (t - p.a0) % 360 <= p.a1 - p.a0:
                    end(p.cx + p.r * math.cos(math.radians(t)), p.cy + p.r * math.sin(math.radians(t)), "side of a circle")
            if not full:
                for t in (p.a0, p.a1):
                    end(p.cx + p.r * math.cos(math.radians(t)), p.cy + p.r * math.sin(math.radians(t)), "corner")
    for x, y, _ in circles:
        pts[x, y] = "centre"
    for x0, y0, x1, y1 in lines:
        pts.setdefault((round((x0 + x1) / 2, 5), round((y0 + y1) / 2, 5)), "middle")
    memo[view] = ([(*p, w) for p, w in pts.items()], [(*c, *_whole(arcs)) for c, arcs in circles.items()], list(lines))
    return memo[view]


def _whole(arcs):
    """One arc from the pieces of a circle: the first piece, or all round when the pieces add up to it."""
    return (0, 360) if sum(b - a for a, b in arcs) > 359 else max(arcs, key=lambda q: q[1] - q[0])


def _place(sh, view, p):
    """The exact place on the part that is meant by p."""
    x, y, _ = min(places(sh, view)[0], key=lambda q: math.dist(q[:2], p), default=(1e9, 1e9, ""))
    _need(math.dist((x, y), p) < NEAR, "no corner, centre or middle of a line is there any more")
    return x, y


def _circle(sh, view, at, r):
    c = min(places(sh, view)[1], key=lambda q: math.dist(q[:2], at) + abs(q[2] - r), default=None)
    _need(c and math.dist(c[:2], at) + abs(c[2] - r) < NEAR, "this circle is not there any more")
    return c


# --------------------------------------------------------------------------- words around a number
def _join(before, t, after):
    before, after = before.strip(), after.strip()
    if before:
        t = before + ("" if re.search(r"(^|\s)(S?Ø|S?R|□|M|\()$", before) else " ") + t
    return t + ("" if not after or after[0] in "°)/\"'" else " ") + after


def tolerance(value, typed, units, angle=False, places=0):
    """What follows a size for the text that a person has typed: ±0.1, +0.1/-0.05, H7, m. On a sheet in inches, limits are in inches."""
    typed = typed.strip()
    if angle:
        _need(re.fullmatch(r"±\s*\d*\.?\d+°?", typed), f"{typed!r}: an angle takes a tolerance such as ±0.5")
        return " " + typed.replace(" ", "").rstrip("°") + "°"
    m = TYPED.fullmatch(typed)
    if units == "in" and m:
        up, lo = sorted((float(m[1]), -float(m[1])) if m[1] else (float(m[2]), float(m[3])), reverse=True)
        _need(up > lo, f"{typed!r}: the upper and the lower limit are equal")
        _need(up - lo <= max(0.08, 0.2 * value / 25.4), f"{typed!r} is wider than the size allows")
        n = max(len(k.partition(".")[2]) for k in re.findall(r"\d*\.?\d+", typed))
        return " " + deviations(up * 25.4, lo * 25.4, units, max(n, places))      # as many decimals as the size itself
    return size_text("length", value, typed, units)


def reword(q, c, opts, angle=False):
    """The text of a size with the words of the person around it. Returns (text, whether it now has a tolerance that the person has typed)."""
    t, tol = q["t"], (c.get("tol") or "").strip()
    if "ref" in c and t.startswith("(") and t.endswith(")"):
        t = t[1:-1]
    if tol:
        _need(not TOLERANCE.search(t), f"{t} has a tolerance from the review already. Change it there")
        t += tolerance(q["dims"][0]["value"], tol, opts.units, angle, opts.decimals)
    t = _join(c.get("before") or "", t, c.get("after") or "")
    return (f"({t})" if c.get("ref") else t), bool(TOLERANCE.search(t) and not TOLERANCE.search(q["t"]))


# --------------------------------------------------------------------------- new things
def _axis_of(view, level):
    """(axis of the part, sign) along a level or upright size, or None in a view that has a frame of its own."""
    f = FRAMES.get(view.split("#")[0])
    if not f or view.startswith("iso"):
        return None
    w = f[1 if level else 2]
    k = max(range(3), key=lambda i: abs(w[i]))
    return "xyz"[k], w[k]


def create(sh, a, opts, h):
    """The kind and the numbers of a mark for one entry of `added`, in millimetres on paper from the origin of its view."""
    from .view import fmt
    view, kind, s = a["view"], a["kind"], 1.0
    if view:
        v = next((v for v in sh.views if v["name"] == view), None)
        _need(v, f"the sheet has no {view} view any more")
        s = v["scale"]
    on_paper = lambda p: (p[0] * s, p[1] * s)
    if kind == "text":
        return "text", dict(x=a["at"][0], y=a["at"][1], lines=a["lines"], h=h)
    _need(view, "this belongs into a view")
    if kind == "note":
        p, g = on_paper(a["at"]), (a["at"][0] * s + a["g"][0], a["at"][1] * s + a["g"][1])
        edge = any(_off_line(l, a["at"]) * s < 0.3 for l in places(sh, view)[2]) or any(abs(math.dist(c[:2], a["at"]) - c[2]) * s < 0.3 for c in places(sh, view)[1])
        return "note", dict(at=p, r=0, on=None, tip=p, g=g, sh=math.copysign(marks.SHOULDER, a["g"][0] or 1), lines=a["lines"], h=h, lead="note" if edge else "surface", datum=None, dims=[])
    _need(measurable(sh, view), "sizes and centre lines can be added in the views of a part, not in a picture and not on an assembly")
    entry = lambda axis, value, text, k, **more: dict(axis=axis, value=round(value, 3), text=text, view=view, kind=k) | more
    if kind == "axis":
        p, r = (on_paper(_place(sh, view, a[k])) for k in ("p", "r"))
        L = math.dist(p, r)
        _need(L > 0.5, "the two places are the same")
        ux, uy = (r[0] - p[0]) / L * 2.5, (r[1] - p[1]) / L * 2.5
        return "axis", dict(lines=[[p[0] - ux, p[1] - uy, r[0] + ux, r[1] + uy]])
    if kind == "cross":
        x, y, r, *_ = _circle(sh, view, a["at"], a["radius"])
        x, y, R = x * s, y * s, r * s + 2
        return "axis", dict(lines=[[x - R, y, x + R, y], [x, y - R, x, y + R]])
    if kind == "round":
        x, y, r, a0, a1 = _circle(sh, view, a["at"], a["radius"])
        c, R, g = (x * s, y * s), r * s, a["g"]
        value, mark = (2 * r, "Ø") if a["as"] == "dia" else (r, "R")
        q = dict(at=c, r=R, on=None if a1 - a0 > 359 else [[a0, a1]], tip=c, g=(c[0], c[1]), sh=math.copysign(marks.SHOULDER, g[0] or 1), h=h, lead="note", datum=None, t=mark + fmt(value, opts))
        q["dims"] = [entry(mark, value, q["t"], "callout")]
        q["t"], typed = reword(q, a, opts)
        q = marks.MOVE["note"](q | dict(lines=[q["t"]]), *g)
        _need(tuple(q["tip"]) != c, "the note stands on the line that it points at")
        return "note", q | dict(typed=typed)
    if kind == "angle":
        (x0, y0, x1, y1), (x2, y2, x3, y3) = (_line(sh, view, q) for q in a["lines"])
        d1, d2 = (x1 - x0, y1 - y0), (x3 - x2, y3 - y2)
        det = d1[0] * d2[1] - d1[1] * d2[0]
        _need(abs(det) > 1e-6 * math.hypot(*d1) * math.hypot(*d2), "the two lines are parallel: give their distance instead")
        t = ((x2 - x0) * d2[1] - (y2 - y0) * d2[0]) / det
        at = (x0 + t * d1[0], y0 + t * d1[1])
        deg = lambda d: math.degrees(math.atan2(d[1], d[0]))
        cx, cy = a["c"]
        want, r = deg((cx, cy)), max(8.0, math.hypot(cx, cy) - 1.2 - h)
        legs = sorted({round(deg(d) + k, 9) % 360 for d in (d1, d2) for k in (0, 180)})      # the four directions around the corner
        lo = max((v for v in legs if v <= want % 360), default=legs[-1] - 360)
        hi = min((v for v in legs if v > want % 360), default=legs[0] + 360)
        t = f"{fmt(hi - lo, SimpleNamespace(units='mm', decimals=2))}°"
        q = dict(at=on_paper(at), a=lo, b=hi, r=r, c=(at[0] * s + cx, at[1] * s + cy), t=t, h=h, dims=[entry("°", hi - lo, t, "angle")])
        q["t"], typed = reword(q, a, opts, True)
        return "angle", q | dict(typed=typed)
    p, r = (_place(sh, view, a[k]) for k in ("p", "r"))
    if kind == "aligned":
        value = math.dist(p, r)
        _need(value > 1e-3, "the two places are the same")
        q = dict(p=on_paper(p), r=on_paper(r), off=a["off"], c=0.0, h=h, t=fmt(value, opts))
        q["dims"] = [entry("aligned", value, q["t"], "aligned")]
        q["t"], typed = reword(q, a, opts)
        along = (r[0] - p[0]) / value * a["c"], (r[1] - p[1]) / value * a["c"]
        return "aligned", marks.MOVE["aligned"](q, *along) | dict(typed=typed)
    hor = a["dir"] == "h"
    (a0, fa), (b0, fb) = sorted((q if hor else q[::-1]) for q in (p, r))
    foot = (p[1] if hor else p[0]) * s                   # off is measured from the first place
    value = b0 - a0
    _need(value > 1e-3, "the two places have no distance in this direction")
    way = _axis_of(view, hor)
    span = tuple(sorted((round(a0 * way[1], 6), round(b0 * way[1], 6)))) if way else None
    t, axis = fmt(value, opts), way[0] if way else ("level" if hor else "upright")
    if span and exact_size(span, *((sh.meta.get(k) or {}).get(axis, ()) for k in ("exact", "held"))):
        t = f"│{t}│"                                     # it leads to a hole with a position tolerance
    q = dict(hor=hor, asme=opts.standard == "ASME", a=a0 * s, b=b0 * s, fa=fa * s, fb=fb * s, y=foot + a["off"], c=(a0 + b0) / 2 * s, t=t, h=h)
    q["dims"] = [entry(axis, value, t, "linear", at=(round(a0 * s, 1), round(b0 * s, 1)), span=span)]
    q["t"], typed = reword(q, a, opts)
    return "linear", marks.MOVE["linear"](q, *((a["c"], 0) if hor else (0, a["c"]))) | dict(typed=typed)


def _off_line(l, p):
    x0, y0, x1, y1 = l
    dx, dy = x1 - x0, y1 - y0
    t = min(1, max(0, ((p[0] - x0) * dx + (p[1] - y0) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x0 + t * dx - p[0], y0 + t * dy - p[1])


def _line(sh, view, l):
    far = lambda q: min(math.dist(q[:2], l[:2]) + math.dist(q[2:], l[2:]), math.dist(q[:2], l[2:]) + math.dist(q[2:], l[:2]))
    q = min(places(sh, view)[2], key=far, default=None)
    _need(q and far(q) < 2 * NEAR, "one of the two lines is not there any more")
    return q


# --------------------------------------------------------------------------- laying the changes over a sheet
def _shifts(sh, changes):
    """How far each view goes. The views around the front view stay in line with it and go where it goes."""
    own = {v["name"]: tuple((changes.get(v["name"]) or {}).get("move") or (0.0, 0.0)) for v in sh.views}
    out, (fx, fy) = {}, own.get("front", (0.0, 0.0))
    for v in sh.views:
        n, (dx, dy) = v["name"], own[v["name"]]
        out[n] = (fx, fy) if n == "front" else (fx, fy + dy) if n in ("top", "bottom") else (fx + dx, fy) if n in ("left", "right") else \
            (fx + dx, fy + dy) if n == "back" else (dx, dy)
    return out


def anchored(sh, change):
    """The change, with `from` next to every `move`: where the mark stood, from its place on the part. See marks.stand."""
    kinds, out = {i["id"]: i for i in sh.items}, {}
    for i, c in (change.get("changes") or {}).items():
        at = marks.stand(kinds[i]["kind"], kinds[i]["q"]) if i in kinds and "move" in c and "from" not in c and kinds[i]["kind"] in marks.DRAW else None
        out[i] = c | {"from": [round(v, 6) for v in at]} if at else c
    return change | dict(changes=out)


def _digits(lines):
    return Counter(re.findall(r"\d*\.?\d+", " ".join(lines)))


def _block(sh, item, c, opts):
    """A block of the sheet, made again with other words. Returns (primitives, blocks, numbers)."""
    q, t = item["q"], dataclasses.replace(sh, prims=[], blocks=[], items=[], meta={})
    if item["kind"] == "notes":
        lines = [k for k in c["lines"] if k.strip()]
        _need(len(lines) >= q["flags"], "the first notes belong to a triangle on the drawing and have to stay")
        if lines:
            notes_block(t, q["x"], q["ytop"], lines, q["h"], q["width"], q["flags"])
            old, new = q["blocks"][0][1], t.blocks[0][1]
            if old[1] - sh.frame[1] < 20:                # notes at the foot of the sheet grow upward
                up = old[1] - new[1]
                t.prims, t.blocks = [shift(p, 0, up) for p in t.prims], [(n, (b[0], b[1] + up, b[2], b[3] + up)) for n, b in t.blocks]
        q = q | dict(lines=lines)
    else:
        revision_block(t, opts, c["rows"])
        q = q | dict(rows=c["rows"])
    for p in t.prims:
        p.of = item["id"]
    return t.prims, t.blocks, q


def apply(sh, change, opts):
    """The sheet with these changes. `sh` stays as it is. What was done, and what found no place, is in `meta["hand"]`."""
    ch, added = change.get("changes") or {}, change.get("added") or []
    hand = dict(moved=0, added=0, worded=0, removed=[], reworded=[], texts=[], lost=[])
    out = dataclasses.replace(sh, prims=[], views=[], dims=[d for d in sh.dims if d["kind"] == "table"], leaders=[], dimlines=[], balloons=[], blocks=[], datums=[], issues=list(sh.issues),
                              meta=sh.meta | dict(hand=hand), items=[])
    out.__dict__.pop("_places", None)
    if not ch and not added:
        return dataclasses.replace(sh, meta=sh.meta | dict(hand=hand))
    items, views = {i["id"]: i for i in sh.items}, {v["name"]: v for v in sh.views}
    for i, c in ch.items():
        if i not in items and i not in views:
            hand["lost"].append((i, f"a change of {_name_of_id(i)}"))
        elif i in views and (set(c) - {"move", "gone"} or c.get("gone") and i != "iso" or not _numbers(c.get("move", [0, 0]), 2)):
            raise ValueError(f"The {i} view can be moved here. Which views a sheet has is a matter of its plan")
    shifts = _shifts(sh, ch)
    off = {n for n, c in ch.items() if n in views and c.get("gone") and n == "iso"}
    by, touched = {}, set(off) | {n for n in views if shifts[n] != (0.0, 0.0)}
    for p in sh.prims:
        by.setdefault(p.of, []).append(p)
    was = dict(datums=Counter(), balloons=Counter())
    where = {}                                           # dimension: how far its line has moved, for the datum symbol that stands on it

    def facts(m, d):
        out.dims += m.dims
        out.datums += m.datums
        out.balloons += m.balloons
        out.leaders += [((a[0] + d[0], a[1] + d[1]), (b[0] + d[0], b[1] + d[1]), k) for a, b, k in m.leaders]
        out.dimlines += [((a[0] + d[0], a[1] + d[1]), (b[0] + d[0], b[1] + d[1])) for a, b in m.dimlines]

    rows = (ch.get("revisions") or {}).get("rows")       # the letter in the title block is the one of the last row
    try:
        check_change("revisions", dict(rows=rows) if rows else {})
    except ValueError:
        rows = None

    def mark(item, q, view, prims=None, new=False):
        """Put one mark on the sheet. prims: as they were, when nothing in it has changed."""
        o, d = views[view]["origin"] if view else (0.0, 0.0), shifts.get(view, (0.0, 0.0))
        at, m = (o[0] + d[0], o[1] + d[1]), marks.DRAW[item["kind"]](q)
        if prims is None:
            touched.add(view)
            prims = [shift(p, *at) for p in m.prims]
            for p in prims:
                p.of = item["id"]
        elif d != (0.0, 0.0):
            prims = [shift(p, *d) for p in prims]
        out.add(*prims)
        facts(m, at)
        if not view:
            out.blocks.append(("a text", bounds(prims)))
        out.items.append(item | dict(q=q) | (dict(new=True) if new else {}))

    for of, prims in by.items():
        item = items.get(of)
        if item is None:                                 # the border, or the outlines of a view
            if of not in off:
                d = shifts.get(of, (0.0, 0.0))
                out.add(*(prims if d == (0.0, 0.0) else (shift(p, *d) for p in prims)))
            continue
        q, kind, view, c = item["q"], item["kind"], item["view"], dict(ch.get(of) or {})
        if view in off:
            continue
        try:
            check_change(kind, c)
        except ValueError as e:
            hand["lost"].append((of, f"a change of {name(item)}: {e}"))
            c = {}
        move, was_at = tuple(c.pop("move", (0.0, 0.0))), c.pop("from", None)
        if was_at and kind in marks.DRAW:                # the generator has it somewhere else now
            now = marks.stand(kind, q)
            move = tuple(0.0 if abs(d) < 1e-5 else d for d in (move[k] + was_at[k] - now[k] for k in (0, 1)))
        if kind not in marks.DRAW:                       # title block, notes, tables
            blocks = q.get("blocks") or []
            if kind == "title" and rows and rows[-1][0] != opts.revision:
                t = dataclasses.replace(sh, prims=[], blocks=[], items=[], meta={})
                title_block(t, dataclasses.replace(opts, revision=rows[-1][0], date=opts.date or q["info"]["date"]), q["info"] | {k: sh.meta[k] for k in ("sheet_no", "sheets")})
                prims, blocks = t.prims, t.blocks
                for p in prims:
                    p.of = of
            if "lines" in c or "rows" in c:
                old = q.get("lines") or []
                try:
                    prims, blocks, q = _block(sh, item, c, opts)
                except ValueError as e:
                    hand["lost"].append((of, f"a change of {name(item)}: {e}"))
                    c = {}
                hand["worded"] += bool(c)
                if kind == "notes" and c:
                    out.meta["notes"] = q["lines"]
                    if _digits(old) - _digits(q["lines"]):
                        hand["reworded"].append(("notes", "the notes have lost " + ", ".join(sorted(_digits(old) - _digits(q["lines"])))))
            hand["moved"] += move != (0.0, 0.0)
            out.add(*(prims if move == (0.0, 0.0) else (shift(p, *move) for p in prims)))
            out.blocks += [(n, (b[0] + move[0], b[1] + move[1], b[2] + move[0], b[3] + move[1])) for n, b in blocks]
            out.items.append(item | dict(q=q))
            continue
        before = marks.DRAW[kind](q)
        for k in was:
            was[k].update(getattr(before, k))
        host = q.get("host") and f"{view}/{q['host']}"
        if c.pop("gone", False) or host and (ch.get(host) or {}).get("gone"):
            hand["removed"].append(dict(kind=kind, name=name(item), size=kind in SIZES or kind == "note" and bool(q["dims"] or _digits(q["lines"]))))
            touched.add(view)
            continue
        old = q
        if host in where:
            q = q | dict(p=(q["p"][0] + where[host][0], q["p"][1] + where[host][1]))
        try:
            if kind in SIZES and c:
                t, typed = reword(q, c, opts, kind == "angle")
                q = q | dict(t=t, dims=[d | dict(text=t) for d in q["dims"]])
                hand["texts"] += [t] * typed
                hand["worded"] += 1
            elif "lines" in c:
                lines = [k for k in c["lines"] if k.strip()]
                new = " ".join(lines)
                if _digits(q["lines"]) - _digits(lines):
                    hand["reworded"].append((" ".join(q["lines"]), new))
                if TOLERANCE.search(new) and not TOLERANCE.search(" ".join(q["lines"])):
                    hand["texts"] += lines
                q = q | dict(lines=lines, dims=[d | dict(text=new) for d in q["dims"]])
                hand["worded"] += 1
        except ValueError as e:
            hand["lost"].append((of, f"a change of {name(item)}: {e}"))
        if move != (0.0, 0.0) and kind in marks.MOVE:
            q = marks.MOVE[kind](q, *move)
            hand["moved"] += 1
            if kind == "linear":
                where[of] = (0.0, q["y"] - old["y"]) if q["hor"] else (q["y"] - old["y"], 0.0)
        mark(item, q, view, prims if q is old else None)
    h = next((p.h for p in sh.prims if isinstance(p, Text) and p.role == "dim"), None) or next((i["q"]["h"] / 0.9 for i in sh.items if i["kind"] == "notes"), 3.5)
    for a in added:
        try:
            _need(a["view"] not in off, "its view has been taken off the sheet")
            kind, q = create(sh, a, opts, h)
        except ValueError as e:
            hand["lost"].append((a["id"], f"{NAMES[a['kind']]} that was added by hand: {e}"))
            continue
        if q.pop("typed", False) or kind == "note" and TOLERANCE.search(" ".join(q["lines"])):
            hand["texts"] += q.get("lines") or [q["t"]]
        for d in q.get("dims") or []:
            d["text"] = q["t"]
        mark(dict(id=a["id"], kind=kind, view=a["view"]), q, a["view"], new=True)
        hand["added"] += 1
    for v in sh.views:
        d, n = shifts[v["name"]], v["name"]
        if n in off:
            hand["removed"].append(dict(kind="view", name="the picture of the part", size=False))
            continue
        hand["moved"] += bool((ch.get(n) or {}).get("move"))
        to = lambda b: (b[0] + d[0], b[1] + d[1], b[2] + d[0], b[3] + d[1])
        own = {i["id"] for i in out.items if i["view"] == n} | {n}
        out.views.append(v if n not in touched else v | dict(origin=(v["origin"][0] + d[0], v["origin"][1] + d[1]), body=to(v["body"]),
                                                             bbox=bounds([p for p in out.prims if p.of in own])))
    for k in was:                                        # letters that stand in a table and not at a symbol
        getattr(out, k).extend((Counter(getattr(sh, k)) - was[k]).elements())
    return out


# --------------------------------------------------------------------------- names for people
NAMES = {"linear": "a size", "ordinate": "a size", "aligned": "a size", "round": "a diameter or radius", "angle": "an angle", "note": "a note", "text": "a text", "axis": "a centre line",
         "cross": "a centre mark"}
THINGS = NAMES | {"datum": "a datum", "balloon": "a balloon", "tag": "a hole tag", "label": "a title", "notes": "the notes", "revisions": "the revision table", "block": "a table",
                  "title": "the title block", "parts": "the parts list", "view": "a view"}


def name(item):
    q, k = item["q"], item["kind"]
    if k in SIZES:
        return f"the size {q['t']}"
    if k == "note" and q.get("t"):                       # a diameter or radius that somebody has added
        return f"the size {q['lines'][0]}"
    if k in ("note", "text"):
        return f"the {k} {' '.join(q['lines'])[:40]!r}" if q.get("lead") != "detail" else f"the letter of detail {q['lines'][0]}"
    return {"datum": lambda: f"datum {q['letter']}", "balloon": lambda: f"balloon {q['n']}", "tag": lambda: f"the hole tag {q['t']}", "label": lambda: f"the title {q['t']}",
            "axis": lambda: "a centre line", "notes": lambda: "the notes", "title": lambda: "the title block", "revisions": lambda: "the revision table", "parts": lambda: "the parts list",
            "block": lambda: "the hole table"}[k]()


def _name_of_id(i):
    view, _, rest = i.partition("/")
    kind, _, what = rest.partition(":")
    says = {"dim": "a size", "ord": "a size", "along": "a size", "angle": "an angle", "note": "the note", "axis": "a centre line", "tag": "the hole tag", "label": "the title"}
    return f"{says.get(kind, kind or view)}{' ' + what if kind in ('note', 'tag', 'label', 'datum', 'balloon') else ''}{f' in the {view} view' if rest else ''}"


# --------------------------------------------------------------------------- what stands in the title block
TITLE = ("company", "project", "drawn_by", "checked_by", "approved_by", "date", "revision", "surface_finish", "general_tolerance")      # options for the whole set
OF_PART = ("name", "material", "finish")


def retitle(b, opts):
    """The stored sheets with the title blocks, parts lists and revision tables that these options give. Returns (sheets, parts)."""
    parts = []
    for p in b.parts:
        o = opts.parts.get(p["id"]) or {}
        parts.append(p | {k: str(o.get(k) or p["cad"][k]).upper() for k in OF_PART})
    by, out = {p["id"]: p for p in parts}, []
    for sh in b.sheets:
        info = next(i for i in sh.items if i["kind"] == "title")["q"]["info"]
        p, dated = by.get(sh.meta.get("part")), dataclasses.replace(opts, date=opts.date or info["date"])
        if p:
            info = info | dict(title=p["name"], material=p["material"], finish=p["finish"] or opts.default_finish, mass=mass_text(p["volume"], p["material"], opts.units))
        elif info["kind"] == "assembly":
            info = info | dict(mass=mass_sum([(q["volume"], q["material"], q["qty"]) for q in parts], opts.units))
        new = dataclasses.replace(sh, title=info["title"], prims=[], blocks=[], items=[], meta=dict(sh.meta))
        fresh = {}
        for i in sh.items:
            if i["kind"] in ("title", "parts", "revisions"):
                t = dataclasses.replace(new, prims=[], blocks=[], items=[], meta=new.meta if i["kind"] == "title" else {})
                if i["kind"] == "title":
                    title_block(t, dated, info | {k: sh.meta[k] for k in ("sheet_no", "sheets")})
                    new.meta["kind"] = sh.meta["kind"]   # an exploded view has the title block of an assembly
                elif i["kind"] == "revisions":
                    revision_block(t, dated)
                else:
                    rows = {q["item"]: [q["item"], q["qty"], q["number"], q["name"], q["material"] or ("PURCHASED" if q["kind"] == "buy" else "")] for q in parts}
                    parts_list(t, i["q"]["x"], i["q"]["y"], [rows.get(r[0], r) for r in i["q"]["rows"]], i["q"]["up"])
                for q in t.prims:
                    q.of = i["id"]
                fresh[i["id"]] = t
        done = set()
        for q in sh.prims:
            if q.of not in fresh:
                new.prims.append(q)
            elif q.of not in done:
                done.add(q.of)
                new.prims += fresh[q.of].prims
        new.items = [dict(fresh[i["id"]].items[0], id=i["id"]) if i["id"] in fresh else i for i in sh.items]
        new.blocks = [q for i in new.items if "blocks" in i["q"] for q in i["q"]["blocks"]]
        out.append(new)
    return out, parts
