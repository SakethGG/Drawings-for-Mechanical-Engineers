"""Build the sample STEP assemblies used by the tests and the docs.

    python examples/make_examples.py            # writes examples/*.step
"""
from pathlib import Path

import cadquery as cq

OUT = Path(__file__).parent


def cap_screw(d, length, head_d, head_h, hex_af):
    s = cq.Workplane("XY").circle(head_d / 2).extrude(head_h)
    s = s.faces(">Z").workplane().polygon(6, hex_af / 0.866).cutBlind(-head_h * 0.55)
    return s.faces("<Z").workplane().circle(d / 2).extrude(length)


def ball_bearing(d, D, B):
    t = (D - d) / 2
    outer = cq.Workplane("XY").circle(D / 2).circle(D / 2 - t * 0.3).extrude(B)
    inner = cq.Workplane("XY").circle(d / 2 + t * 0.3).circle(d / 2).extrude(B)
    n, rm = 9, (D + d) / 4
    balls = cq.Workplane("XY", origin=(0, 0, B / 2)).polarArray(rm, 0, 360, n).sphere(t * 0.195)
    return cq.Workplane(obj=cq.Compound.makeCompound(
        [outer.val(), inner.val()] + balls.vals()))


def bearing_unit():
    """Shaft in a flanged housing on a base plate: 8 different parts, 24 in total."""
    # ---- base plate, z up, top face at z=0
    base = cq.Workplane("XY").box(180, 120, 16, centered=(True, True, False)).translate((0, 0, -16))
    base = base.edges("|Z").fillet(10)
    base = base.faces(">Z").workplane(origin=(0, 0, 0)).rect(156, 96, forConstruction=True).vertices().cboreHole(9, 15, 9)
    base = base.faces(">Z").workplane(origin=(0, 0, 0)).rect(100, 52, forConstruction=True).vertices().hole(6.8)
    base = base.faces("<Z").chamfer(1)

    # ---- housing, bore along X at z=62
    foot = cq.Workplane("XY").box(124, 76, 14, centered=(True, True, False))
    body = cq.Workplane("YZ", origin=(-38, 0, 62)).circle(48).extrude(76)
    web = cq.Workplane("XY").box(76, 76, 62, centered=(True, True, False))
    housing = foot.union(web).union(body)
    housing = housing.cut(cq.Workplane("YZ", origin=(-38, 0, 62)).circle(25).extrude(76))
    housing = housing.cut(cq.Workplane("YZ", origin=(-38, 0, 62)).circle(31).extrude(18))
    housing = housing.cut(cq.Workplane("YZ", origin=(38, 0, 62)).circle(31).extrude(-18))
    for x, sgn in ((-38, 1), (38, -1)):
        pts = cq.Workplane("YZ", origin=(x, 0, 62)).polarArray(39.5, 30, 360, 6).circle(2.5).extrude(14 * sgn)
        housing = housing.cut(pts)
    housing = housing.cut(cq.Workplane("XY").rect(100, 52, forConstruction=True).vertices().circle(4.5).extrude(14))

    # ---- shaft along X
    shaft = (cq.Workplane("XY").moveTo(-75, 0)
             .lineTo(-75, 12.5).lineTo(-38, 12.5).lineTo(-38, 15).lineTo(-20, 15).lineTo(-20, 19)
             .lineTo(20, 19).lineTo(20, 15).lineTo(38, 15).lineTo(38, 12.5).lineTo(60, 12.5)
             .lineTo(60, 0).close().revolve(360, (0, 0, 0), (1, 0, 0)))
    shaft = shaft.faces("<X or >X").chamfer(1.5)
    shaft = shaft.cut(cq.Workplane("XY", origin=(-58, 0, 8.5)).slot2D(28, 8).extrude(10))

    key = cq.Workplane("XY").slot2D(28, 8).extrude(7)

    # ---- cover
    cover = cq.Workplane("XY").circle(48).extrude(8).faces(">Z").workplane().circle(30.9).extrude(4)
    cover = cover.cut(cq.Workplane("XY").circle(14).extrude(12))
    cover = cover.cut(cq.Workplane("XY").polarArray(39.5, 0, 360, 6).circle(3.3).extrude(12))
    cover = cover.cut(cq.Workplane("XY").circle(22).extrude(3))

    m6 = cap_screw(6, 16, 10, 6, 5)
    m8 = cap_screw(8, 25, 13, 8, 6)
    brg = ball_bearing(30, 62, 14)

    steel, alu, dark, brass = (cq.Color(*c) for c in (
        (.62, .65, .70), (.55, .68, .82), (.25, .27, .30), (.80, .68, .38)))
    L = cq.Location
    V = cq.Vector
    a = cq.Assembly(name="BEARING UNIT")
    a.add(base, name="BASE PLATE", color=alu)
    a.add(housing, name="HOUSING", color=steel)
    a.add(shaft, name="SHAFT", color=brass, loc=L(V(0, 0, 62)))
    a.add(key, name="PARALLEL KEY 8X7X28 DIN 6885", color=dark, loc=L(V(-58, 0, 62 + 8.5)))
    a.add(cover, name="END COVER", color=alu, loc=L(V(-46, 0, 62), V(0, 1, 0), 90))
    a.add(cover, name="END COVER_2", color=alu, loc=L(V(46, 0, 62), V(0, 1, 0), -90))
    a.add(brg, name="BALL BEARING 6206", color=dark, loc=L(V(-34, 0, 62), V(0, 1, 0), 90))
    a.add(brg, name="BALL BEARING 6206_2", color=dark, loc=L(V(20, 0, 62), V(0, 1, 0), 90))
    import math
    n = 0
    for x, ang, s in ((-46, -90, -1), (46, 90, 1)):
        for i in range(6):
            t = math.radians(30 + 60 * i)
            n += 1
            a.add(m6, name=f"SOCKET HEAD CAP SCREW ISO 4762 M6X16_{n}", color=dark,
                  loc=L(V(x, 39.5 * math.cos(t), 62 + 39.5 * math.sin(t)), V(0, 1, 0), ang))
    n = 0
    for x in (-50, 50):
        for y in (-26, 26):
            n += 1
            a.add(m8, name=f"SOCKET HEAD CAP SCREW ISO 4762 M8X25_{n}", color=dark, loc=L(V(x, y, 14)))
    return a


