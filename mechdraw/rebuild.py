"""Proof of a detail sheet: somebody who has only the sheet builds the part again, and the result is compared with the model.

    pack     what the reader gets: pictures of the sheet and the words printed on it. No model, no list of features, no volume
    read     the numbers that are printed on the sheet, and sums written with them
    build    a solid from a list of steps. Every size in it must be printed on the sheet or be worked out from printed ones
    compare  the two solids: volume, surface, and where they differ

The reader can be any AI model (ai/rebuilder.py), an agent in a terminal, or a person. It says what to build, never how large
something is without naming the printed number. So a size that is missing on the sheet cannot be made up unnoticed.
"""
from __future__ import annotations

import ast
import functools
import hashlib
import itertools
import json
import math
import re
from pathlib import Path

import numpy as np

from .files import put_in_place

FILE = "rebuild.json"                                    # the results, next to the drawings
AXES = "xyz"
PLANE = {"x": (1, 2), "y": (0, 2), "z": (0, 1)}          # the two directions of a profile across an axis, in the order x, y, z
FREE = (0, 90, 180, 360)                                 # a datum, right angles and a full turn need no dimension
FUNCTIONS = dict(sin=lambda v: math.sin(math.radians(v)), cos=lambda v: math.cos(math.radians(v)), tan=lambda v: math.tan(math.radians(v)),
                 asin=lambda v: math.degrees(math.asin(v)), acos=lambda v: math.degrees(math.acos(v)), atan=lambda v: math.degrees(math.atan(v)), sqrt=math.sqrt)
MOST_STEPS, MOST_COPIES = 200, 500


GUIDE = """You get one sheet of a part drawing and nothing else. Build the part again from this sheet alone, as a workshop would that has never seen the model.
Your steps are built by a program and compared with the real part: volume, surface and position of every feature. That shows whether the sheet is complete and right, so the point is to find out what the sheet says, not to end up with a nice part.

Numbers
- Every number must be printed on the sheet, or be worked out from printed ones. Write the sum, not its result: "96/2", "62-14", "-(124-100)/2". sqrt, sin, cos, tan, asin, acos and atan (degrees) work too.
- All numbers are in the unit of the sheet. Only a metric thread such as M8 X 1.25 is in millimetres on every sheet: write its d and pitch as printed.
- Free are only 0 for the point where you start, 90, 180 and 360, and the 2 in a half or a double. The program refuses every other number that is not printed.
- Never measure the picture, never estimate, never add what is usual for such a part. A size that the sheet does not give goes into "missing", in words, with the feature it belongs to. Then leave that feature out, or build it as far as the sheet goes.
- What a sheet shows without a number holds as drawn: symmetry about a centre line, faces in one line, right angles, bodies on one axis, tangent arcs. Name in "missing" what cannot be decided.

Views
- Work in one frame: in the FRONT view x points right, y points up and z points at you. Zero may lie anywhere. The corner or axis where most dimensions start is a good place.
- The symbol in the title block says how the views are arranged. FIRST ANGLE: the view from the left stands to the right of the front view, the view from the right to its left, the view from the top below it. THIRD ANGLE: the view from the right stands to its right, from the left to its left, from the top above it.
- In the view from the right, z points left. In the view from the left, z points right. In the view from the top, z points down the sheet. In the view from the bottom, z points up.
- The arrows of a cutting line show in which direction you look at the section. A section can stand in the place of a view.
- Signs: Ø diameter, R radius, ↧ depth, ⌴ counterbore, ⌵ countersink, 4X four times, PCD diameter of the circle through the hole centres, EQ SP evenly spaced, THRU all the way through. A number in brackets is a repetition for reference. M8 X 1.25 is a thread: diameter and pitch.

Steps, built one after the other into a single solid. Empty text means that a field is not used.
- op: add, cut, or keep (what both have in common), each with a shape. Or round, bevel (a radius or a chamfer on edges).
- what: the feature in a few words, and the view where you read it.
- axis: x, y or z, the direction across the profile, or the axis of the hole or the turned body.
- a and b are the two other directions in the order x, y, z: along z they are x and y, along y they are x and z, along x they are y and z.
- shape extrude: from and to along the axis. profile is a list of closed outlines, first the outer one, then openings in it.
    kind polygon: points in order, each with a, b and r, the radius of that corner or empty.
    kind circle: one point and d.
    kind hull: a tight belt around circles, each point with its radius r. Two equal circles make a slot. A point without r is a sharp corner of the belt, so a circle and two points make an arm with tangent sides.
- shape revolve: a polygon with a along the axis and b the radius. at holds the centre of the axis, if it is not 0, 0.
- shape hole: at lists the centres. from is the end where the drill enters, to is the other end. d. For a thread d is its diameter and pitch its pitch. cbore_d and cbore_depth, csk_d and csk_angle lie at the end "from". tip is the angle of a pointed bottom, only if the sheet gives it.
- copies: repeats the shape. circle: count copies about the axis through a, b, spread over step degrees (360 for a full circle). line: count copies, step apart along the axis. mirror: about the plane at step across the axis.
- turn: turns the shape by angle degrees about the axis through a, b before it is copied, against the clock when the axis points at you.
- round and bevel: size, for bevel also angle (45 if empty), and edges: those on which x, y or z has the value given. along keeps only straight edges in that direction, d only circles of that diameter, side "outer" only the outline of a face, "inner" only the openings in it and "corner" only inside corners, where a fillet lies. They work on what is there at that point, so chamfer an outline before you drill the holes.
"""
EXAMPLE = {"steps": [
    {"what": "Plate, front view and thickness", "op": "add", "shape": "extrude", "axis": "z", "from": "0", "to": "12",
     "profile": [{"kind": "polygon", "points": [{"a": "0", "b": "0", "r": "8"}, {"a": "80", "b": "0", "r": "8"}, {"a": "80", "b": "50", "r": "8"}, {"a": "0", "b": "50", "r": "8"}]}]},
    {"what": "4 x Ø9 with counterbore", "op": "cut", "shape": "hole", "axis": "z", "from": "12", "to": "0", "d": "9", "cbore_d": "15", "cbore_depth": "5",
     "at": [{"a": "10", "b": "10"}], "copies": [{"kind": "line", "axis": "x", "count": "2", "step": "80-2*10"}, {"kind": "line", "axis": "y", "count": "2", "step": "50-2*10"}]}],
    "missing": []}


# ------------------------------------------------------------------------ numbers on the sheet
def words(sh):
    """Every text on a sheet that says something about the part: [[text, x, y]]. Border, title block and revisions do not."""
    from .canvas import Text
    out = []
    rev = [b for n, b in sh.blocks if "rev" in n.lower()]
    for t in sh.prims:
        if isinstance(t, Text) and t.role not in ("tb", "tb-label", "zone") and t.s.strip() and not any(a - 1 <= t.x <= c + 1 and b - 1 <= t.y <= d + 1 for a, b, c, d in rev):
            out.append([t.s, round(t.x, 1), round(t.y, 1)])
    return out


