"""Orthographic projection: exact hidden-line removal, sections, and 2D curve clean-up.

View frames follow one convention everywhere: `n` points from the object to the viewer,
`r` is paper-right and `u` is paper-up, with r x u = n.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line, GeomAbs_Plane
from OCP.gp import gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import (HLRBRep_Algo, HLRBRep_HLRToShape, HLRBRep_PolyAlgo,
                         HLRBRep_PolyHLRToShape)
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE
from OCP.TopLoc import TopLoc_Location
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
from shapely import make_valid, set_precision
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import unary_union

from .jobs import run_many
from .loader import bbox, explore

EXACT_FACES = 4000               # exact HLR copes well with real parts; only huge imports go straight to facets

FRAMES = {                       # name: (n, r, u)
    "front": ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
    "back": ((0, 0, -1), (-1, 0, 0), (0, 1, 0)),
    "top": ((0, 1, 0), (1, 0, 0), (0, 0, -1)),
    "bottom": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    "right": ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
    "left": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
}
# view: (model axis it looks along, +1 when seen from the positive side)
DIRS = {"front": (2, 1), "back": (2, -1), "top": (1, 1), "bottom": (1, -1), "right": (0, 1), "left": (0, -1)}


def iso_frame(sx=1, sy=1, sz=1):
    n = np.array([sx, sy, sz]) / math.sqrt(3)
    r = np.cross((0, 1, 0), n)
    r /= np.linalg.norm(r)
    return tuple(n), tuple(r), tuple(np.cross(n, r))


FRAMES["iso"] = iso_frame()
FRAMES["iso_left"] = iso_frame(sx=-1)
FRAMES["iso_back"] = iso_frame(sz=-1)
FRAMES["iso_below"] = iso_frame(sy=-1)
FRAMES["iso_below_back"] = iso_frame(sx=-1, sy=-1, sz=-1)


def project(p, frame):
    n, r, u = frame
    return (sum(a * b for a, b in zip(p, r)), sum(a * b for a, b in zip(p, u)))


# ----------------------------------------------------------------- 2D curves
@dataclass
class Curve:
    kind: str                     # line | arc | poly
    pts: list = field(default_factory=list)
    c: tuple = (0, 0)
    r: float = 0
    a0: float = 0                 # degrees, counter-clockwise from a0 to a1
    a1: float = 360

    def points(self, n=None):
        if self.kind != "arc":
            return self.pts
        n = n or max(6, int(abs(self.a1 - self.a0) / 6) + 1)
        return [(self.c[0] + self.r * math.cos(math.radians(t)), self.c[1] + self.r * math.sin(math.radians(t)))
                for t in np.linspace(self.a0, self.a1, n)]


@dataclass
class Projection:
    visible: list = field(default_factory=list)
    smooth: list = field(default_factory=list)       # tangent edges
    hidden: list = field(default_factory=list)
    hatches: list = field(default_factory=list)      # (key, shapely polygon)
    frame: tuple = None
    approx: bool = False                             # faceted fallback was used

    def bounds(self):
        xs, ys = [], []
        for c in self.visible or self.hidden:
            for x, y in c.points():
                xs.append(x), ys.append(y)
        return (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)


def _edge_curve(e):
    try:
        ad = BRepAdaptor_Curve(e)
    except Exception:
        return None
    a, b = ad.FirstParameter(), ad.LastParameter()
    if not (abs(a) < 1e90 and abs(b) < 1e90) or b - a < 1e-12:
        return None

    def P(t):
        p = ad.Value(t)
        return (p.X(), p.Y())
    if ad.GetType() == GeomAbs_Line:
        p, q = P(a), P(b)
        return Curve("line", [p, q]) if math.dist(p, q) > 1e-6 else None
    if ad.GetType() == GeomAbs_Circle:
        ci = ad.Circle()
        zdir = ci.Axis().Direction().Z()
        if abs(abs(zdir) - 1) < 1e-6:
            o = ci.Location()
            c = (o.X(), o.Y())
            if b - a > 2 * math.pi - 1e-6:
                return Curve("arc", c=c, r=ci.Radius())
            # The parameter range is the sweep. Working it out from the end points turns a tiny arc into a full circle.
            x, y = P(a) if zdir > 0 else P(b)
            t0 = math.degrees(math.atan2(y - c[1], x - c[0]))
            t1 = t0 + math.degrees(b - a)
            return Curve("arc", c=c, r=ci.Radius(), a0=t0, a1=t1)
    pts = [P(t) for t in np.linspace(a, b, 33)]
    d = math.dist(pts[0], pts[-1])
    ls = LineString([pts[0], pts[-1]]) if d > 1e-6 else None
    if ls is not None:
        x0, y0 = pts[0]
        ux, uy = (pts[-1][0] - x0) / d, (pts[-1][1] - y0) / d
        if max(abs((x - x0) * uy - (y - y0) * ux) for x, y in pts) < 1e-4:
            s = [(x - x0) * ux + (y - y0) * uy for x, y in pts]      # edge-on circle: use its extremes
            return Curve("line", [(x0 + ux * min(s), y0 + uy * min(s)), (x0 + ux * max(s), y0 + uy * max(s))])
    elif max(math.dist(pts[0], p) for p in pts) < 1e-5:
        return None
    pts = list(LineString(pts).simplify(1e-3).coords)
    if ad.GetType() == GeomAbs_Ellipse and b - a > 2 * math.pi - 1e-6:
        el = ad.Ellipse()                                # remember which circle this is, for _real_circles
        o = el.Location()
        return Curve("poly", pts, c=(o.X(), o.Y()), r=el.MajorRadius())
    return Curve("poly", pts)


def _curves(shape):
    if shape is None or shape.IsNull():
        return []
    BRepLib.BuildCurves3d_s(shape)
    out = []
    for e in explore(shape, TopAbs_EDGE):
        c = _edge_curve(TopoDS.Edge_s(e))
        if c:
            out.append(c)
    return out


def _line_key(p, q):
    a = math.atan2(q[1] - p[1], q[0] - p[0]) % math.pi
    if a > math.pi - 5e-4:
        a = 0.0
    ux, uy = math.cos(a), math.sin(a)
    return round(a * 1000), round((p[0] * uy - p[1] * ux) * 200), (ux, uy)


def _merge_lines(curves, minus=()):
    """Join collinear overlapping segments; drop the stretches already covered by `minus`."""
    def bucket(cs):
        g = {}
        for c in cs:
            if c.kind != "line":
                continue
            p, q = c.pts
            ka, ko, (ux, uy) = _line_key(p, q)
            s = sorted((p[0] * ux + p[1] * uy, q[0] * ux + q[1] * uy))
            g.setdefault((ka, ko), []).append((s, (ux, uy), p))
        return g
    own, sub = bucket(curves), bucket(minus)
    out = [c for c in curves if c.kind != "line"]
    for (ka, ko), segs in own.items():
        (ux, uy), p0 = segs[0][1], segs[0][2]
        off = p0[0] * uy - p0[1] * ux
        iv = []
        for s in sorted(x[0] for x in segs):
            if iv and s[0] <= iv[-1][1] + 1e-3:
                iv[-1][1] = max(iv[-1][1], s[1])
            else:
                iv.append(list(s))
        cover = [x[0] for d in (-1, 0, 1) for x in sub.get((ka, ko + d), [])]
        for a, b in sorted(cover):
            nxt = []
            for s, t in iv:
                if b <= s or a >= t:
                    nxt.append([s, t])
                    continue
                if a > s:
                    nxt.append([s, a])
                if b < t:
                    nxt.append([b, t])
            iv = nxt
        for s, t in iv:
            if t - s > 1e-3:
                out.append(Curve("line", [(s * ux + off * uy, s * uy - off * ux), (t * ux + off * uy, t * uy - off * ux)]))
    return out


def _dedupe_arcs(curves, minus=()):
    key = lambda c: (round(c.c[0], 2), round(c.c[1], 2), round(c.r, 2), round(c.a0) % 360, round(c.a1 - c.a0))
    full = lambda c: (round(c.c[0], 2), round(c.c[1], 2), round(c.r, 2))
    seen = {key(c) for c in minus if c.kind == "arc"}
    whole = {full(c) for c in minus if c.kind == "arc" and c.a1 - c.a0 > 359}
    out = []
    for c in curves:
        if c.kind == "arc":
            if key(c) in seen or full(c) in whole:
                continue
            seen.add(key(c))
            if c.a1 - c.a0 > 359:
                whole.add(full(c))
        out.append(c)
    return out


def _chain(curves, tol=1e-3):
    """Join the short segments of the faceted algorithm into polylines."""
    segs = [c.pts for c in curves if c.kind == "line"]
    if not segs:
        return curves
    ls = [LineString(s) for s in segs]
    from shapely.ops import linemerge
    m = linemerge(MultiLineString([[(round(x, 3), round(y, 3)) for x, y in l.coords] for l in ls]))
    geoms = m.geoms if hasattr(m, "geoms") else [m]
    out = [c for c in curves if c.kind != "line"]
    for g in geoms:
        pts = list(g.simplify(tol).coords)
        if g.length > 1e-3:
            out.append(Curve("line" if len(pts) == 2 else "poly", pts))
    return out


# --------------------------------------------------------------------- HLR
def compound(shapes):
    b, c = BRep_Builder(), TopoDS_Compound()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def face_count(shape):
    return sum(1 for _ in explore(shape, TopAbs_FACE))


def _real_circles(curves, shape, frame):
    """Drop full circles (and ellipses) that only exist because the kernel stretched a vanishing arc once around."""
    full = [c for c in curves if c.kind == "arc" and c.a1 - c.a0 > 359 or c.kind == "poly" and c.r]
    if not full:
        return curves
    n = np.array(frame[0])
    sweep = {}
    for e in explore(shape, TopAbs_EDGE):
        ad = BRepAdaptor_Curve(TopoDS.Edge_s(e))
        if ad.GetType() == GeomAbs_Circle:
            ci = ad.Circle()
            d, o = ci.Axis().Direction(), ci.Location()
            flat = abs(abs(n @ (d.X(), d.Y(), d.Z())) - 1) < 1e-6
            x, y = project((o.X(), o.Y(), o.Z()), frame)
            k = (round(x, 2), round(y, 2), round(ci.Radius(), 2), flat)
            sweep[k] = sweep.get(k, 0) + ad.LastParameter() - ad.FirstParameter()
    b = bbox(shape)
    q = [project((b[i], b[j], b[k]), frame) for i in (0, 3) for j in (1, 4) for k in (2, 5)]
    x0, y0, x1, y1 = min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)
    t = 1e-2 + 1e-3 * max(x1 - x0, y1 - y0)
    bad = set()
    for c in full:
        got = [v for k, v in sweep.items() if k[3] == (c.kind == "arc") and abs(k[0] - c.c[0]) < 0.02 and abs(k[1] - c.c[1]) < 0.02
               and abs(k[2] - c.r) < 0.011]
        p = c.points()
        out = min(q[0] for q in p) < x0 - t or max(q[0] for q in p) > x1 + t or min(q[1] for q in p) < y0 - t or max(q[1] for q in p) > y1 + t
        if out or (got and sum(got) < 5.5):
            bad.add(id(c))
    return [c for c in curves if id(c) not in bad]


def hlr(shape, frame, hidden=True, exact=None, deflection=None):
    """Project `shape`. Exact HLR for parts, faceted HLR for heavy geometry."""
    n, r, _ = frame
    pr = HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*n), gp_Dir(*r)))
    if exact is None:
        exact = face_count(shape) <= EXACT_FACES
    out = Projection(frame=frame)
    if exact:
        try:
            al = HLRBRep_Algo()
            al.Add(shape)
            al.Projector(pr)
            al.Update()
            al.Hide()
            sh = HLRBRep_HLRToShape(al)
            vis = _curves(sh.VCompound()) + _curves(sh.OutLineVCompound())
            smo = _curves(sh.Rg1LineVCompound())
            hid = (_curves(sh.HCompound()) + _curves(sh.OutLineHCompound())) if hidden else []
            vis, smo, hid = (_real_circles(k, shape, frame) for k in (vis, smo, hid))
        except Exception:
            exact = False
    if not exact:
        b = bbox(shape)
        diag = math.dist(b[:3], b[3:]) or 1
        BRepTools.Clean_s(shape)                         # an existing fine mesh would make this very slow
        BRepMesh_IncrementalMesh(shape, deflection or max(diag / 1200, 0.02), False, 0.35, False)
        al = HLRBRep_PolyAlgo()
        al.Load(shape)
        al.Projector(pr)
        al.Update()
        sh = HLRBRep_PolyHLRToShape()
        sh.Update(al)
        vis = _chain(_curves(sh.VCompound()) + _curves(sh.OutLineVCompound()))
        smo = _chain(_curves(sh.Rg1LineVCompound()))
        hid = _chain(_curves(sh.HCompound()) + _curves(sh.OutLineHCompound())) if hidden else []
        out.approx = True
    vis = _dedupe_arcs(_merge_lines(vis))
    out.visible = vis
    out.smooth = _dedupe_arcs(_merge_lines(smo, vis), vis)
    out.hidden = _dedupe_arcs(_merge_lines(hid, vis), vis)
    return out


def hlr_task(shape, frame, hidden=True, exact=None):
    """A job for run_many: exact HLR first, faceted HLR if that hangs or crashes."""
    if exact is None:
        exact = face_count(shape) <= EXACT_FACES
    slow = (hlr, (shape, frame, hidden, False))
    return (hlr, (shape, frame, hidden, True), *slow) if exact else slow


def hlr_safe(shape, frame, hidden=True, exact=None, timeout=40):
    return run_many([hlr_task(shape, frame, hidden, exact)], timeout)[0]


# ----------------------------------------------------------------- sections
def transform(shape, origin, x, z):
    """Re-express `shape` in the frame with the given origin, X and Z directions."""
    t = gp_Trsf()
    t.SetTransformation(gp_Ax3(gp_Pnt(*origin), gp_Dir(*z), gp_Dir(*x)))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def placed(shape, origin, x, z):
    """Like transform, without copying the geometry: right for the many instances of an assembly."""
    t = gp_Trsf()
    t.SetTransformation(gp_Ax3(gp_Pnt(*map(float, origin)), gp_Dir(*z), gp_Dir(*x)))
    return shape.Moved(TopLoc_Location(t))


def shifted(shape, v):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*map(float, v)))
    return shape.Moved(TopLoc_Location(t))


def cut_front(shape, axis, value, sign):
    """Remove the material on the viewer's side of the plane axis=value. sign=+1: viewer at +axis."""
    b, end = bbox(shape), axis + 3 if sign > 0 else axis
    away = abs(b[end] - value)
    uncut = lambda s: abs(bbox(s)[end] - value) > 0.5 * away
    out = _cut(shape, axis, value, sign, b)
    if away < 0.05 or not b[axis] < value < b[axis + 3] or not uncut(out):
        return out
    # The kernel hands back the whole body when two faces inside it touch along a line, such as a slot that just reaches a bore.
    # Taken apart at that line first, both pieces can be cut. Then they are joined again.
    for k, at in _contacts(shape):
        if k == axis or not b[k] + 0.01 < at < b[k + 3] - 0.01:
            continue
        try:
            half = [_cut(_cut(shape, k, at, s, b), axis, value, sign, b) for s in (1, -1)]
            if any(uncut(h) or not any(True for _ in explore(h, TopAbs_SOLID)) for h in half):
                continue
            u = ShapeUpgrade_UnifySameDomain(BRepAlgoAPI_Fuse(*half).Shape(), True, True, True)
            u.Build()
            BRepLib.EncodeRegularity_s(u.Shape())        # else lines between tangent faces would count as edges
            return u.Shape()
        except Exception:
            continue
    return out