def bracket_vise():
    """Angle bracket, clamp jaw and hardware: prismatic parts with slots and an angled face."""
    br = (cq.Workplane("XZ").polyline([(0, 0), (90, 0), (90, 12), (12, 12), (12, 70), (0, 70)]).close()
          .extrude(-60))
    rib = cq.Workplane("XZ", origin=(0, 25, 0)).polyline([(12, 12), (55, 12), (12, 50)]).close().extrude(-10)
    br = br.union(rib)
    br = br.cut(cq.Workplane("XY").pushPoints([(70, 14), (70, 46)]).slot2D(22, 9).extrude(12))
    br = br.cut(cq.Workplane("YZ").pushPoints([(12, 56), (48, 56)]).circle(4.25).extrude(12))
    br = br.edges("|X and >Z").fillet(8)
    jaw = cq.Workplane("XY").box(14, 60, 26, centered=(False, False, False))
    jaw = jaw.cut(cq.Workplane("YZ").pushPoints([(12, 13), (48, 13)]).circle(3.4).extrude(14))
    jaw = jaw.edges("|Y and >Z and >X").chamfer(6)
    bolt = cq.Workplane("XY").polygon(6, 13 / 0.866).extrude(5.3).faces("<Z").workplane().circle(4).extrude(28)
    wash = cq.Workplane("XY").circle(8).circle(4.2).extrude(1.6)
    L, V = cq.Location, cq.Vector
    a = cq.Assembly(name="CLAMP BRACKET")
    a.add(br, name="ANGLE BRACKET", color=cq.Color(.55, .68, .82))
    a.add(jaw, name="CLAMP JAW", color=cq.Color(.8, .68, .38), loc=L(V(12, 0, 43)))
    for i, y in enumerate((12, 48), 1):
        a.add(wash, name=f"PLAIN WASHER ISO 7089 M8_{i}", color=cq.Color(.4, .4, .42), loc=L(V(-1.6, y, 56), V(0, 1, 0), 90))
        a.add(bolt, name=f"HEX BOLT ISO 4017 M8X28_{i}", color=cq.Color(.25, .27, .3), loc=L(V(-1.6, y, 56), V(0, 1, 0), -90))
    return a


if __name__ == "__main__":
    for fn in (bearing_unit, bracket_vise):
        p = OUT / f"{fn.__name__}.step"
        fn().export(str(p))
        print(p, p.stat().st_size // 1024, "KB")