def read(texts):
    """({size: where it is printed}, {number of equal features}). Tolerances, classes of fit and roughness are no sizes."""
    sizes, counts = {}, set()
    for s in texts:
        if re.match(r"\s*(SCALE|SECTION|VIEW|DETAIL)\b", s) or re.match(r"│[^\d│Ø]", s):
            continue                                     # a title, or the frame of a geometrical tolerance
        t = re.sub(r"^\s*\d+\. ", "", s)                 # number of a note
        for n in re.findall(r"^\(?(\d+)X\b|\b(\d+)(?= EACH| PLACES)", t):
            counts.add(int(n[0] or n[1]))
        t = re.sub(r"^\(?\d+X\b|\b\d+(?= EACH| PLACES)", "", t)
        t = re.sub(r"\bR[az] ?\d*\.?\d+|[+\-±−]\s*\d*\.?\d+|\b(?!(?:S?R|M|C|G|W)\d)[A-Za-z]{1,2}\d{1,2}\b", " ", t)
        for n in re.findall(r"\d*\.?\d+", t):
            sizes.setdefault(round(float(n), 6), s)
    return sizes, counts


class Sums:
    """Works out what the reader wrote, such as "(124-100)/2", and refuses every number that is not on the sheet."""

    def __init__(self, texts, unit=1.0):
        self.sizes, self.counts = read(texts)
        self.used, self.unit = set(), unit

    def __call__(self, text, what, default=None):
        """A length in mm. unit: how many of them the numbers on the sheet stand for, 25.4 on a sheet in inches."""
        return self.plain(text, what, default) * self.unit

    def plain(self, text, what, default=None):
        """An angle, or the size of a metric thread, which is in mm on every sheet."""
        text = str(text if text is not None else "").strip()
        if not text:
            if default is None:
                raise ValueError(f"{what} is missing")
            return default
        try:
            tree = ast.parse(text.replace("°", "").replace(",", "."), mode="eval").body
            return float(self._value(tree, what))
        except (SyntaxError, ZeroDivisionError, OverflowError, RecursionError, MemoryError):
            raise ValueError(f"{what}: {text[:60]!r} is not a sum of numbers") from None

    def _value(self, n, what, factor=False):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            v = round(float(n.value), 6)
            if v in self.sizes:
                self.used.add(v)
            elif not (v in FREE or factor and (v == 2 or v in self.counts)):
                raise ValueError(f"{what}: {n.value:g} is not printed on the sheet")
            return v
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return (-1 if isinstance(n.op, ast.USub) else 1) * self._value(n.operand, what)
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            times = isinstance(n.op, (ast.Mult, ast.Div))
            a, b = self._value(n.left, what, isinstance(n.op, ast.Mult)), self._value(n.right, what, times)
            return a + b if isinstance(n.op, ast.Add) else a - b if isinstance(n.op, ast.Sub) else a * b if isinstance(n.op, ast.Mult) else a / b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCTIONS and len(n.args) == 1 and not n.keywords:
            try:
                return FUNCTIONS[n.func.id](self._value(n.args[0], what))
            except ValueError as e:
                raise e if "sheet" in str(e) else ValueError(f"{what}: {n.func.id} has no value there") from None
        raise ValueError(f"{what}: only numbers, + - * / ( ), sqrt, sin, cos, tan, asin, acos and atan can be used")

    def count(self, text, what):
        v = str(text or "").strip()
        if not v.isdigit() or not 1 <= int(v) <= MOST_COPIES:
            raise ValueError(f"{what}: {v!r} is not a number of copies")
        if int(v) > 2 and int(v) not in self.counts and float(v) not in self.sizes:
            raise ValueError(f"{what}: the number {v} is not printed on the sheet")
        return int(v)


# --------------------------------------------------------------------------------- outlines
def _corner(p, q, r, radius, what):
    """The start, middle and end of the arc that rounds corner q."""
    a, b = p - q, r - q
    la, lb = np.linalg.norm(a), np.linalg.norm(b)
    if min(la, lb) < 1e-6:
        raise ValueError(f"{what}: two points of the outline are the same")
    a, b = a / la, b / lb
    half = math.acos(max(-1, min(1, float(a @ b)))) / 2
    if half < 1e-3 or half > math.pi / 2 - 1e-4:
        raise ValueError(f"{what}: there is no corner to round at one of the points")
    t = radius / math.tan(half)
    if t > min(la, lb) + 1e-6:
        raise ValueError(f"{what}: a corner radius of {radius:g} does not fit between its neighbours")
    m = (a + b) / np.linalg.norm(a + b)
    return q + a * t, q + m * (radius / math.sin(half) - radius), q + b * t


def _hull(circles, what):
    """The outline that a tight belt around some circles takes, as segments."""
    C, R = np.array([c for c, _ in circles]), np.array([r for _, r in circles])
    ang = np.linspace(0, 2 * math.pi, 7200, endpoint=False)
    active = np.argmax(np.stack([np.cos(ang), np.sin(ang)], 1) @ C.T + R, axis=1)
    order = [int(active[0])]
    for i in active[1:]:
        if i != order[-1]:
            order.append(int(i))
    if len(order) > 1 and order[0] == order[-1]:
        order.pop()
    if len(order) < 2:
        raise ValueError(f"{what}: one circle lies inside the others")
    leave, enter = {}, {}
    for k, i in enumerate(order):
        j = order[(k + 1) % len(order)]
        d = C[j] - C[i]
        L = np.linalg.norm(d)
        u = d / L
        side, along = np.array([u[1], -u[0]]), (R[i] - R[j]) / L      # going round to the left, the belt runs on the right
        n = u * along + side * math.sqrt(max(0, 1 - along ** 2))
        leave[k], enter[(k + 1) % len(order)] = C[i] + n * R[i], C[j] + n * R[j]
    out = []
    for k, i in enumerate(order):
        p, q = enter[k], leave[k]
        a, b = (math.atan2(*(v - C[i])[::-1]) for v in (p, q))
        m = a + ((b - a) % (2 * math.pi)) / 2
        out += [("arc", p, C[i] + R[i] * np.array([math.cos(m), math.sin(m)]), q)] * int(R[i] > 0) + [("line", q, enter[(k + 1) % len(order)])]
    return out