def _contacts(shape):
    """[(axis, position)] of the lines along which more than two faces of a body meet."""
    m, out = TopTools_IndexedDataMapOfShapeListOfShape(), []
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, m)
    for i in range(1, m.Extent() + 1):
        if m.FindFromIndex(i).Size() > 2:
            b = bbox(m.FindKey(i))
            out += [(k, round((b[k] + b[k + 3]) / 2, 6)) for k in range(3) if b[k + 3] - b[k] < 1e-3]
    return list(dict.fromkeys(out))


def _cut(shape, axis, value, sign, b):
    pad = max(b[i + 3] - b[i] for i in range(3)) * 0.1 + 5
    lo = [b[i] - pad for i in range(3)]
    hi = [b[i + 3] + pad for i in range(3)]
    if sign > 0:
        lo[axis] = value
    else:
        hi[axis] = value
    if hi[axis] - lo[axis] < 1e-6:
        return shape
    op = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeBox(gp_Pnt(*lo), gp_Pnt(*hi)).Shape())
    if not op.IsDone():
        raise RuntimeError("Section cut failed")
    return op.Shape()


def _wire_pts(w, face, frame):
    pts = []
    ex = BRepTools_WireExplorer(TopoDS.Wire_s(w), TopoDS.Face_s(face))
    while ex.More():
        e = ex.Current()
        ad = BRepAdaptor_Curve(e)
        a, b = ad.FirstParameter(), ad.LastParameter()
        ts = [a, b] if ad.GetType() == GeomAbs_Line else list(np.linspace(a, b, 40))
        if e.Orientation() == TopAbs_REVERSED:
            ts.reverse()
        for t in ts:
            p = ad.Value(t)
            pts.append(project((p.X(), p.Y(), p.Z()), frame))
        ex.Next()
    return pts


