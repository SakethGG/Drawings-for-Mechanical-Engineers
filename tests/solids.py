"""Small test solids, made with the geometry kernel alone, so the tests need no modelling package."""
import math

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism, BRepPrimAPI_MakeSphere
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.TopTools import TopTools_ListOfShape

from mechdraw.loader import Part, bbox, explore
from mechdraw.part_sheet import PartSheet
from mechdraw.standards import Options

AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


def box(x, y, z, at=(0, 0, 0)):
    return BRepPrimAPI_MakeBox(gp_Pnt(*at), x, y, z).Shape()


def cyl(d, length, at=(0, 0, 0), axis="z"):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*AXES[axis])), d / 2, length).Shape()


def cone(d1, d2, length, at=(0, 0, 0), axis="z"):
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(*at), gp_Dir(*AXES[axis])), d1 / 2, d2 / 2, length).Shape()


def ball(d, at):
    return BRepPrimAPI_MakeSphere(gp_Pnt(*at), d / 2).Shape()


def prism(points, length, z=0):
    """Polygon in the plane z, pulled up."""
    p = BRepBuilderAPI_MakePolygon()
    for x, y in points:
        p.Add(gp_Pnt(x, y, z))
    p.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(p.Wire()).Face(), gp_Vec(0, 0, length)).Shape()


def _edges(s, pick):
    """The edges for which pick(middle of the edge) is true."""
    for e in explore(s, TopAbs_EDGE):
        c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
        if pick(c.Value((c.FirstParameter() + c.LastParameter()) / 2).Coord()):
            yield TopoDS.Edge_s(e)


def rounded(s, r, pick):
    f = BRepFilletAPI_MakeFillet(s)
    for e in _edges(s, pick):
        f.Add(r, e)
    return f.Shape()


def chamfered(s, leg, pick):
    f = BRepFilletAPI_MakeChamfer(s)
    for e in _edges(s, pick):
        f.Add(leg, e)
    return f.Shape()


def cut(s, *tools):
    op, body, cutters = BRepAlgoAPI_Cut(), TopTools_ListOfShape(), TopTools_ListOfShape()
    body.Append(s)
    for t in tools:
        cutters.Append(t)
    op.SetArguments(body)
    op.SetTools(cutters)                                 # all at once: much faster for hundreds of holes
    op.Build()
    return op.Shape()


def fuse(s, *more):
    for t in more:
        s = BRepAlgoAPI_Fuse(s, t).Shape()
    u = ShapeUpgrade_UnifySameDomain(s, True, True, True)
    u.Build()
    return u.Shape()


def moved(s, by):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*by))
    return BRepBuilderAPI_Transform(s, t, True).Shape()


def tilted(s, at, axis, angle):
    """Turned about an axis through `at`, in degrees."""
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*at), gp_Dir(*axis)), math.radians(angle))
    return BRepBuilderAPI_Transform(s, t, True).Shape()


def mirrored(s):
    """The left-hand version of a right-hand part."""
    t = gp_Trsf()
    t.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
    return BRepBuilderAPI_Transform(s, t, True).Shape()


def save_step(path, *shapes):
    """Several unnamed solids side by side in one file."""
    w = STEPControl_Writer()
    for s in shapes:
        w.Transfer(s, STEPControl_AsIs)
    w.Write(str(path))


def slot(length, width, depth, at):
    """Slot along x, cut down from height at[2]."""
    x, y, z = at
    r = (length - width) / 2
    return fuse(box(2 * r, width, depth, (x - r, y - width / 2, z - depth)), cyl(width, depth, (x - r, y, z - depth)), cyl(width, depth, (x + r, y, z - depth)))


def part(shape, name="TEST PART", pid="P001"):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    b = bbox(shape)
    p = Part(id=pid, name=name, shape=shape, volume=g.Mass(), area=0, size=tuple(b[i + 3] - b[i] for i in range(3)), color=(.7, .74, .8))
    p.number, p.kind = "T-001", "make"
    return p


def draw(shape, **opts):
    """One detail sheet and the plan behind it."""
    o = Options.from_dict({"sheet": "A3", **opts})
    s = PartSheet(part(shape), o)
    return s.build(), s.plan, o