def outline(loop, num, what):
    """One closed outline as segments in the plane of the profile: ("line", p, q), ("arc", p, middle, q) or ("circle", centre, radius)."""
    kind, pts = loop.get("kind", "polygon"), loop.get("points") or []
    P = [np.array([num(p.get("a"), f"{what}, point {i} a"), num(p.get("b"), f"{what}, point {i} b")]) for i, p in enumerate(pts, 1)]
    if kind == "circle":
        d = num(loop.get("d"), f"{what}, diameter")
        if len(P) != 1 or d <= 0:
            raise ValueError(f"{what}: a circle needs one point, its centre, and d")
        return [("circle", P[0], d / 2)]
    R = [num(p.get("r"), f"{what}, point {i} r", 0.0) for i, p in enumerate(pts, 1)]
    if kind == "hull":
        if len(P) < 2 or max(R) <= 0 or min(R) < 0:
            raise ValueError(f"{what}: a hull needs at least two points and a radius r for each circle")
        return _hull(list(zip(P, R)), what)
    if kind != "polygon" or len(P) < 3:
        raise ValueError(f"{what}: an outline is a polygon with at least three points, a circle or a hull")
    ends = [_corner(P[i - 1], q, P[(i + 1) % len(P)], R[i], what) if R[i] > 0 else (q, None, q) for i, q in enumerate(P)]
    out = []
    for i, (a, m, b) in enumerate(ends):
        if m is not None:
            out.append(("arc", a, m, b))
        n = ends[(i + 1) % len(ends)][0]
        d = P[(i + 1) % len(P)] - P[i]
        if (n - b) @ d < -1e-6:
            raise ValueError(f"{what}: two corner radii overlap")
        if np.linalg.norm(n - b) > 1e-6:
            out.append(("line", b, n))
    return out


def _wire(segments, put):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
    w = BRepBuilderAPI_MakeWire()
    pt = lambda q: gp_Pnt(*map(float, put(q)))
    for kind, *s in segments:
        if kind == "circle":
            o, a, b = (np.array(put(s[0] + np.array(d))) for d in ((0, 0), (1, 0), (0, 1)))
            w.Add(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(*o), gp_Dir(*np.cross(a - o, b - o))), float(s[1]))).Edge())
        elif kind == "line":
            w.Add(BRepBuilderAPI_MakeEdge(pt(s[0]), pt(s[1])).Edge())
        else:
            w.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(pt(s[0]), pt(s[1]), pt(s[2])).Value()).Edge())
    if not w.IsDone():
        raise ValueError("the outline is not closed")
    return w.Wire()


# --------------------------------------------------------------------------------- building
def _volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    v, a = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, v)
    BRepGProp.SurfaceProperties_s(shape, a)
    return v.Mass(), a.Mass()


def _faced(loops, put):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeFix import ShapeFix_Face
    f = BRepBuilderAPI_MakeFace(_wire(loops[0], put), True)
    for q in loops[1:]:
        f.Add(_wire(q, put))
    if not f.IsDone():
        raise ValueError("the outline is not flat and closed")
    fix = ShapeFix_Face(f.Face())
    fix.FixOrientation()
    fix.Perform()
    if not BRepCheck_Analyzer(fix.Face()).IsValid():
        raise ValueError("the outline crosses itself")
    return fix.Face()


def _place(ax, along, a, b):
    q = [0.0, 0.0, 0.0]
    q[ax], q[PLANE[AXES[ax]][0]], q[PLANE[AXES[ax]][1]] = along, a, b
    return q


def _axis(ax, a=0.0, b=0.0):
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    d = [0, 0, 0]
    d[ax] = 1
    return gp_Ax1(gp_Pnt(*_place(ax, 0.0, a, b)), gp_Dir(*d))