def cut_faces(shape, axis, value, frame):
    """Polygons (in view coordinates) of the faces lying on the cutting plane."""
    polys = []
    for f in explore(shape, TopAbs_FACE):
        s = BRepAdaptor_Surface(TopoDS.Face_s(f))
        if s.GetType() != GeomAbs_Plane:
            continue
        pl = s.Plane()
        d, o = pl.Axis().Direction(), pl.Location()
        if abs(abs((d.X(), d.Y(), d.Z())[axis]) - 1) > 1e-6 or abs((o.X(), o.Y(), o.Z())[axis] - value) > 1e-5:
            continue
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(f))
        ext, holes = None, []
        for w in explore(f, TopAbs_WIRE):
            pts = _wire_pts(w, f, frame)
            if len(pts) < 3:
                continue
            if w.IsSame(outer):
                ext = pts
            else:
                holes.append(pts)
        if ext:
            pg = Polygon(ext, holes).buffer(0)
            if pg.area > 1e-6:
                polys.append(pg)
    return unary_union(polys) if polys else None


def cut_and_project(shape, axis, value, frame, hidden=False, exact=None, mesh_floor=None):
    """Section one body. Returns (Projection or None, hatch polygon or None, mesh or None)."""
    from OCP.TopAbs import TopAbs_SOLID
    sign = 1 if frame[0][axis] > 0 else -1
    rest, polys = [], []
    # One solid at a time: multi-body parts such as bearings may touch or overlap inside.
    for s in list(explore(shape, TopAbs_SOLID)) or [shape]:
        b = bbox(s)
        inside = b[axis] + 0.02 < value < b[axis + 3] - 0.02
        for nudge in (0, 0.01, -0.01) if inside else (0,):       # a plane through a point where two holes touch can lose the cut face
            try:
                c = cut_front(s, axis, value + nudge, sign)
            except Exception:
                c = s
            pg = cut_faces(c, axis, value + nudge, frame)
            if pg is not None:
                break
        if any(True for _ in explore(c, TopAbs_SOLID)):
            rest.append(c)
            if pg is not None:
                polys.append(pg)
    if not rest:
        return None, None, None
    c = compound(rest) if len(rest) > 1 else rest[0]
    pr = hlr(c, frame, hidden, exact)
    if polys:
        clear_inside(pr, tidy(unary_union(polys)))
    m = None
    if mesh_floor:
        from .raster import mesh
        m = mesh(c, 0.001, 0.35, mesh_floor)
    return pr, (tidy(unary_union(polys)) if polys else None), m


