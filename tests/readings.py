"""What a person read from the sheets of the two examples, with nothing but the pictures at hand. The numbers are those that are printed.

They prove two things: the rebuild check works, and the sheets say enough. When a change of the generator drops a dimension, its number is
no longer printed and `test_rebuild.py` fails. If the new sheet gives the same size in another way, read it again and change the sum here."""


def poly(*points):
    return [dict(kind="polygon", points=[dict(a=a, b=b, r=(r[0] if r else "")) for a, b, *r in points])]


def at(*points):
    return [dict(a=a, b=b) for a, b in points]


def step(what, op, shape, axis, lo="", hi="", **more):
    return {"what": what, "op": op, "shape": shape, "axis": axis, "from": lo, "to": hi} | more


def slot(a, b, r):
    return [dict(kind="hull", points=[dict(a=a, b=c, r=r) for c in b] if isinstance(b, tuple) else [dict(a=c, b=b, r=r) for c in a])]


RING = [dict(kind="circle", axis="z", a="0", b="62", count="6", step="360")]
READINGS = {
    "HOUSING": [
        step("Foot", "add", "extrude", "y", "0", "14", profile=poly(("-76/2", "-124/2"), ("76/2", "-124/2"), ("76/2", "124/2"), ("-76/2", "124/2"))),
        step("Upright", "add", "extrude", "z", "-76/2", "76/2", profile=poly(("-76/2", "0"), ("76/2", "0"), ("76/2", "62"), ("-76/2", "62"))),
        step("Round body", "add", "extrude", "z", "-76/2", "76/2", profile=[dict(kind="circle", points=at(("0", "62")), d="96")]),
        step("Bore from the front", "cut", "hole", "z", "76/2", "0", at=at(("0", "62")), d="50", cbore_d="62", cbore_depth="18"),
        step("Bore from the back", "cut", "hole", "z", "-76/2", "0", at=at(("0", "62")), d="50", cbore_d="62", cbore_depth="18"),
        step("6 x M6 at the front", "cut", "hole", "z", "76/2", "76/2-14", at=at(("0", "62+79/2")), d="6", pitch="1", copies=RING),
        step("6 x M6 at the back", "cut", "hole", "z", "-76/2", "14-76/2", at=at(("0", "62+79/2")), d="6", pitch="1", copies=RING),
        step("4 x 9 in the foot", "cut", "hole", "y", "14", "0", at=at(("52/2", "100/2"), ("-52/2", "100/2"), ("52/2", "-100/2"), ("-52/2", "-100/2")), d="9")],
    "BASE PLATE": [
        step("Plate", "add", "extrude", "z", "0", "16", profile=poly(("0", "0", "10"), ("180", "0", "10"), ("180", "120", "10"), ("0", "120", "10"))),
        dict(what="Chamfer all around, back", op="bevel", size="1", angle="45", edges=[dict(z="0")]),
        step("4 x 9 with counterbore", "cut", "hole", "z", "16", "0", at=at(("12", "12"), ("12+156", "12"), ("12", "12+96"), ("12+156", "12+96")), d="9", cbore_d="15", cbore_depth="9"),
        step("4 x M8 from the back", "cut", "hole", "z", "0", "16", at=at(("40", "34"), ("40+100", "34"), ("40", "34+52"), ("40+100", "34+52")), d="8", pitch="1.25", csk_d="8.8", csk_angle="90"),
        dict(what="Chamfer on the 9 holes, back", op="bevel", size="1", angle="45", edges=[dict(z="0", d="9")])],
    "SHAFT": [
        step("Turned body", "add", "revolve", "x", at=at(("0", "0")), profile=poly(
            ("0", "0"), ("0", "25/2-1.5"), ("-1.5", "25/2"), ("-37", "25/2"), ("-37", "30/2"), ("-55", "30/2"), ("-55", "38/2"), ("-55-40", "38/2"), ("-55-40", "30/2"),
            ("-37-76", "30/2"), ("-37-76", "25/2"), ("1.5-135", "25/2"), ("-135", "25/2-1.5"), ("-135", "0"))),
        step("Keyway", "cut", "extrude", "z", "21-25/2", "25/2", profile=slot(("-3-8/2", "-3-28+8/2"), "0", "8/2"))],
    "END COVER": [
        step("Cover", "add", "revolve", "x", at=at(("0", "0")), profile=poly(
            ("0", "44/2"), ("0", "96/2"), ("8", "96/2"), ("8", "61.8/2"), ("12", "61.8/2"), ("12", "28/2"), ("3", "28/2"), ("3", "44/2"))),
        step("6 x 6.6", "cut", "hole", "x", "0", "8", at=at(("79/2", "0")), d="6.6", copies=[dict(kind="circle", axis="x", count="6", step="360")])],
    # these two are drawn in inches and in third angle projection
    "ANGLE BRACKET": [
        step("Foot", "add", "extrude", "y", "0", ".472", profile=poly(("0", "0"), ("3.543", "0"), ("3.543", "2.362"), ("0", "2.362"))),
        step("Upright", "add", "extrude", "x", "0", ".472", profile=poly(("0", "0"), ("2.756", "0", ".315"), ("2.756", "2.362", ".315"), ("0", "2.362"))),
        step("Rib", "add", "extrude", "z", ".984", ".984+.394", profile=poly((".472", ".472"), ("2.165", ".472"), (".472", "1.969"))),
        step("2 x .335", "cut", "hole", "x", ".472", "0", at=at(("2.205", ".472"), ("2.205", ".472+1.417")), d=".335"),
        step("2 slots", "cut", "extrude", "y", "0", ".472", profile=slot(("2.756-.866/2+.354/2", "2.756+.866/2-.354/2"), ".551", ".354/2"),
             copies=[dict(kind="line", axis="z", count="2", step="1.260")])],
    "CLAMP JAW": [
        step("Jaw", "add", "extrude", "x", "0", "2.362", profile=poly(("0", "0"), ("0", ".551"), (".787", ".551"), ("1.024", ".315"), ("1.024", "0"))),
        step("2 x M8", "cut", "hole", "z", ".551", "0", at=at((".472", ".512"), (".472+1.417", ".512")), d="8", pitch="1.25")]}

# the same two drawn in mm, as the web page does without other options
MM = {
    "ANGLE BRACKET": [
        step("Foot", "add", "extrude", "y", "0", "12", profile=poly(("0", "0"), ("90", "0"), ("90", "60"), ("0", "60"))),
        step("Upright", "add", "extrude", "x", "0", "12", profile=poly(("0", "0"), ("70", "0", "8"), ("70", "60", "8"), ("0", "60"))),
        step("Rib", "add", "extrude", "z", "25", "25+10", profile=poly(("12", "12"), ("55", "12"), ("12", "50"))),
        step("2 x 8.5", "cut", "hole", "x", "0", "12", at=at(("56", "12"), ("56", "12+36")), d="8.5"),
        step("2 slots", "cut", "extrude", "y", "0", "12", profile=slot(("70-22/2+9/2", "70+22/2-9/2"), "14", "9/2"), copies=[dict(kind="line", axis="z", count="2", step="32")])],
    "CLAMP JAW": [
        step("Jaw", "add", "extrude", "x", "0", "60", profile=poly(("0", "0"), ("0", "14"), ("20", "14"), ("26", "8"), ("26", "0"))),
        step("2 x M8", "cut", "hole", "z", "0", "14", at=at(("12", "13"), ("12+36", "13")), d="8", pitch="1.25")]}