def _solid(step, num, what, bore=None):
    """The body of one step before it is copied: a list of shapes."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Vec
    ax = AXES.find(step.get("axis") or "?")
    if ax < 0:
        raise ValueError(f"{what}: axis must be x, y or z")
    kind = step.get("shape")
    if kind == "extrude":
        lo, hi = num(step.get("from"), f"{what}, from"), num(step.get("to"), f"{what}, to")
        if abs(hi - lo) < 1e-6:
            raise ValueError(f"{what}: from and to are the same")
        loops = [outline(q, num, f"{what}, outline {i}") for i, q in enumerate(step.get("profile") or [], 1)]
        if not loops:
            raise ValueError(f"{what}: profile is missing")
        d = [0.0, 0.0, 0.0]
        d[ax] = hi - lo
        return [BRepPrimAPI_MakePrism(_faced(loops, lambda q: _place(ax, lo, *q)), gp_Vec(*d)).Shape()]
    at = [(num(p.get("a"), f"{what}, centre {i} a"), num(p.get("b"), f"{what}, centre {i} b")) for i, p in enumerate(step.get("at") or [], 1)]
    if kind == "revolve":
        c = at[0] if at else (0.0, 0.0)
        loops = [outline(q, num, f"{what}, outline {i}") for i, q in enumerate(step.get("profile") or [], 1)]
        if not loops or len(at) > 1:
            raise ValueError(f"{what}: a revolved body needs a profile and one centre")
        if min(min(s[1][1] - s[2], s[1][1]) if s[0] == "circle" else min(float(v[1]) for v in s[1:]) for q in loops for s in q) < -1e-9:
            raise ValueError(f"{what}: b is a radius in a revolved profile, so it cannot be negative")
        return [BRepPrimAPI_MakeRevol(_faced(loops, lambda q: _place(ax, q[0], c[0] + q[1], c[1])), _axis(ax, *c)).Shape()]
    if kind != "hole":
        raise ValueError(f"{what}: shape must be extrude, revolve or hole")
    lo, hi, d = num(step.get("from"), f"{what}, from"), num(step.get("to"), f"{what}, to"), (num.plain if step.get("pitch") else num)(step.get("d"), f"{what}, d")
    if not at or abs(hi - lo) < 1e-6 or d <= 0:
        raise ValueError(f"{what}: a hole needs centres (at), a diameter d, and from and to that differ")
    if step.get("pitch"):
        d = d - num.plain(step["pitch"], f"{what}, pitch")     # a tapped hole is drilled to about this size
        if d <= 0:
            raise ValueError(f"{what}: the pitch is larger than the thread")
    s, out = 1 if hi > lo else -1, []
    for n, c in enumerate(at):
        r = (bore or {}).get(n, d) / 2
        P = [(lo, 0.0)]
        if step.get("cbore_d"):
            R, deep = num(step["cbore_d"], f"{what}, cbore_d") / 2, num(step.get("cbore_depth"), f"{what}, cbore_depth")
            if R <= r or not 0 < deep <= abs(hi - lo) + 1e-6:
                raise ValueError(f"{what}: the counterbore must be wider than the hole and not deeper")
            P += [(lo, R), (lo + s * deep, R), (lo + s * deep, r)]
        elif step.get("csk_d"):
            R, a = num(step["csk_d"], f"{what}, csk_d") / 2, num.plain(step.get("csk_angle"), f"{what}, csk_angle")
            if R <= r or not 10 < a < 170:
                raise ValueError(f"{what}: the countersink must be wider than the hole, with an angle between 10 and 170")
            P += [(lo, R), (lo + s * (R - r) / math.tan(math.radians(a / 2)), r)]
        else:
            P += [(lo, r)]
        P += [(hi, r)]
        if step.get("tip"):
            P += [(hi + s * r / math.tan(math.radians(num.plain(step["tip"], f"{what}, tip") / 2)), 0.0)]
        else:
            P += [(hi, 0.0)]
        P = [p for i, p in enumerate(P) if i == 0 or math.dist(p, P[i - 1]) > 1e-7]
        seg = [("line", np.array(p), np.array(q)) for p, q in zip(P, P[1:] + P[:1])]
        out.append(BRepPrimAPI_MakeRevol(_faced([seg], lambda q: _place(ax, q[0], c[0] + q[1], c[1])), _axis(ax, *c)).Shape())
    return out


def _copies(step, num, what):
    """Movements that put the body where it belongs: [gp_Trsf]. First the turn, then the copies."""
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    first, t = gp_Trsf(), step.get("turn") or {}
    if t.get("axis"):
        first.SetRotation(_axis(_ax(t, what), num(t.get("a"), f"{what}, turn a", 0.0), num(t.get("b"), f"{what}, turn b", 0.0)),
                          math.radians(num.plain(t.get("angle"), f"{what}, turn angle")))
    out = [first]
    for c in step.get("copies") or []:
        kind, ax = c.get("kind"), _ax(c, what)
        a, b = num(c.get("a"), f"{what}, copies a", 0.0), num(c.get("b"), f"{what}, copies b", 0.0)
        more = []
        if kind == "mirror":
            m, d = gp_Trsf(), [0, 0, 0]
            d[ax] = 1
            m.SetMirror(gp_Ax2(gp_Pnt(*_place(ax, num(c.get("step"), f"{what}, copies step", 0.0), 0.0, 0.0)), gp_Dir(*d)))
            more = [gp_Trsf(), m]
        elif kind in ("circle", "line"):
            n = num.count(c.get("count"), f"{what}, copies count")
            s = num.plain(c.get("step"), f"{what}, copies step", 360.0) if kind == "circle" else num(c.get("step"), f"{what}, copies step")
            for k in range(n):
                m = gp_Trsf()
                if kind == "circle":                     # step is the whole angle that they are spread over
                    m.SetRotation(_axis(ax, a, b), math.radians(s * k / (n if abs(s - 360) < 1e-9 else max(n - 1, 1))))
                else:
                    d = [0.0, 0.0, 0.0]
                    d[ax] = s * k
                    m.SetTranslation(gp_Vec(*d))
                more.append(m)
        else:
            raise ValueError(f"{what}: copies are a circle, a line or a mirror")
        out = [m.Multiplied(q) for m in more for q in out]
        if len(out) > MOST_COPIES:
            raise ValueError(f"{what}: too many copies")
    return out


def _ax(d, what):
    ax = AXES.find(d.get("axis") or "?")
    if ax < 0:
        raise ValueError(f"{what}: axis must be x, y or z")
    return ax


def _edges(body, step, num, what):
    """The edges that a rounding or a chamfer goes to."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopoDS import TopoDS
    from .loader import explore
    where = step.get("edges") or []
    if not where:
        raise ValueError(f"{what}: say which edges, with their x, y or z")
    out = {}
    for n, w in enumerate(where, 1):
        at = {i: num(w[k], f"{what}, edges {n} {k}") for i, k in enumerate(AXES) if str(w.get(k) or "").strip()}
        d, along, side = num(w.get("d"), f"{what}, edges {n} d", 0.0), AXES.find(w.get("along") or "?"), w.get("side") or ""
        if not at and not d:
            raise ValueError(f"{what}: edges {n} need at least one of x, y, z or d")
        outer = {hash(e) for f in explore(body, TopAbs_FACE) for e in explore(BRepTools.OuterWire_s(TopoDS.Face_s(f)), TopAbs_EDGE)
                 if _in_plane(f, at)} if side in ("outer", "inner") else set()
        got = 0
        for e in explore(body, TopAbs_EDGE):
            c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
            q = [c.Value(c.FirstParameter() + k * (c.LastParameter() - c.FirstParameter())) for k in (0, 0.29, 0.5, 0.83, 1)]
            q = np.array([(p.X(), p.Y(), p.Z()) for p in q])
            if any(np.abs(q[:, i] - v).max() > 0.02 for i, v in at.items()):
                continue
            if d and not (c.GetType() == GeomAbs_Circle and abs(2 * c.Circle().Radius() - d) < 0.02):
                continue
            if along >= 0 and not (c.GetType() == GeomAbs_Line and np.ptp(np.delete(q, along, 1), 0).max() < 1e-6):
                continue
            if side == "corner" and not _hollow(body, c) or side in ("outer", "inner") and (hash(e) in outer) != (side == "outer"):
                continue
            out[hash(e)], got = TopoDS.Edge_s(e), got + 1
        if not got:
            raise ValueError(f"{what}: there is no edge at that place (edges {n})")
    return list(out.values())


def _hollow(body, curve):
    """Is there more material than air around the middle of this edge? Then it is an inside corner."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_IN
    p, t = gp_Pnt(), gp_Vec()
    curve.D1((curve.FirstParameter() + curve.LastParameter()) / 2, p, t)
    t = np.array((t.X(), t.Y(), t.Z())) / (t.Magnitude() or 1)
    u = np.cross(t, np.eye(3)[int(np.argmin(np.abs(t)))])
    u /= np.linalg.norm(u)
    v, inside, look = np.cross(t, u), 0, BRepClass3d_SolidClassifier(body)
    for k in range(24):
        a = math.radians(15 * k + 7)
        look.Perform(gp_Pnt(*(np.array((p.X(), p.Y(), p.Z())) + 0.02 * (math.cos(a) * u + math.sin(a) * v))), 1e-6)
        inside += look.State() == TopAbs_IN
    return inside > 13


def _in_plane(face, at):
    """Whether a face lies in one of the planes that were named."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopoDS import TopoDS
    s = BRepAdaptor_Surface(TopoDS.Face_s(face))
    if s.GetType() != GeomAbs_Plane:
        return False
    p, n = s.Plane().Location(), s.Plane().Axis().Direction()
    P, N = (p.X(), p.Y(), p.Z()), (n.X(), n.Y(), n.Z())
    return any(abs(abs(N[i]) - 1) < 1e-6 and abs(P[i] - v) < 0.02 for i, v in at.items())


def _joined(op, a, tools):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopTools import TopTools_ListOfShape
    A, B = TopTools_ListOfShape(), TopTools_ListOfShape()
    A.Append(a)
    for t in tools:
        B.Append(t)
    o = {"add": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "keep": BRepAlgoAPI_Common}[op]()
    o.SetArguments(A)
    o.SetTools(B)
    o.SetRunParallel(False)
    o.Build()
    if not o.IsDone():
        raise ValueError("the bodies could not be joined")
    u = ShapeUpgrade_UnifySameDomain(o.Shape(), True, True, False)
    u.Build()
    return u.Shape()