def section(key, shape, axis, value, frame, hidden=False, timeout=60):
    """Full section of a single part, as a Projection with its hatch region."""
    return sections(key, shape, [(axis, value, frame)], hidden, timeout)[0]


def sections(key, shape, cuts, hidden=False, timeout=60):
    """Several sections of one part at the same time. cuts: [(axis, position, frame)]. RuntimeError when one of them fails."""
    ok, jobs, out = face_count(shape) <= EXACT_FACES, [], []
    for cut in cuts:
        slow = (cut_and_project, (shape, *cut, hidden, False))
        jobs.append((cut_and_project, (shape, *cut, hidden, True), *slow) if ok else slow)
    for pr, pg, _ in run_many(jobs, timeout) if jobs else ():
        if pr is None:
            raise RuntimeError("the cutting plane misses the part")
        pr.hatches = [(key, pg)] if pg is not None else []
        out.append(pr)
    return out


def clear_inside(pr, cut):
    """Nothing stands in front of a cut face, so a visible line inside it is a slip of the kernel. Such lines are taken out."""
    x0, y0, x1, y1 = cut.bounds
    eps = max(0.01, 0.004 * max(x1 - x0, y1 - y0))       # more than the round edges of the region differ from true arcs
    core = cut.buffer(-eps)
    for name in ("visible", "smooth"):
        out = []
        for k in getattr(pr, name):
            g = LineString(k.points())
            if not g.intersects(core) or g.intersection(core).length < 2 * eps:
                out.append(k)
                continue
            for q in getattr(g.difference(core), "geoms", [g.difference(core)]):
                if q.geom_type == "LineString" and q.length > 3 * eps:
                    p = list(q.coords)
                    out.append(Curve("line" if len(p) == 2 else "poly", p))
        setattr(pr, name, out)