def words(sheet, *roles):
    return [p.s for p in sheet.prims if hasattr(p, "s") and isinstance(p.s, str) and (not roles or p.role in roles)]


def plate():
    """100 x 60 x 20 with four counterbored holes, a slot and a blind hole that opens at the bottom."""
    s = box(100, 60, 20)
    for x in (12, 88):
        for y in (12, 48):
            s = cut(s, cyl(6.6, 20, (x, y, 0)), cyl(11, 6, (x, y, 14)))
    return cut(s, slot(30, 8, 20, (50, 30, 20)), cyl(10, 7, (30, 30, 0)))


def cup(floor=0.0, notches=0):
    """Ø40 x 25 along x with a Ø30 bore, 18 deep, open at x = 0. floor: radius between wall and bottom. notches: round ones in the rim."""
    s = cut(cyl(40, 25, axis="x"), cyl(30, 18, axis="x"))
    if floor:
        s = rounded(s, floor, lambda p: abs(p[0] - 18) < 1e-6)
    for i in range(notches // 2):
        s = cut(s, cyl(8, 60, (0, 0, -30)) if i == 0 else cyl(8, 60, (0, -30, 0), "y"))
    return s


def star(n=5, big=30, small=16, r=2):
    """Points of a star with n rounded tips and valleys, as a prism 6 high."""
    P = [((big if i % 2 == 0 else small) / 2, math.pi * i / n) for i in range(2 * n)]
    s = prism([(q * math.cos(t), q * math.sin(t)) for q, t in P], 6)
    return rounded(s, r, lambda p: abs(p[2] - 3) < 1e-6)


def shaft():
    """Two bearing seats of 20 either side of a 30 shoulder, and one 12 end."""
    return fuse(cyl(20, 25, (0, 0, 0), "x"), cyl(30, 40, (25, 0, 0), "x"), cyl(20, 18, (65, 0, 0), "x"), cyl(12, 30, (83, 0, 0), "x"))


# ---- parts in the style of textbook exercises
def ring(n, pcd, start=0.0):
    """Points on a pitch circle."""
    return [(pcd / 2 * math.cos(math.radians(start + 360 * i / n)), pcd / 2 * math.sin(math.radians(start + 360 * i / n))) for i in range(n)]


def diamond_flange():
    """Two R17 ends 96 apart, joined to a Ø64 hub by tangent lines. One cross hole through the wall of the hub."""
    c = (32 - 17) / 48
    n = math.sqrt(1 - c * c)
    half = [(32 * c, 32 * n), (48 + 17 * c, 17 * n), (48 + 17 * c, -17 * n), (32 * c, -32 * n)]
    s = fuse(prism(half + [(-x, -y) for x, y in half], 14, 19), *(cyl(d, 14, (x, 0, 19)) for d, x in ((64, 0), (34, 48), (34, -48))), cyl(64, 19))
    return cut(s, cyl(41, 33), cyl(14, 14, (48, 0, 19)), cyl(14, 14, (-48, 0, 19)), cyl(6, 40, (0, -40, 11), "y"))


def hub():
    """Flange Ø140 x 19 with a hub Ø70, a Ø38 bore, a fillet of 3 between them and four holes on Ø108."""
    s = rounded(fuse(cyl(140, 19, axis="x"), cyl(70, 54, axis="x")), 3, lambda p: abs(p[0] - 19) < 1e-6 and abs(math.hypot(p[1], p[2]) - 35) < 1e-3)
    return cut(s, cyl(38, 54, axis="x"), *(cyl(13, 19, (0, y, z), "x") for y, z in ring(4, 108)))


def three_ears():
    """A bush Ø70 with two flanges of three ears, each with a Ø12 hole on a pitch circle of 90."""
    s = cyl(70, 60)
    for z in (0, 52):
        for i, (x, y) in enumerate(ring(3, 90, 90)):
            s = fuse(s, cyl(25, 8, (x, y, z)), tilted(box(45, 25, 8, (0, -12.5, z)), (0, 0, 0), (0, 0, 1), 90 + 120 * i))
    return cut(s, cyl(48, 60), *(cyl(12, 60, (x, y, 0)) for x, y in ring(3, 90, 90)))


def bearing_block():
    """Base 150 x 60 x 15 with two holes, an upright with a round top around a Ø32 bore, and two ribs."""
    rib = lambda pts: moved(tilted(prism(pts, 12), (0, 0, 0), (1, 0, 0), 90), (0, 36, 0))
    s = fuse(box(150, 60, 15), box(60, 60, 45, (45, 0, 15)), cyl(60, 60, (75, 0, 60), "y"), rib([(24, 15), (46, 15), (46, 55)]), rib([(126, 15), (104, 15), (104, 55)]))
    return cut(s, cyl(32, 60, (75, 0, 60), "y"), cyl(12, 15, (12, 30, 0)), cyl(12, 15, (138, 30, 0)))


def inclined_bracket():
    """A plate with a second one, 70 x 50 x 12, that rises from its end at 35 degrees and carries a Ø20 bore and two holes."""
    arm = cut(box(70, 50, 12), cyl(20, 12, (45, 25, 0)), cyl(6.6, 12, (62, 10, 0)), cyl(6.6, 12, (62, 40, 0)))
    s = fuse(box(90, 50, 12), tilted(moved(arm, (84, 0, 0)), (90, 0, 6), (0, 1, 0), -35))
    return cut(s, cyl(11, 12, (18, 12, 0)), cyl(11, 12, (18, 38, 0)))


def keyed_shaft():
    """The shaft with a keyway 8 x 30 x 4 in its shoulder."""
    return cut(shaft(), slot(30, 8, 4, (45, 0, 15)))


def wedge_between():
    """Two plates 90 x 50 x 6, 18 apart, with a wedge between them. The plates hide its shape from the front and from behind."""
    s = fuse(box(90, 50, 6), box(90, 50, 6, (0, 0, 24)), prism([(30, 0), (75, 0), (60, 38), (40, 38)], 24, 3))
    return cut(s, cyl(10, 60, (15, 35, -10)))


def tab_behind():
    """A plate with a small one behind it, held by a wedge. A Ø8 hole goes through both."""
    s = fuse(box(120, 60, 8, (0, 0, 24)), box(34, 40, 6, (8, 10, 0)), prism([(14, 14), (38, 14), (30, 28), (18, 28)], 22, 3))
    return cut(s, cyl(8, 60, (25, 42, -10)), cyl(20, 60, (90, 30, -10)))


def side_notch():
    """The plate with a notch 5 x 16 x 5 at the back of one end."""
    return cut(plate(), box(6, 16, 6, (-1, 34, -1)))


def side_pocket():
    """A block with a rounded edge and a pocket 8 deep in its left end."""
    return cut(rounded(box(80, 50, 40), 8, lambda p: p[1] > 49 and p[2] > 39), box(9, 14, 10, (-1, 15, 12)))


def two_windows():
    """A plate with two windows, 24 and 26 wide. Behind it a lug that is 24 wide as well, at the same height as the first window."""
    s = fuse(box(160, 60, 10), box(12, 24, 30, (138, 18, -30)))
    return cut(s, box(34, 24, 10, (20, 18, 0)), box(40, 26, 10, (74, 17, 0)))


def many_radii():
    """Steps with a different radius at every edge: outside R2, R3, R4, R6 and R8, inside R5, R7 and R10."""
    s = prism([(0, 0), (150, 0), (150, 20), (115, 20), (115, 45), (75, 45), (75, 70), (35, 70), (35, 90), (0, 90)], 40)
    for r, at in ((2, (150, 20)), (3, (115, 45)), (4, (75, 70)), (6, (35, 90)), (8, (0, 90)), (5, (115, 20)), (7, (75, 45)), (10, (35, 70))):
        s = rounded(s, r, lambda p: math.dist(p[:2], at) < 1e-6)
    return s


def inclined_eye():
    """A plate with a thick eye that leans back 30 degrees: a quarter of its surface is round about an axis that no main view looks along."""
    eye = cut(fuse(box(50, 40, 45, (5, 0, 0)), cyl(50, 40, (30, 0, 45), "y")), cyl(26, 40, (30, 0, 45), "y"))
    return cut(fuse(box(60, 90, 12), tilted(eye, (0, 0, 12), (1, 0, 0), -30)), box(200, 200, 50, (-50, -50, -50)))