def build(recipe, texts, unit=1.0, bores=None):
    """(solid in mm, what was used). recipe: {"steps": [...]}. texts: the words on the sheet. bores: {step: {centre: diameter}} of tapped holes in the model."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopAbs import TopAbs_SOLID
    from .loader import explore
    num, steps = Sums(texts, unit), recipe.get("steps") if isinstance(recipe, dict) else None
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps):
        raise ValueError("There are no steps")
    if len(steps) > MOST_STEPS:
        raise ValueError(f"More than {MOST_STEPS} steps")
    body, wrong, taps = None, [], []
    for n, s in enumerate(steps, 1):
        what = f"Step {n}" + (f" ({' '.join(str(s['what']).split())[:60]})" if s.get("what") else "")
        op = s.get("op")
        try:
            if op in ("round", "bevel"):
                if body is None:
                    raise ValueError(f"{what}: there is no body yet")
                size = num(s.get("size"), f"{what}, size")
                angle = num.plain(s.get("angle"), f"{what}, angle", 45.0)
                if not wrong:
                    body = _dressed(body, op, size, angle, _edges(body, s, num, what), what)
                continue
            if op not in ("add", "cut", "keep"):
                raise ValueError(f"{what}: op must be add, cut, keep, round or bevel")
            shapes, moves = _solid(s, num, what, (bores or {}).get(n)), _copies(s, num, what)
            tools = [BRepBuilderAPI_Transform(q, m, True).Shape() for m in moves for q in shapes]
            if s.get("shape") == "hole" and s.get("pitch"):
                taps.append(n)
            if wrong:
                continue                                 # collect the other mistakes, but do not go on building
            if body is None:
                if op != "add":
                    raise ValueError(f"{what}: the first step must add a body")
                body = tools[0]
                tools = tools[1:]
                if not tools:
                    continue
            before = _volume(body)[0]
            body = _joined(op, body, tools)
            after = _volume(body)[0]
            if op != "add" and abs(after - before) < 1e-6 * before:
                raise ValueError(f"{what}: it takes nothing away. Check its position")
        except ValueError as e:
            wrong.append(str(e) if str(e).startswith(what) else f"{what}: {e}")
        except Exception as e:
            if not (isinstance(e, RuntimeError) or type(e).__module__.startswith("OCP")):
                raise                                    # a mistake in this program, not in the recipe
            wrong.append(f"{what}: it cannot be built ({type(e).__name__})")
    if wrong:
        raise ValueError("\n".join(wrong[:12]))
    solids = list(explore(body, TopAbs_SOLID))
    if len(solids) != 1:
        raise ValueError(f"The result is {len(solids)} separate bodies, not one part. Check where the steps meet" if solids else "Nothing is left of the body")
    if not BRepCheck_Analyzer(body).IsValid():
        raise ValueError("The result is not a sound solid. Check for bodies that only touch along an edge")
    return solids[0], dict(used=num.used, sizes=num.sizes, taps=taps)


def _dressed(body, op, size, angle, edges, what):
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
    if size <= 0:
        raise ValueError(f"{what}: size must be more than 0")
    m = BRepFilletAPI_MakeFillet(body) if op == "round" else BRepFilletAPI_MakeChamfer(body)
    faces = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(body, TopAbs_EDGE, TopAbs_FACE, faces)
    for e in edges:
        if op == "round":
            m.Add(size, e)
        elif abs(angle - 45) < 1e-6:
            m.Add(size, e)
        else:
            m.AddDA(size, math.radians(angle), e, TopoDS.Face_s(faces.FindFromKey(e).First()))
    m.Build()
    if not m.IsDone():
        raise ValueError(f"{what}: this {'radius' if op == 'round' else 'chamfer'} does not fit there")
    return m.Shape()


# -------------------------------------------------------------------------------- comparing
def rounding(opts):
    """Half of the last printed digit in mm: more than this a number on the sheet cannot say."""
    inch = opts["units"] == "in"
    return 0.5 * 10 ** -(max(opts["decimals"], 2) if inch else opts["decimals"]) * (25.4 if inch else 1)


class Skin:
    """The surface of a solid as triangles, and points spread over every face of it."""

    def __init__(self, shape, points=4000):
        from . import raster
        from .features import read_faces
        self.V, self.T, self.K = raster.mesh(shape, 1e-6, 0.12, 0.004, faces=True)
        self.faces, self.volume, self.area = read_faces(shape), *_volume(shape)
        self.box = np.array([self.V.min(0), self.V.max(0)])
        A, B, C = (self.V[self.T[:, i]] for i in range(3))
        size = np.linalg.norm(np.cross(B - A, C - A), axis=1) / 2
        rng, P, F = np.random.default_rng(1), [], []
        for k in range(len(self.faces)):
            i = np.flatnonzero((self.K == k) & (size > 0))
            if not len(i):
                continue
            n = int(np.clip(points * size[i].sum() / size.sum(), 12, 400))
            t = rng.choice(i, n, p=size[i] / size[i].sum())
            u, v = np.sqrt(rng.random(n)), rng.random(n)
            P.append(A[t] * (1 - u)[:, None] + B[t] * (u * (1 - v))[:, None] + C[t] * (u * v)[:, None])
            F.append(np.full(n, k))
        self.P, self.F = np.vstack(P), np.concatenate(F)

    def distance(self, P):
        from . import raster
        return raster.nearest(np.ascontiguousarray(P, float), *(np.ascontiguousarray(self.V[self.T[:, i]]) for i in range(3)))

    def off(self, other, move):
        """How far each face of this solid is from the other one, which is moved first: {face: mm}."""
        d = other.distance(self.P - move)
        return {int(k): float(d[self.F == k].max()) for k in np.unique(self.F)}


def _turns():
    """The 24 ways to lay a body along the axes, the one that changes nothing first. A mirror image is none of them."""
    out = []
    for p in itertools.permutations(range(3)):
        for s in itertools.product((1, -1), repeat=3):
            R = np.zeros((3, 3))
            R[range(3), p] = s
            if np.linalg.det(R) > 0:
                out.append(R)
    return sorted(out, key=lambda R: -np.trace(R))


def _fit(model, mine):
    """(R, t) that lays the rebuilt solid on the model. Which view is the front and where zero is are for the reader to choose, so only these may differ."""
    some, size = model.P[np.random.default_rng(2).permutation(len(model.P))[:250]], np.ptp(model.box, 0)
    ways = [R for R in _turns() if np.abs(np.abs(R) @ np.ptp(mine.box, 0) - size).max() < 0.02 * size.max()] or [np.eye(3)]
    best = None
    for R in ways:
        b = np.sort(mine.box @ R.T, 0)
        steps = [sorted({round(float(w), 6) for w in (q[0], q[1], (q[0] + q[1]) / 2)}, key=abs) for q in (model.box - b).T]
        for m in itertools.product(*steps):
            d = mine.distance((some - m) @ R)
            score = float(np.median(d) + 0.2 * d.mean())
            if best is None or score < best[0] - 1e-3:
                best = (score, R, np.array(m))
    return best[1:]


def _number(unit):
    """Writes a length as the sheet would: mm with two decimals, inches with three."""
    def num(v):
        s = f"{v / unit:.{2 if unit == 1 else 3}f}".rstrip("0").rstrip(".")
        return "0" if s == "-0" else s
    return num


def _say(f, zero, num):
    """A face in words, with positions as the dimensions of the sheet count them."""
    if f.kind == "plane" and f.ax >= 0:
        return f"the face at {AXES[f.ax]} {num(f.off - zero[f.ax])}"
    mid = [(a + b) / 2 - z for a, b, z in zip(f.box[:3], f.box[3:], zero)]
    if f.kind == "cyl" and f.ax >= 0:
        a, b = PLANE[AXES[f.ax]]
        full = f.sweep > 6.2
        name = ("the hole" if f.concave else "the diameter") + f" Ø{num(2 * f.r)}" if full else f"the radius R{num(f.r)}"
        return f"{name} along {AXES[f.ax]} at {AXES[a]} {num(f.loc[a] - zero[a])}, {AXES[b]} {num(f.loc[b] - zero[b])}"
    kind = dict(plane="the sloping face", cyl="the slanted round face", cone="the cone or chamfer", torus="the rounded edge", sphere="the round end").get(f.kind, "the curved face")
    return f"{kind} near {', '.join(f'{k} {num(v)}' for k, v in zip(AXES, mid))}"


OUTLINE = "it was built with another outline"


def _why(f, theirs, move, tol, zero, num, units):
    """What became of a face of the model in the rebuilt solid."""
    if f.kind == "plane" and f.ax >= 0:
        near = [(abs(g.off + move[f.ax] - f.off), g.off + move[f.ax]) for g in theirs if g.kind == "plane" and g.ax == f.ax and g.n[g.ax] * f.n[f.ax] > 0]
        if near and min(near)[0] > tol:
            return f"the nearest one that was built is at {AXES[f.ax]} {num(min(near)[1] - zero[f.ax])}"
        return OUTLINE if near else "nothing like it was built"
    if f.kind == "cyl" and f.ax >= 0:
        a, b = PLANE[AXES[f.ax]]
        near = [(math.hypot(g.loc[a] + move[a] - f.loc[a], g.loc[b] + move[b] - f.loc[b]), abs(g.r - f.r), g) for g in theirs if g.kind == "cyl" and g.ax == f.ax and g.concave == f.concave]
        here, same = [q for q in near if q[0] <= tol], [q for q in near if q[1] <= tol]
        if here:
            d, dr, g = min(here, key=lambda q: q[1])
            if dr > tol:
                return f"it was built with Ø{num(2 * g.r)}" if f.sweep > 6.2 else f"it was built with R{num(g.r)}"
            return f"it was built from {AXES[f.ax]} {num(g.lo + move[f.ax] - zero[f.ax])} to {num(g.hi + move[f.ax] - zero[f.ax])}, not {num(f.lo - zero[f.ax])} to {num(f.hi - zero[f.ax])}"
        if same:
            d, _, g = min(same, key=lambda q: q[0])
            return f"it was built {num(d)} {units} away, at {AXES[a]} {num(g.loc[a] + move[a] - zero[a])}, {AXES[b]} {num(g.loc[b] + move[b] - zero[b])}"
    return "nothing like it was built"


def _taps(recipe, taps, texts, unit, model, R, move, tol):
    """The diameter that each tapped hole has in the model. A sheet names the thread, and a CAD model may show any size from its core to its outside."""
    from OCP.gp import gp_Dir, gp_Pnt
    num, out = Sums(texts, unit), {}
    for n in taps:
        s = recipe["steps"][n - 1]
        ax, d, p, first = AXES.find(s["axis"]), num.plain(s["d"], ""), num.plain(s["pitch"], ""), _copies(s, num, "")[0]
        way = [0, 0, 0]
        way[ax] = 1
        v = gp_Dir(*way).Transformed(first)
        v = R @ (v.X(), v.Y(), v.Z())
        for i, c in enumerate(s["at"]):
            q = gp_Pnt(*_place(ax, num(s["from"], ""), num(c["a"], ""), num(c["b"], ""))).Transformed(first)
            q = R @ (q.X(), q.Y(), q.Z()) + move
            near = [f.r for f in model.faces if f.kind == "cyl" and f.concave and d - 1.3 * p <= 2 * f.r <= d + tol and abs(np.dot(f.axis, v)) > 0.9999
                    and np.linalg.norm(np.cross(q - f.loc, f.axis)) <= tol]
            if near:
                out.setdefault(n, {})[i] = 2 * near[0]
    return out


def _laid(shape, R):
    """The rebuilt solid, turned as the model lies."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    if np.allclose(R, np.eye(3)):
        return shape
    m = gp_Trsf()
    m.SetValues(*(float(v) for row in R for v in (*row, 0.0)))
    return BRepBuilderAPI_Transform(shape, m, True).Shape()


