"""Feature recognition on a solid that already sits in its drawing frame (X right, Y up, Z to viewer).

Everything dimensioned on a sheet comes from here, never from the projected lines, so values are exact.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus)
from OCP.gp import gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopoDS import TopoDS

from .loader import bbox, explore

AX = "xyz"


def r3(x):
    return round(x, 3) + 0.0


@dataclass
class Face:
    kind: str
    area: float
    box: tuple
    n: tuple = None            # plane: outward normal
    off: float = 0             # plane: position along the normal axis when axis-aligned
    axis: tuple = None         # revolved surfaces: direction
    loc: tuple = None
    r: float = 0
    r2: float = 0              # cone: other radius / torus: minor radius
    angle: float = 0           # cone: half angle, degrees
    concave: bool = False
    sweep: float = 0           # radians covered
    lo: float = 0              # extent along the axis
    hi: float = 0
    ax: int = -1               # 0/1/2 when the axis or normal is along x/y/z
    topo: object = None


@dataclass
class Hole:
    ax: int
    c: tuple                   # centre in the plane normal to ax (the two other coordinates, in x,y,z order)
    d: float
    lo: float
    hi: float
    thru: bool = True
    depth: float = 0
    entry: int = 1             # +1: opens toward +axis
    odd: bool = False          # the floor is neither flat, conical, spherical nor rounded at its edge
    core: float = 0            # diameter of the boss that stands in it: a ring groove
    cbore: tuple = None        # (diameter, depth)
    csk: tuple = None          # (diameter, included angle)
    csk_both: bool = False     # the same countersink at both ends
    steps: list = field(default_factory=list)       # [(d, lo, hi)] full bore profile
    thread: str = ""
    dirs: tuple = (0, 0, 1)

    def spec(self):
        return (self.ax, r3(self.d), self.thru, 0 if self.thru else r3(self.depth), self.core, self.cbore, self.csk, self.csk_both,
                tuple((r3(d), r3(b - a)) for d, a, b in self.steps) if len(self.steps) > 2 else None,
                0 if self.thru and not (self.cbore or self.csk and not self.csk_both) else self.entry, self.thread)


@dataclass
class Slot:
    ax: int
    c: tuple
    w: float                   # width = 2 r
    cc: float                  # centre distance
    dir: int                   # axis index the slot runs along, -1 when skewed
    lo: float
    hi: float
    thru: bool = True
    entry: int = 1


@dataclass
class Round:
    ax: int
    c: tuple
    r: float
    convex: bool
    at: float                  # position along the axis (middle)
    a_mid: tuple = (0, 0)      # a point on the arc, in-plane coordinates
    a_alt: tuple = (0, 0)      # another one, for an arc that is interrupted in the middle
    lo: float = 0.0            # its ends along the axis
    hi: float = 0.0
    faces: list = field(default_factory=list)


@dataclass
class Cyclic:
    """Teeth, splines, lobes or a hexagon: the same profile repeated n times about an axis."""
    ax: int
    c: tuple
    n: int
    tip: float                 # diameters
    root: float
    lo: float
    hi: float
    hexagon: bool = False      # a plain regular hexagon: tip = across corners, root = across flats
    internal: bool = False
    faces: list = field(default_factory=list)
    a_tip: float = 0           # angle of one tip, degrees, in the plane of the two other axes
    arcs: tuple = ()           # (radius, diameter of the circle their centres are on), when arcs and tangent lines are the whole form


@dataclass
class Features:
    size: tuple = (0, 0, 0)
    box: tuple = (0,) * 6
    faces: list = field(default_factory=list)
    holes: list = field(default_factory=list)
    slots: list = field(default_factory=list)
    bosses: list = field(default_factory=list)       # Face, convex full cylinders
    rounds: list = field(default_factory=list)
    chamfers: list = field(default_factory=list)     # (edge axis, leg_a, leg_b, point3d, number of its chain, closed ring?)
    angled: list = field(default_factory=list)       # planes that are neither square nor chamfers
    cones: list = field(default_factory=list)        # tapers that are neither 45 degree chamfers nor part of a hole
    corners: list = field(default_factory=list)      # conical pieces that do not go round: rounded corners with draft
    skew: list = field(default_factory=list)         # faces at a compound angle, and round ones whose axis is not square to the part
    cyclic: list = field(default_factory=list)
    taken: set = field(default_factory=set)          # ids of faces described by a cyclic profile
    freeform: float = 0.0                            # area fraction the recogniser cannot describe
    tiny: int = 0                                    # bores and pins of lettering size, left to the CAD model
    turned: bool = False

    def planes(self, ax):
        return [f for f in self.faces if f.kind == "plane" and f.ax == ax]

    def in_slot(self, f):
        """Is this plane a wall or the floor of a slot?"""
        for s in self.slots:
            if f.ax == s.ax and min(abs(f.off - s.lo), abs(f.off - s.hi)) > 1e-2:
                continue
            u, v = others(s.ax)
            c = [(f.box[k] + f.box[k + 3]) / 2 - q for k, q in ((u, s.c[0]), (v, s.c[1]))]
            along, across = (c if s.dir == u else c[::-1]) if s.dir >= 0 else (math.hypot(*c), 0.0)
            if abs(along) < s.cc / 2 + s.w / 2 + 1e-3 and abs(across) < s.w / 2 + 1e-3:
                return True
        return False


def others(ax):
    return [i for i in range(3) if i != ax]


def _ax_index(v, tol=1e-5):
    for i in range(3):
        if abs(abs(v[i]) - 1) < tol:
            return i
    return -1


def read_faces(shape, areas=None):
    out = []
    for f in explore(shape, TopAbs_FACE):
        fc = TopoDS.Face_s(f)
        if areas:
            area = areas[len(out)]
        else:
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(fc, g)
            area = g.Mass()
        s = BRepAdaptor_Surface(fc)
        t, rev = s.GetType(), fc.Orientation() == TopAbs_REVERSED
        F = Face("other", area, bbox(fc), topo=fc)
        if t == GeomAbs_Plane:
            pl = s.Plane()
            d, o = pl.Axis().Direction(), pl.Location()
            sg = (-1 if rev else 1) * (1 if pl.Direct() else -1)
            F.kind, F.n = "plane", tuple(sg * v for v in (d.X(), d.Y(), d.Z()))
            F.loc = (o.X(), o.Y(), o.Z())
            F.ax = _ax_index(F.n)
            if F.ax >= 0:
                F.off = r3(F.loc[F.ax])
        elif t in (GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Torus, GeomAbs_Sphere):
            q = {GeomAbs_Cylinder: s.Cylinder, GeomAbs_Cone: s.Cone, GeomAbs_Torus: s.Torus, GeomAbs_Sphere: s.Sphere}[t]()
            if t == GeomAbs_Sphere:
                p = q.Location()
                F.kind, F.r, F.loc, F.concave = "sphere", q.Radius(), (p.X(), p.Y(), p.Z()), rev == q.Position().Direct()
                out.append(F)
                continue
            ax3 = q.Position()
            d, o = ax3.Direction(), ax3.Location()
            F.axis, F.loc = (d.X(), d.Y(), d.Z()), (o.X(), o.Y(), o.Z())
            F.ax = _ax_index(F.axis)
            F.sweep = s.LastUParameter() - s.FirstUParameter()
            F.concave = rev == ax3.Direct()
            v0, v1 = s.FirstVParameter(), s.LastVParameter()
            if t == GeomAbs_Cylinder:
                F.kind, F.r = "cyl", q.Radius()
            elif t == GeomAbs_Cone:
                F.kind, F.angle = "cone", math.degrees(abs(q.SemiAngle()))
                F.r, F.r2 = (abs(q.RefRadius() + v * math.sin(q.SemiAngle())) for v in (v0, v1))
                v0, v1 = v0 * math.cos(q.SemiAngle()), v1 * math.cos(q.SemiAngle())
            else:
                F.kind, F.r, F.r2 = "torus", q.MajorRadius(), q.MinorRadius()
                z = [F.r2 * math.sin(v) for v in [v0, v1] + [math.pi * (k + 0.5) for k in range(-5, 5)] if v0 <= v <= v1]
                v0, v1 = min(z), max(z)
            if F.ax >= 0:
                sg = 1 if F.axis[F.ax] > 0 else -1
                a, b = F.loc[F.ax] + sg * v0, F.loc[F.ax] + sg * v1
                if t == GeomAbs_Cone and a > b:
                    F.r, F.r2 = F.r2, F.r            # r belongs to lo, r2 to hi
                F.lo, F.hi = min(a, b), max(a, b)
        out.append(F)
    return out


def _group_cyl(faces):
    """Merge the split halves of one cylinder. Returns [(face, coverage 0..1, members)]."""
    g = defaultdict(list)
    for f in faces:
        if f.kind == "cyl" and f.ax >= 0:
            a, b = others(f.ax)
            g[(f.ax, round(f.loc[a], 2), round(f.loc[b], 2), round(f.r, 3), f.concave)].append(f)
    out = []
    for fs in g.values():
        fs.sort(key=lambda f: f.lo)
        run = [fs[0]]
        hi = fs[0].hi
        runs = []
        for f in fs[1:]:
            if f.lo > hi + 1e-3:
                runs.append(run)
                run = []
            run.append(f)
            hi = max(hi, f.hi) if len(run) > 1 else f.hi
        runs.append(run)
        for run in runs:
            m = Face(**{**run[0].__dict__})
            m.lo, m.hi = min(f.lo for f in run), max(f.hi for f in run)
            m.area = sum(f.area for f in run)
            m.box = tuple(min(f.box[i] for f in run) for i in range(3)) + tuple(max(f.box[i] for f in run) for i in range(3, 6))
            m.sweep = min(2 * math.pi, sum(f.sweep for f in run))
            cov = m.area / max(2 * math.pi * m.r * (m.hi - m.lo), 1e-9)
            out.append((m, cov, run))
    return out


def recesses(h):
    """The wider steps of a bore, in two lists: (diameter, depth from the face, +1 or -1 for that face) of those open to a
    face, (diameter, low, high) of those closed in between narrower steps."""
    face, inside = [], []
    for i, (d, lo, hi) in enumerate(h.steps):
        if d <= h.d + 1e-3:
            continue
        low = (h.thru or h.entry < 0) and all(s[0] > d - 1e-3 for s in h.steps[:i])
        high = (h.thru or h.entry > 0) and all(s[0] > d - 1e-3 for s in h.steps[i + 1:])
        if low or high:
            face.append((d, r3(h.hi - lo if high else hi - h.lo), 1 if high else -1))
        else:
            inside.append((d, lo, hi))
    return face, inside


def _holes(shape, faces, cyls):
    cl = BRepClass3d_SolidClassifier(shape)

    def inside(p):
        cl.Perform(gp_Pnt(*p), 1e-6)
        return cl.State() == TopAbs_IN

    def at(ax, c, v):
        p = [0, 0, 0]
        a, b = others(ax)
        p[ax], p[a], p[b] = v, c[0], c[1]
        return p
    alone = len(list(explore(shape, TopAbs_SOLID))) == 1                          # touching solids may close each other's holes
    flats = defaultdict(list)
    for f in faces:
        if f.kind == "plane" and f.ax >= 0:
            flats[(f.ax, round(f.off, 2))].append(f)

    def is_open(ax, c, r, v, side, eps):
        """Does the hole break through at its end v? The flat face there tells: it looks outwards, or into the hole."""
        a, b = others(ax)
        around, floor = False, False
        for k in (-0.01, 0, 0.01):
            for f in flats.get((ax, round(round(v, 2) + k, 2)), ()):
                if abs(f.off - v) > 1e-3:
                    continue
                lo, hi = (f.box[a] - c[0], f.box[b] - c[1]), (f.box[a + 3] - c[0], f.box[b + 3] - c[1])
                if max(lo) <= 0 <= min(hi):          # its box holds the axis
                    out = f.n[ax] * side > 0
                    around |= out and max(lo) < -r + 1e-3 and min(hi) > r - 1e-3
                    floor |= not out and min(lo) > -r - 1e-3 and max(hi) < r + 1e-3
        if alone and around and not floor:
            return True
        ring = [(c[0] + (1.01 * r + 0.01) * math.cos(t), c[1] + (1.01 * r + 0.01) * math.sin(t)) for t in (0.3, 1.9, 3.4, 5.0)]
        goes_on = sum(inside(at(ax, q, v + side * eps)) for q in ring) >= 3          # material still stands around the end
        if floor and (goes_on or not around):        # also a floor with a smaller opening in it: the bore does not go through
            return False
        if inside(at(ax, c, v + side * eps)):
            return False
        # The bore may go on with another surface, up to a domed or sculpted floor.
        return not goes_on or not any(inside(at(ax, c, v + side * r * i / 8)) for i in range(1, 17))

    def closed(ax, c, r, v, side):
        """Is this end a lip? Then the space behind it is hardly wider than the bore, and has a floor close behind."""
        def solid(k, d, z):
            return inside(at(ax, (c[0] + k * r * math.cos(d), c[1] + k * r * math.sin(d)), v + side * r * z))
        turns = (0.3, 1.9, 3.4, 5.0)
        return sum(any(solid(k, d, 0.02) for k in (1.03, 1.07, 1.12, 1.18, 1.25)) for d in turns) >= 3 and \
            sum(any(solid(0.9, d, z / 16) for z in range(1, 33)) for d in turns) >= 3
    stacks, centre = defaultdict(list), {}
    used = set()
    for m, cov, run in cyls:
        if m.concave and (cov > 0.6 or m.sweep > 1.9 * math.pi):
            a, b = others(m.ax)
            centre.setdefault((m.ax, round(m.loc[a], 2), round(m.loc[b], 2)), (round(m.loc[a], 4) + 0.0, round(m.loc[b], 4) + 0.0))
            stacks[(m.ax, round(m.loc[a], 2), round(m.loc[b], 2))].append(("cyl", 2 * m.r, 2 * m.r, m.lo, m.hi))
            used.update(id(f) for f in run)
    for f in faces:
        if f.kind == "cone" and f.concave and f.ax >= 0:
            a, b = others(f.ax)
            k = (f.ax, round(f.loc[a], 2), round(f.loc[b], 2))
            if k in stacks:
                stacks[k].append(("cone", 2 * f.r, 2 * f.r2, f.lo, f.hi, f))
                used.add(id(f))
    for f in faces:                                  # a rounded floor or mouth belongs to the bore: it ends at the flat face behind it
        ends = [(f.ax, f.lo, f.hi, f.r + (f.r2 if f.concave else -f.r2))] if f.kind == "torus" and f.ax >= 0 else \
            [(k, f.loc[k], f.loc[k] + (f.r if f.box[k] + f.box[k + 3] > 2 * f.loc[k] else -f.r), f.r)
             for k in range(3)] if f.kind == "sphere" and f.concave else []
        for ax, lo, hi, r in ends:
            a, b = others(ax)
            el = stacks.get((ax, round(f.loc[a], 2), round(f.loc[b], 2)), [])
            lo, hi = min(lo, hi), max(lo, hi)
            for i, (kind, d, d2, e0, e1, *_) in enumerate(el):
                if kind == "cyl" and abs(d / 2 - r) < 1e-2 and (abs(e1 - lo) < 1e-2 or abs(e0 - hi) < 1e-2):
                    el[i] = (kind, d, d2, min(e0, lo), max(e1, hi))
    holes = []
    for (ax, u, v), el in stacks.items():
        el.sort(key=lambda e: (e[3], e[4]))
        runs, run = [], [el[0]]
        for e in el[1:]:
            if e[3] > max(x[4] for x in run) + 1e-2:
                runs.append(run)
                run = []
            run.append(e)
        runs.append(run)
        for run in runs:
            cy = [e for e in run if e[0] == "cyl"]
            if not cy:
                continue
            lo, hi = min(e[3] for e in run), max(e[4] for e in run)
            eps = 1e-3 * max(1, hi - lo)
            c = centre.get((ax, u, v), (u, v))           # the key is rounded, the size on the drawing must not be
            r_lo, r_hi = (max(e[1] for e in cy if abs(e[k] - v) < 1e-3) / 2 if any(abs(e[k] - v) < 1e-3 for e in cy) else 0
                          for k, v in ((3, lo), (4, hi)))
            open_lo = is_open(ax, c, r_lo, lo, -1, eps) if r_lo else not inside(at(ax, c, lo - eps))
            open_hi = is_open(ax, c, r_hi, hi, 1, eps) if r_hi else not inside(at(ax, c, hi + eps))
            if open_lo and open_hi and r_lo and r_hi and hi - lo < min(r_lo, r_hi):
                open_lo, open_hi = not closed(ax, c, r_lo, lo, -1), not closed(ax, c, r_hi, hi, 1)
            d = min(e[1] for e in cy)
            core = [e for e in cy if e[1] == d]
            clo, chi = min(e[3] for e in core), max(e[4] for e in core)
            h = Hole(ax, c, d, lo, hi, thru=open_lo and open_hi)
            big = sorted((e for e in cy if e[1] > d + 1e-3), key=lambda e: -e[1])
            h.entry = (1 if open_hi else -1) if not h.thru else \
                (1 if not big or big[0][3] >= clo - 1e-6 and big[0][4] > chi - 1e-6 else -1)
            h.steps = sorted({(r3(e[1]), r3(e[3]), r3(e[4])) for e in cy}, key=lambda s: s[1])
            if len({s[0] for s in h.steps}) == 2 and len(big) == 1:
                h.cbore = next((q[:2] for q in recesses(h)[0]), None)
            cones = defaultdict(list)                    # split halves together
            for e in run:
                if e[0] == "cone":
                    cones[tuple(map(r3, e[1:5]))].append(e[5])
            for (d0, d1, e0, e1), fs in cones.items():
                dmax, dmin = max(d0, d1), min(d0, d1)
                sink = (r3(dmax), round(2 * math.degrees(math.atan2((dmax - dmin) / 2, max(e1 - e0, 1e-9)))))
                if not h.thru and dmin < 1e-2:           # the drill point is not a size of its own
                    continue
                # A countersink starts at the bore and opens at 60 degrees or more. The chamfer of a small hole is given the same way.
                if d - 1e-2 <= dmin < 1.1 * d and not big and sink[1] > 55 and dmax > d * (1.15 if sink[1] == 90 else 1.25) and h.csk in (None, sink):
                    h.csk_both, h.csk = h.csk == sink, sink
                    if h.thru:
                        h.entry = 1 if d1 > d0 else -1
                else:                                    # chamfers at the mouth and tapers between two bores get notes of their own
                    used.difference_update(id(f) for f in fs)
            # Depth of a blind hole is the full-diameter depth from its opening, tip excluded.
            h.depth = (hi - clo) if h.entry > 0 else (chi - lo)
            end, r = (lo - eps, r_lo) if h.entry > 0 else (hi + eps, r_hi)
            rim = [(c[0] + 0.95 * r * math.cos(t), c[1] + 0.95 * r * math.sin(t)) for t in (0.3, 1.9, 3.4, 5.0)]
            h.odd = not h.thru and r > 0 and not inside(at(ax, c, end)) and not all(inside(at(ax, q, end)) for q in rim)
            holes.append(h)
    return holes, used


def _slots(shape, cyls, used):
    cl = BRepClass3d_SolidClassifier(shape)

    def solid(ax, u, v, at):
        p = [0, 0, 0]
        a, b = others(ax)
        p[ax], p[a], p[b] = at, u, v
        cl.Perform(gp_Pnt(*p), 1e-6)
        return cl.State() == TopAbs_IN

    def walled(a, b, d):
        """Empty between the two round ends, with material on both sides."""
        u, v = others(a.ax)
        du, dv = (b.loc[u] - a.loc[u]) / d, (b.loc[v] - a.loc[v]) / d
        z, w, ok = (a.lo + a.hi) / 2, a.r * 1.02 + 0.02, 0
        for t in (0.3, 0.5, 0.7):
            x, y = a.loc[u] + du * d * t, a.loc[v] + dv * d * t
            if solid(a.ax, x, y, z):
                return False
            ok += solid(a.ax, x - dv * w, y + du * w, z) and solid(a.ax, x + dv * w, y - du * w, z)
        return ok >= 2
    half = [(m, run) for m, cov, run in cyls
            if m.concave and not any(id(f) in used for f in run) and 0.42 < cov < 0.58]
    slots, taken = [], set()
    for i, (a, ra) in enumerate(half):
        best = None
        for j, (b, rb) in enumerate(half):
            if j <= i or i in taken or j in taken or a.ax != b.ax or abs(a.r - b.r) > 1e-3 or abs(a.lo - b.lo) > 1e-2:
                continue
            u, v = others(a.ax)
            dist = math.hypot(a.loc[u] - b.loc[u], a.loc[v] - b.loc[v])
            # The two ends must bulge away from each other.
            ca = [(a.box[k] + a.box[k + 3]) / 2 - a.loc[k] for k in (u, v)]
            sep = [b.loc[u] - a.loc[u], b.loc[v] - a.loc[v]]
            if ca[0] * sep[0] + ca[1] * sep[1] < 0 and (best is None or dist < best[0]) and dist > 1e-3 and walled(a, b, dist):
                best = (dist, j, b, rb)
        if best:
            d, j, b, rb = best
            taken |= {i, j}
            used.update(id(f) for f in ra + rb)
            u, v = others(a.ax)
            dr = u if abs(a.loc[v] - b.loc[v]) < 1e-3 else v if abs(a.loc[u] - b.loc[u]) < 1e-3 else -1
            slots.append(Slot(a.ax, ((a.loc[u] + b.loc[u]) / 2, (a.loc[v] + b.loc[v]) / 2), 2 * a.r, d, dr, a.lo, a.hi))
    return slots


def _vertices(face):
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    out = []
    for v in explore(face, TopAbs_VERTEX):
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))
        out.append((p.X(), p.Y(), p.Z()))
    return out


def _repeat(angles):
    """Largest n >= 5 such that a turn by 360/n maps this set of angles onto itself."""
    ang = []
    for t in sorted(angles):                             # faces split by a seam sit at the same angle
        if not ang or t - ang[-1] > 0.3 and (t - ang[0]) % 360 < 359.7:
            ang.append(t)
    for n in range(len(ang), 4, -1):
        if len(ang) % n == 0 and all(min(abs((t + 360 / n - q + 180) % 360 - 180) for q in ang) < 0.4 for t in ang):
            return n
    return 0


def find_cyclic(F, used):
    """Look for profiles that repeat five or more times about the axis of a hole, a boss or the part."""
    out, gone = [], set()
    axes = [(h.ax, h.c) for h in F.holes] + [(m.ax, tuple(m.loc[k] for k in others(m.ax))) for m in F.bosses]
    axes += [(ax, tuple((F.box[k] + F.box[k + 3]) / 2 for k in others(ax))) for ax in range(3)]
    done = set()
    for ax, c in axes:
        k = (ax, round(c[0], 2), round(c[1], 2))
        if k in done:
            continue
        done.add(k)
        a, b = others(ax)
        lat, land = [], []
        for f in F.faces:
            if id(f) in used or id(f) in gone:
                continue
            if f.kind == "plane" and abs(f.n[ax]) < 1e-6:
                p = ((f.box[a] + f.box[a + 3]) / 2 - c[0], (f.box[b] + f.box[b + 3]) / 2 - c[1])
                off = f.n[a] * p[0] + f.n[b] * p[1]
                lat.append((f, ("p", float(f"{f.area:.2g}"), round(math.hypot(*p), 1), round(abs(off), 1)), p, off))
            elif f.kind == "cyl" and f.ax == ax and f.sweep < 1.9 * math.pi:
                p = (f.loc[a] - c[0], f.loc[b] - c[1])
                if math.hypot(*p) < 1e-2:
                    land.append(f)
                else:
                    lat.append((f, ("c", round(f.r, 2), round(math.hypot(*p), 1), f.concave), p, 1))
        if len(lat) < 5:
            continue
        g = defaultdict(list)
        for f, sig, p, off in lat:
            g[sig].append((f, math.degrees(math.atan2(p[1], p[0])) % 360, off))
        spots = {}

        def radii(f):
            """Distances from the axis to the ends of this face, and to the crown of an arc."""
            if id(f) not in spots:
                pts = [(v[a] - c[0], v[b] - c[1]) for v in _vertices(f.topo)]
                p = (f.loc[a] - c[0], f.loc[b] - c[1])
                d = math.hypot(*p)
                if f.kind == "cyl" and d > 1e-2:
                    s = BRepAdaptor_Surface(TopoDS.Face_s(f.topo))
                    u0, u1, v0 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter()
                    arc = [s.Value(u0 + (u1 - u0) * i / 16, v0).Coord() for i in range(17)]
                    for sg in (1, -1):
                        q = [p[k] * (1 + sg * f.r / d) for k in (0, 1)]
                        if min(math.hypot(w[a] - c[0] - q[0], w[b] - c[1] - q[1]) for w in arc) <= f.r * (u1 - u0) / 30:
                            pts.append(q)
                spots[id(f)] = [(math.hypot(*q), math.degrees(math.atan2(q[1], q[0]))) for q in pts] or [(0.0, 0.0)]
            return [r for r, _ in spots[id(f)]]
        sets = []                                        # [n, faces, rmin, rmax]
        for fs in g.values():
            n = _repeat([x[1] for x in fs]) if len(fs) >= 5 else 0
            if n:
                r = [q for x in fs for q in radii(x[0])]
                sets.append([n, fs, min(r), max(r)])
        # Faces of one tooth share a radial band. Teeth outside and a spline inside stay apart.
        sets.sort(key=lambda q: q[2])
        bands = []
        for n, fs, r0, r1 in sets:
            # Left and right flanks may show up as one set of 2n, hence the factor of two.
            q = next((q for q in bands if r0 <= q[3] + 0.02 * r1 and n in (q[0], 2 * q[0], q[0] / 2)), None)
            if q:
                q[0], q[3] = min(n, q[0]), max(q[3], r1)
                q[1] = q[1] + fs
            else:
                bands.append([n, list(fs), r0, r1])
        regular = {id(x[0]) for q in bands for x in q[1]}
        for n, fs, r0, r1 in bands:
            faces = [x[0] for x in fs]
            own = {id(f) for f in faces}
            lo, hi = min(f.box[ax] for f in faces), max(f.box[ax + 3] for f in faces)
            near = [f for f, *_ in lat if (id(f) in own or id(f) not in regular) and f.box[ax] < hi - 1e-3 and f.box[ax + 3] > lo + 1e-3
                    and r0 - 1e-2 < sum(radii(f)) / len(radii(f)) < r1 + 1e-2]
            if len([f for f in near if id(f) in own]) < 0.75 * len(near):
                continue
            tipv = max((q for f in faces if radii(f) for q in spots[id(f)]), default=(0, 0))
            tops = [f for f in land if f.lo >= lo - 1e-2 and f.hi <= hi + 1e-2 and r0 - 1e-2 <= f.r <= r1 + 1e-2]
            rad = [r0, r1] + [f.r for f in tops]
            # A flat root touches its circle at the middle, not at its corners.
            rad += [abs(o) for f, _, o in fs if f.kind == "plane" and abs(o) > 0.97 * math.hypot(
                (f.box[a] + f.box[a + 3]) / 2 - c[0], (f.box[b] + f.box[b + 3]) / 2 - c[1])]
            flat = [x for x in fs if x[0].kind == "plane"]
            facing = tops or [x[0] for x in fs]
            if tops:                                     # lands on the outside are convex, in a bore they are concave
                internal = sum(f.concave for f in facing) > len(facing) / 2
            else:
                internal = sum(x[2] < 0 for x in flat) > 0.6 * len(flat) if flat else False
            hexa = n == 6 and len(flat) == len(fs) == 6
            root = 2 * abs(flat[0][2]) if hexa else 2 * min(rad)
            C = Cyclic(ax, (r3(c[0]), r3(c[1])), n, r3(2 * max(rad)), r3(root), lo, hi, hexa, internal, faces + tops, tipv[1])
            if C.tip - C.root < 1e-2:
                continue
            arcs = [(f.loc[a], f.loc[b], f.r) for f in faces if f.kind == "cyl"]
            touch = lambda f: sum(abs(abs(f.n[a] * (u - f.loc[a]) + f.n[b] * (v - f.loc[b])) - r) < 2e-3 for u, v, r in arcs)
            ends = Counter(q for f in faces for q in {(round(v[a], 2), round(v[b], 2)) for v in _vertices(f.topo)})
            if arcs and set(ends.values()) == {2} and all(touch(x[0]) > 1 for x in flat):        # one closed line
                C.arcs = tuple(sorted({(r3(r), r3(2 * math.hypot(u - c[0], v - c[1]))) for u, v, r in arcs}, key=lambda t: -t[1]))
            gone |= {id(f) for f in C.faces}
            out.append(C)
    return out


def flank_angle(F, C):
    """Included angle of the space between two teeth, degrees, or None for curved flanks."""
    a, b = others(C.ax)
    fl = []
    for f in C.faces:
        if f.kind != "plane":
            continue
        p = ((f.box[a] + f.box[a + 3]) / 2 - C.c[0], (f.box[b] + f.box[b + 3]) / 2 - C.c[1])
        d = math.hypot(*p)
        if abs(f.n[a] * p[0] + f.n[b] * p[1]) < 0.9 * d:              # root and tip flats face outward
            fl.append((math.atan2(p[1], p[0]), f, p))
    fl.sort(key=lambda t: t[0])
    for (t1, f1, p1), (t2, f2, p2) in zip(fl, fl[1:]):
        # The normals of the two flanks of one space point at each other.
        if -f1.n[a] * math.sin(t1) + f1.n[b] * math.cos(t1) > 0 > -f2.n[a] * math.sin(t2) + f2.n[b] * math.cos(t2):
            c = -(f1.n[a] * f2.n[a] + f1.n[b] * f2.n[b])
            return round(math.degrees(math.acos(max(-1, min(1, c)))), 1), p1
    return None


def fillet_runs(F, fillets):
    """How often fillets of one radius occur: faces that go on into each other are one run, also through the small blend at a corner."""
    ids = {id(f) for f in fillets}
    r = max((f.r2 if f.kind == "torus" else f.r for f in fillets), default=0)
    fs = fillets + [f for f in F.faces if f.kind in ("other", "sphere") and f.area < 10 * r * r and id(f) not in ids]
    at, top = defaultdict(list), list(range(len(fs)))

    def root(k):
        while top[k] != k:
            k = top[k]
        return k
    for k, f in enumerate(fs):
        for e in {hash(e) for e in explore(f.topo, TopAbs_EDGE)}:
            at[e].append(k)
    for ks in at.values():
        for k in ks[1:]:
            top[root(k)] = root(ks[0])
    return len({root(k) for k in range(len(fillets))})


def _chains(chamfers):
    """Chamfer faces that belong together, because the cutter goes along them without a stop.
    Takes [(face, size)], gives [(number of the chain, does it close a ring around an outline)]."""
    at, link = defaultdict(set), [set() for _ in chamfers]
    for k, (f, _) in enumerate(chamfers):
        for e in explore(f.topo, TopAbs_EDGE):
            if f.kind != "cone" or BRepAdaptor_Curve(TopoDS.Edge_s(e)).GetType() != GeomAbs_Circle:      # its rim meets another cut
                at[hash(e)].add(k)
    for ks in at.values():
        for i in ks:
            link[i] |= {j for j in ks if j != i and chamfers[i][1] == chamfers[j][1]}

    def runs(near):
        seen, out = set(), []
        for i in range(len(near)):
            run, todo = [], [i]
            while todo:
                k = todo.pop()
                if k not in seen:
                    seen.add(k)
                    run.append(k)
                    todo += near[k]
            out += [run] if run else []
        return out
    rings = [r for r in runs(link) if len(r) > 2 and all(len(link[k]) == 2 for k in r)]
    closed = {k for r in rings for k in r}
    # An open chain goes on through rounded corners only. At a sharp corner the next chamfer begins.
    soft = [{j for j in ks if "cone" in (chamfers[i][0].kind, chamfers[j][0].kind)} - closed for i, ks in enumerate(link)]
    out = [None] * len(chamfers)
    for n, r in enumerate(rings + [r for r in runs(soft) if r[0] not in closed]):
        for k in r:
            out[k] = (n, k in closed)
    return out


def analyse(shape, box=None, areas=None) -> Features:
    """All features of a solid. Pass the box and the face areas when they are known: both are slow to compute."""
    b = box or bbox(shape, optimal=True)
    F = Features(size=tuple(b[i + 3] - b[i] for i in range(3)), box=b)
    F.faces = faces = read_faces(shape, areas)
    total = sum(f.area for f in faces) or 1
    cyls = _group_cyl(faces)
    F.holes, used = _holes(shape, faces, cyls)
    F.slots = _slots(shape, cyls, used)
    # Engraved lettering falls apart into bores and round ends that nobody can make or read as such.
    tiny = lambda d: d < 0.1 and d < 0.01 * max(F.size)
    F.tiny = sum(tiny(h.d) for h in F.holes) + sum(tiny(s.w) for s in F.slots)
    F.holes, F.slots = [h for h in F.holes if not tiny(h.d)], [s for s in F.slots if not tiny(s.w)]
    cl = BRepClass3d_SolidClassifier(shape)
    for s in F.slots:
        a, c = others(s.ax)
        res = []
        for v in (s.lo - 1e-2, s.hi + 1e-2):
            p = [0, 0, 0]
            p[s.ax], p[a], p[c] = v, s.c[0], s.c[1]
            cl.Perform(gp_Pnt(*p), 1e-6)
            res.append(cl.State() != TopAbs_IN)
        s.thru, s.entry = all(res), (1 if res[1] else -1)
    small = min(x for x in F.size) or 1
    for m, cov, run in cyls:                          # bosses first: they are candidate axes for repeated profiles
        if not m.concave and (cov > 0.6 or m.sweep > 1.9 * math.pi) and not any(id(f) in used for f in run):
            if tiny(2 * m.r):
                F.tiny += 1
            else:
                F.bosses.append(m)
            used.update(id(f) for f in run)
    for h in F.holes:
        if not h.thru:                                   # a boss stands in it
            core = [m.r for m in F.bosses if m.ax == h.ax and math.dist([m.loc[k] for k in others(m.ax)], h.c) < 1e-2
                    and m.r < h.d / 2 - 1e-3 and min(m.hi, h.hi) - max(m.lo, h.lo) > 0.4 * (h.hi - h.lo)]
            if core:
                h.core, h.odd = r3(2 * max(core)), False
    F.cyclic = find_cyclic(F, used)
    for c in F.cyclic:
        used.update(id(f) for f in c.faces)
    for m, cov, run in cyls:
        if any(id(f) in used for f in run):
            continue
        a, c = others(m.ax)
        pts = []
        for f in (m, max(run, key=lambda f: f.area)):    # the middle of the whole arc, and of its largest piece
            mu, mv = ((f.box[k] + f.box[k + 3]) / 2 for k in (a, c))
            d = math.hypot(mu - m.loc[a], mv - m.loc[c]) or 1
            pts.append((m.loc[a] + (mu - m.loc[a]) / d * m.r, m.loc[c] + (mv - m.loc[c]) / d * m.r))
        F.rounds.append(Round(m.ax, (m.loc[a], m.loc[c]), m.r, not m.concave, (m.lo + m.hi) / 2, *pts, m.lo, m.hi, run))
    F.taken = {id(f) for c in F.cyclic for f in c.faces}
    spot = lambda f: (f.ax, f.concave, r3(f.lo), r3(f.hi), *(round(f.loc[k], 2) for k in others(f.ax)))
    turn = defaultdict(float)                            # how far round each cone goes, split halves together
    for f in faces:
        if f.kind == "cone" and f.ax >= 0:
            turn[spot(f)] += f.sweep
    cham = []                                            # (face, entry of F.chamfers)
    for f in faces:
        if id(f) in F.taken:
            continue
        if f.kind == "plane" and f.ax < 0:
            z = [i for i in range(3) if abs(f.n[i]) < 1e-6]
            if len(z) == 1:
                u, v = others(z[0])
                la, lb = f.box[u + 3] - f.box[u], f.box[v + 3] - f.box[v]
                mid = tuple((f.box[i] + f.box[i + 3]) / 2 for i in range(3))
                if abs(la - lb) < 1e-3 and la < 0.3 * small + 1e-6:
                    cham.append((f, (z[0], r3(la), r3(lb), mid)))
                else:
                    F.angled.append((z[0], f))
            else:
                F.skew.append(f)
        elif f.kind in ("cyl", "cone") and f.ax < 0:
            F.skew.append(f)
        elif f.kind == "cone" and id(f) not in used:
            whole = turn[spot(f)] > 1.5 * math.pi
            if abs(f.angle - 45) < 0.1 and f.hi - f.lo < 0.3 * small:
                a, c = others(f.ax)
                p = [0, 0, 0]
                p[f.ax], p[a], p[c] = (f.lo + f.hi) / 2, f.loc[a], f.loc[c]
                if f.concave and not whole:              # -1: along an inside corner, where no view shows its profile
                    cham.append((f, (-1, r3(f.hi - f.lo), 0, tuple((f.box[i] + f.box[i + 3]) / 2 for i in range(3)))))
                else:                                    # +10: turned chamfer
                    cham.append((f, (f.ax + 10, r3(f.hi - f.lo), (f.r + f.r2) / 2, tuple(p))))
            elif whole:
                F.cones.append(f)
            else:                                        # a rounded corner with draft
                F.corners.append(f)
    chain = _chains([(f, c[1]) for f, c in cham])
    F.chamfers = list({(c[0], c[1], round(c[2], 2), tuple(round(v, 1) for v in c[3])): (*c, *chain[k])
                       for k, (_, c) in enumerate(cham)}.values())                       # split faces count once
    known = sum(f.area for f in faces if (f.kind in ("plane", "cyl", "cone") and (f.ax >= 0 or f.kind == "plane"))
                or f.kind in ("torus", "sphere"))
    F.freeform = max(0.0, 1 - known / total)
    F.turned = turned_axis(F) is not None
    return F


def turned_axis(F: Features):
    """(axis index, centre) when the part is a body of revolution with secondary features at most."""
    cand = [(m.r, m.ax, tuple(r3(m.loc[k]) for k in others(m.ax))) for m in F.bosses]
    cand += [(q.tip / 2, q.ax, q.c) for q in F.cyclic if not q.internal]
    if not cand:
        return None
    r, ax, ctr = max(cand)
    a, c = others(ax)
    mid = [abs((F.box[k] + F.box[k + 3]) / 2 - q) for k, q in ((a, ctr[0]), (c, ctr[1]))]
    round_ = max(mid) < 1e-2 * F.size[a] and abs(F.size[a] - F.size[c]) < 1e-2 * F.size[a]       # a ball or cone is widest
    if max(F.size[a], F.size[c]) > 2 * r * 1.01 and not round_:
        return None
    tot = rev = 0.0
    for f in F.faces:
        tot += f.area
        if id(f) in F.taken:
            rev += f.area
        elif f.kind == "plane":
            rev += f.area if f.ax == ax else 0
        elif (f.axis and f.ax == ax or f.kind == "sphere") and math.hypot(f.loc[a] - ctr[0], f.loc[c] - ctr[1]) < 1e-2:
            rev += f.area
    return (ax, ctr) if rev / tot > 0.62 else None


# ----------------------------------------------------------------- patterns
def group_holes(holes):
    g = defaultdict(list)
    for h in holes:
        g[h.spec()].append(h)
    return [v for _, v in sorted(g.items(), key=lambda kv: (-len(kv[1]), -kv[1][0].d))]


def bolt_circle(hs, F=None):
    """(centre, diameter, first angle) when three or more equally spaced holes share a pitch circle.

    Four holes in a square also share a circle, but belong to linear dimensions. With F given, a square only
    counts when something round of a fair size sits at its centre: a pilot bore, a hub or a round flange, not one more screw hole.
    Holes in line with each other, as in two flanges, count as one place."""
    if len(hs) < 3 or len({h.ax for h in hs}) != 1:
        return None
    at = list({(round(h.c[0], 2), round(h.c[1], 2)): h.c for h in hs}.values())
    n = len(at)
    if n < 3 or len(hs) % n:
        return None
    cx, cy = sum(c[0] for c in at) / n, sum(c[1] for c in at) / n
    rs = [math.hypot(c[0] - cx, c[1] - cy) for c in at]
    if min(rs) < 1e-3 or max(rs) - min(rs) > 2e-2:
        return None
    ang = sorted(math.degrees(math.atan2(c[1] - cy, c[0] - cx)) % 360 for c in at)
    gaps = [(ang[(i + 1) % n] - ang[i]) % 360 for i in range(n)]
    eq = max(gaps) - min(gaps) < 0.1
    if not eq:
        return None
    if F and n == 4:
        ax = hs[0].ax
        a, b = others(ax)
        mids = [(h.c, max([h.d] + [s[0] for s in h.steps])) for h in F.holes if h.ax == ax] + [(q.c, q.tip) for q in F.cyclic if q.ax == ax] + \
               [((m.loc[a], m.loc[b]), 2 * m.r) for m in F.bosses if m.ax == ax]
        if not any(math.hypot(c[0] - cx, c[1] - cy) < 2e-2 and d > 0.7 * rs[0] for c, d in mids):
            return None
    return (r3(cx), r3(cy)), r3(2 * rs[0]), ang[0]


# ISO 261 coarse tap drills: modelled hole diameter -> thread
TAP = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5.0, "M8": 6.8, "M10": 8.5, "M12": 10.2,
       "M16": 14.0, "M20": 17.5, "M24": 21.0}
PITCH = {"M2": .4, "M2.5": .45, "M3": .5, "M4": .7, "M5": .8, "M6": 1, "M8": 1.25, "M10": 1.5, "M12": 1.75,
         "M16": 2, "M20": 2.5, "M24": 3}


def thread_for(hole_d, screw_d):
    for m, drill in TAP.items():
        nom = float(m[1:])
        if abs(nom - screw_d) < 0.06 * nom and nom > hole_d and abs(hole_d - drill) <= max(0.12, 0.04 * nom):
            return f"{m} X {PITCH[m]:g}"
    return ""