def clip_circle(pr, c, r):
    """The part of a projection inside a circle, for detail views."""
    return clip(pr, Polygon([(c[0] + r * math.cos(t), c[1] + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 97)[:-1]]), False)


def clip(pr, disc, whole=True):
    """The part of a projection inside a region. whole: curves that lie inside stay the lines and arcs that they are."""
    out = Projection(frame=pr.frame, approx=pr.approx)
    for name in ("visible", "smooth", "hidden"):
        dst = getattr(out, name)
        for k in getattr(pr, name):
            pts = k.points(max(12, int(abs(k.a1 - k.a0)))) if k.kind == "arc" else k.pts
            g = LineString(pts)
            if whole and disc.contains(g):
                dst.append(k)
                continue
            g = g.intersection(disc)
            for q in getattr(g, "geoms", [g]):
                if q.geom_type == "LineString" and q.length > 1e-6:
                    p = list(q.coords)
                    dst.append(Curve("line" if len(p) == 2 else "poly", p))
    out.hatches = [(k, tidy(g.intersection(disc))) for k, g in pr.hatches if g.intersects(disc)]
    return out


def tidy(g, grid=1e-6):
    """The same region with clean corners. Two corners a rounding error apart make a polygon cross itself,
    and clipping lines with such a polygon can let them run on outside of it."""
    g = set_precision(g if g.is_valid else make_valid(g), grid)
    return unary_union([p for p in getattr(g, "geoms", [g]) if p.area > 0])


def hatch_lines(poly, spacing, angle):
    """Hatch segments clipped to a shapely (multi)polygon."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)
    x0, y0, x1, y1 = poly.bounds
    offs = [x * -uy + y * ux for x in (x0, x1) for y in (y0, y1)]
    L = math.hypot(x1 - x0, y1 - y0) + spacing
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    base = cx * ux + cy * uy
    k0, k1 = math.floor(min(offs) / spacing), math.ceil(max(offs) / spacing)
    if k1 - k0 > 4000:
        return []
    lines = []
    for k in range(k0, k1 + 1):
        o = k * spacing
        px, py = -uy * o + ux * base, ux * o + uy * base
        lines.append(((px - ux * L, py - uy * L), (px + ux * L, py + uy * L)))
    res = MultiLineString(lines).intersection(poly)
    out = []
    for g in getattr(res, "geoms", [res]):
        if g.geom_type == "LineString" and g.length > 1e-6:
            out.append((g.coords[0], g.coords[-1]))
    return out