def compare(shape, recipe, texts, opts, zero=(0, 0, 0)):
    """Builds the recipe and lays it on the model. Returns the result as a dict for JSON. zero: where the dimensions of the sheet start."""
    unit = 25.4 if opts["units"] == "in" else 1.0
    mine, info = build(recipe, texts, unit)
    r, model, own = rounding(opts), Skin(shape), Skin(mine)
    tol, (R, move) = 0.03 + 4 * r, _fit(model, own)
    bores = _taps(recipe, info["taps"], texts, unit, model, R, move, tol)
    if bores:
        mine = build(recipe, texts, unit, bores)[0]
    if bores or not np.allclose(R, np.eye(3)):
        own = Skin(_laid(mine, R))
    there, back = model.off(own, move), own.off(model, -move)
    room = max(model.area * (2 * r + 0.004), 1e-9)
    found, seen, num = [], set(), _number(unit)
    for k in sorted((k for k, d in there.items() if d > tol), key=lambda k: -there[k]):
        text = f"{_say(model.faces[k], zero, num)}: {_why(model.faces[k], own.faces, move, tol, zero, num, opts['units'])}"
        if text not in seen:
            seen.add(text)
            found.append(dict(text=text[0].upper() + text[1:], off=round(there[k], 3)))
    extra = [dict(text=f"{_say(own.faces[k], np.array(zero) - move, num)} was built, but the part has nothing there", off=round(back[k], 3), face=k) for k in sorted(back, key=lambda k: -back[k]) if back[k] > tol]
    if all(q["text"].endswith(OUTLINE) for q in found):       # nothing of the part is missing, so something was built that it does not have
        found = [dict(e, text=e["text"][0].upper() + e["text"][1:]) for e in extra if own.faces[e["face"]].kind != "plane" or not found] + found
    dv = own.volume - model.volume
    return dict(same=not found and abs(dv) <= room, units=opts["units"], volume=round(model.volume, 2), rebuilt=round(own.volume, 2), off=round(max([*there.values(), *back.values()]), 3),
                tolerance=round(tol, 3), size=[round(float(v), 2) for v in model.box[1] - model.box[0]], rebuilt_size=[round(float(v), 2) for v in own.box[1] - own.box[0]],
                differences=[dict(text=q["text"], off=q["off"]) for q in found[:20]], more=max(0, len(found) - 20))


# ----------------------------------------------------------------------- pictures and folders
def picture(shape, target, width=1500):
    """The solid from the front, the top, the left, the right, and at an angle, for a look at one's own work."""
    from PIL import Image, ImageDraw, ImageFont
    from . import raster
    from .canvas import FONT_PATH
    from .projection import FRAMES
    V, T = raster.mesh(shape, 0.0005, 0.15)
    cell = width // 3
    px = float(np.linalg.norm(np.ptp(V, 0))) / (cell - 40)
    sheet = Image.new("RGB", (3 * cell, 2 * cell), "white")
    font = ImageFont.truetype(str(FONT_PATH), 22)
    for n, name in enumerate(("front", "left", "right", "top", "bottom", "iso")):
        ID, S, _, Z = raster.render([(V, T)], FRAMES[name], px)
        im = np.where(ID[..., None] >= 0, (0.45 + 0.5 * S)[..., None], 1.0) * np.ones(3)
        depth = np.where(ID >= 0, Z, np.min(Z[ID >= 0]) - 50 * px)
        edge = np.zeros(ID.shape, bool)
        for ax in (0, 1):                                # a step in depth or a bend shows as a line
            j = np.abs(np.diff(depth, axis=ax)) > 3 * px
            b = np.abs(np.diff(S, axis=ax)) > 0.12
            edge[tuple(slice(0, -1) if k == ax else slice(None) for k in (0, 1))] |= j | b
        im[edge] = 0.05
        part = Image.fromarray((im[::-1] * 255).astype(np.uint8))
        x, y = (n % 3) * cell, (n // 3) * cell
        sheet.paste(part, (x + (cell - part.width) // 2, y + (cell - part.height) // 2 + 10))
        ImageDraw.Draw(sheet).text((x + 10, y + 6), name.upper() if name != "iso" else "FROM THE FRONT, TOP AND RIGHT", fill="black", font=font)
    sheet.save(target)
    return target


def models(step, out, parts=()):
    """{part id: (solid in the drawing frame, row of its sheet)}, turned exactly as the sheets show them."""
    from .loader import load_step
    from .orient import orient
    man = manifest(out)
    o, asm = man["options"], load_step(step, "")
    up, got = o["up_axis"] if o["up_axis"] != "auto" else asm.up, {p.id: p for p in asm.parts}
    return {s["part"]: (orient(got[s["part"]].shape, (o["parts"].get(s["part"]) or {}).get("plan") or {}, up)[0], s)
            for s in man["sheets"] if s.get("part") and (not parts or s["part"] in parts)}


def manifest(out):
    f = Path(out) / "manifest.json"
    if not f.is_file():
        raise ValueError(f"No finished drawing set in {out}. Draw it first")
    man = json.loads(f.read_text(encoding="utf-8"))
    if any("words" not in s for s in man["sheets"]):
        raise ValueError("This set was drawn by an older version of Mechdraw, which did not save what the rebuild check needs. Draw it again first")
    return man


def stamp(out, row):
    """Changes when the sheet changes, but not with the date or the number of sheets."""
    f = Path(out) / row["files"]["svg"]
    return _stamp(f, f.stat().st_mtime_ns)


@functools.lru_cache(2000)
def _stamp(file, _):
    return hashlib.sha1(re.sub(r"\d{4}-\d\d-\d\d|\d+ OF \d+", "", file.read_text(encoding="utf-8")).encode()).hexdigest()[:16]


def load(out):
    """The results for a set: {part: result}. `valid` says whether the sheet is still the one that was read."""
    f = Path(out) / FILE
    man = json.loads((Path(out) / "manifest.json").read_text(encoding="utf-8"))
    have, rows = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}, {s["part"]: s for s in man["sheets"] if s.get("part")}
    return {p: dict(r, valid=r["sheet"] == stamp(out, rows[p])) for p, r in have.items() if p in rows}


def save(out, results):
    f = Path(out) / FILE
    have = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    t = f.with_suffix(".tmp")
    t.write_text(json.dumps(have | results, indent=1, ensure_ascii=False), encoding="utf-8")
    put_in_place(t, f)


# ------------------------------------------------------------------------ tasks for a child process
def tried(recipe, texts, units="mm", target=None):
    """What the reader hears about its own steps. Nothing about the model."""
    try:
        k = 25.4 if units == "in" else 1.0
        s, _ = build(recipe, texts, k)
    except ValueError as e:
        return dict(ok=False, why=str(e))
    if target:
        picture(s, target)
    from .loader import bbox
    b = bbox(s, True)
    return dict(ok=True, volume=round(_volume(s)[0] / k ** 3, 3), size=[round((v - u) / k, 3) for u, v in zip(b[:3], b[3:])], units=units)


def judged(shape, recipe, texts, opts, zero):
    try:
        return compare(shape, recipe, texts, opts, zero)
    except ValueError as e:
        return dict(refused=str(e))


def result(row, verdict, recipe, by, out, tries=1):
    """What is kept about one part."""
    import datetime
    missing = [" ".join(str(m).split())[:300] for m in recipe.get("missing") or [] if str(m).strip()][:20]
    return dict(state="open" if "refused" in verdict else "passed" if verdict["same"] else "failed", by=by, made=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), tries=tries,
                sheet=stamp(out, row), number=row["number"], title=row["title"], missing=missing, steps=recipe.get("steps") or [], **verdict)


def zero(row):
    return [((row["plan"] or {}).get("origin") or {}).get(k, 0.0) for k in AXES]


def texts_of(row):
    return [w[0] for w in row["words"]]


# --------------------------------------------------------------------------- for a reader of one's own
def tiles(out, page, folder, width=1800):
    """The sheet as a whole and in four parts that overlap: enough to read the smallest number."""
    from PIL import Image
    from .review import look
    folder = Path(folder)
    big = Path(look(out, page, target=folder / "sheet.png", width=2 * width))
    im = Image.open(big)
    im.load()
    W, H = im.size
    files = [folder / "sheet.png"]
    for n, (x, y) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1)), 1):
        box = (int(x * W * 0.46), int(y * H * 0.46), int(W * (0.54 + 0.46 * x)), int(H * (0.54 + 0.46 * y)))
        files.append(folder / f"sheet_part{n}.png")
        im.crop(box).save(files[-1])
    im.resize((width, round(H * width / W)), Image.LANCZOS).save(files[0])
    return files


TRY = """# Builds recipe.json in this folder and draws it as mine.png.
import sys
sys.path.insert(0, {root!r})
from mechdraw.cli import main
if __name__ == "__main__":
    raise SystemExit(main(["try", {folder!r}]))
"""


def hand_out(out, folder, parts=()):
    """One folder for each part, with what a reader may see and nothing else."""
    import sys
    folder, man, made = Path(folder).resolve(), manifest(out), []
    rows = [s for s in man["sheets"] if s.get("part") and (not parts or s["part"] in parts)]
    if not rows:
        raise ValueError("There is no detail sheet to rebuild" if not parts else f"No detail sheet for {', '.join(parts)}")
    for s in rows:
        d = folder / s["part"]
        d.mkdir(parents=True, exist_ok=True)
        for old in ("recipe.json", "mine.png"):
            (d / old).unlink(missing_ok=True)
        tiles(out, s["page"], d)
        (d / "sheet.json").write_text(json.dumps(dict(part=s["part"], number=s["number"], title=s["title"], units=man["options"]["units"], sheet=stamp(out, s), words=s["words"]), indent=1, ensure_ascii=False), encoding="utf-8")
        (d / "try.py").write_text(TRY.format(root=str(Path(__file__).resolve().parents[1]), folder=str(d)), encoding="utf-8")
        (d / "TASK.md").write_text(f"""# Build {s['number']} {s['title']} again from its drawing

{GUIDE}
## What to do

1. Look at `sheet.png`, then at `sheet_part1.png` to `sheet_part4.png`, where the numbers are easy to read. `sheet.json` lists the words on the sheet with their place in mm from the bottom left corner.
2. Write `recipe.json` into this folder: {{"steps": [...], "missing": [...]}}. Fields that you do not need can be left out.
3. Run `"{sys.executable}" "{d / 'try.py'}"`. It builds your steps, says what is wrong with them, and draws your solid as `mine.png`.
4. Compare `mine.png` with the sheet, view by view: each edge, each hole, the side on which it lies. Correct and try again until they agree.

**Use only the files in this folder.** Do not open the CAD model, `manifest.json`, the DXF or SVG files, or any other file about this part, and do not use the commands `brief`, `inspect` or `look`.
With them the check would prove nothing. The comparison with the model is not your job, somebody else starts it.

## Example

```json
{json.dumps(EXAMPLE, indent=1, ensure_ascii=False)}
```
""", encoding="utf-8")
        made.append(d)
    return made


def try_folder(folder):
    d = Path(folder)
    if not (d / "sheet.json").is_file() or not (d / "recipe.json").is_file():
        raise ValueError(f"{d} must hold sheet.json, which `rebuild --hand-out` makes, and your recipe.json")
    from . import jobs
    recipe, sheet = json.loads((d / "recipe.json").read_text(encoding="utf-8")), json.loads((d / "sheet.json").read_text(encoding="utf-8"))
    return jobs.run_many([(tried, (recipe, texts_of(sheet), sheet["units"], str(d / "mine.png")))], timeout=180)[0]


def hand_in(step, out, folder, by="", parts=(), say=None):
    """Compares every recipe in the folders with the model and files the results. Returns {part: result}."""
    from . import jobs
    folder, rows, got, late = Path(folder), {s["part"]: s for s in manifest(out)["sheets"] if s.get("part")}, {}, []
    for d in sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else ():
        if d.name in rows and (d / "recipe.json").is_file() and (d / "sheet.json").is_file() and (not parts or d.name in parts):
            if json.loads((d / "sheet.json").read_text(encoding="utf-8"))["sheet"] != stamp(out, rows[d.name]):
                late.append(rows[d.name]["number"])
                continue
            recipe = json.loads((d / "recipe.json").read_text(encoding="utf-8"))
            got[d.name] = recipe if isinstance(recipe, dict) else dict(steps=[])
    if not got:
        raise ValueError(f"The sheets of {', '.join(late)} have changed since they were handed out. Hand them out again" if late else f"There is no recipe.json in the folders of {folder}")
    if say:
        say(0.2, "Reading the model")
    opts, solids = manifest(out)["options"], models(step, out, list(got))
    if say:
        say(0.5, "Comparing")
    verdicts = jobs.run_many([(judged, (solids[p][0], r, texts_of(rows[p]), opts, zero(rows[p]))) for p, r in got.items()], timeout=300)
    res = {p: result(rows[p], v, r, by or "A reader of your own", out) for (p, r), v in zip(got.items(), verdicts)}
    save(out, res)
    return res


def told(out, part):
    """What a valid test of this sheet says to somebody who can change its views, or None when there is nothing to do."""
    r = load(out).get(part)
    if not r or not r["valid"] or r["state"] == "passed" and not r["missing"]:
        return None
    return dict(result={"passed": "The same part came out", "failed": "Another part came out", "open": "The sheet did not say enough to build a part"}[r["state"]],
                differences=[q["text"] for q in r.get("differences") or []], not_found_on_the_sheet=r["missing"], cannot_be_built=r.get("refused", ""), units=r.get("units", "mm"))


def waiting(out, folder):
    """What has come back from a hand-out: {part: "asked", "done" or "old"}. Old: the sheet has changed since."""
    rows, got = {s["part"]: s for s in manifest(out)["sheets"] if s.get("part")}, {}
    for p, s in rows.items():
        d = Path(folder) / p
        if (d / "sheet.json").is_file():
            now = json.loads((d / "sheet.json").read_text(encoding="utf-8"))["sheet"] == stamp(out, s)
            got[p] = "old" if not now else "done" if (d / "recipe.json").is_file() else "asked"
    return got


def table(results, rows=()):
    """The results in words."""
    L = []
    for p, r in results.items():
        head = f"{r['number']} {r['title']}"
        if r.get("valid") is False:
            L.append(f"{head}: the sheet has changed since it was rebuilt. Rebuild it again")
            continue
        if r["state"] == "open":
            L += [f"{head}: NOT REBUILT. The steps cannot be built from what is printed:"] + [f"    {q}" for q in r["refused"].splitlines()]
        else:
            dv, u, k = 100 * (r["rebuilt"] - r["volume"]) / r["volume"], r["units"], 25.4 if r["units"] == "in" else 1
            num, n = lambda v: f"{v / k ** 3:,.{4 if k > 1 else 2}f} {u}³", 4 if k > 1 else 3
            L.append(f"{head}: {'REBUILT, the same part' if r['state'] == 'passed' else 'DIFFERENT'}. Volume {num(r['rebuilt'])} against {num(r['volume'])} in the model ({dv:+.3f} %), "
                     f"surfaces at most {r['off'] / k:.{n}f} {u} apart, {r['tolerance'] / k:.{n}f} {u} allowed")
            L += [f"    {q['text']} ({q['off'] / k:.{n}f} {u} off)" for q in r["differences"]] + ([f"    and {r['more']} more"] if r["more"] else [])
        L += [f"    Not on the sheet: {m}" for m in r["missing"]]
    L += [f"{s['number']} {s['title']}: not rebuilt yet" for s in rows if s["part"] not in results]
    return "\n".join(L)
