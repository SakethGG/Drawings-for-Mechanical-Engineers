"""Reading an assembly, and taking it apart for the exploded view."""
import numpy as np
import pytest
from OCP.TopLoc import TopLoc_Location

from conftest import ROOT
from solids import box, cut, cyl, fuse, mirrored, moved, prism, save_step, tilted, words

from mechdraw import explode, raster
from mechdraw.assembly_sheet import AsmSheets, survey_all
from mechdraw.loader import LoadError, _motion, bbox, load_step
from mechdraw.mates import find_seats
from mechdraw.pipeline import inspect
from mechdraw.qa import check_set
from mechdraw.standards import Options


@pytest.fixture(scope="module")
def unit():
    return load_step(ROOT / "examples" / "bearing_unit.step")


def test_same_solids_become_one_item(unit):
    _, info = inspect(ROOT / "examples" / "bearing_unit.step")
    assert info["unique"] == len({p["name"] for p in info["parts"]}) == 8 and info["instances"] == 24
    assert [p["item"] for p in info["parts"]] == list(range(1, 9))


def test_files_that_are_not_step_are_refused(tmp_path):
    for text in ("", "solid cube", "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"):
        f = tmp_path / "x.step"
        f.write_text(text)
        with pytest.raises(LoadError):
            load_step(f)


def test_copies_in_a_flat_file_keep_their_places(tmp_path):
    """Many systems save every copy as a solid of its own, already at its final place."""
    bracket, twin = (cut(fuse(box(30, 20, 5), box(5, 20, 25)), cyl(6, 5, (20, 6, 0))) for _ in range(2))
    shapes = [bracket, moved(bracket, (60, 0, 0)), tilted(moved(bracket, (0, 70, 0)), (0, 70, 0), (1, 2, 3), 40), mirrored(bracket)]
    save_step(tmp_path / "flat.step", *shapes)
    a = load_step(tmp_path / "flat.step")
    assert sorted(p.qty for p in a.parts) == [1, 3]                                 # the left-hand bracket is another part
    for i, s in zip(a.instances, shapes):
        assert np.allclose(bbox(i.shape, True), bbox(s, True), atol=1e-4)
    save_step(tmp_path / "double.step", bracket, twin, moved(bracket, (60, 0, 0)))
    found = check_set([], load_step(tmp_path / "double.step"), Options(part_sheets=False))
    assert [f["rule"] for f in found] == ["same-place"]


def test_a_copy_is_found_when_its_faces_come_in_another_order():
    corners = [(0, 0), (50, 0), (50, 20), (30, 35), (0, 30)]
    a, b = prism(corners, 8), tilted(prism(corners[2:] + corners[:2], 8), (10, 0, 0), (3, 1, 2), 75)
    m = _motion(a, b, 0.01)
    assert np.allclose(bbox(tilted(a, (10, 0, 0), (3, 1, 2), 75), True), bbox(b, True), atol=1e-4)
    assert m is not None and np.allclose(bbox(a.Moved(TopLoc_Location(m)), True), bbox(b, True), atol=1e-4)
    assert _motion(a, mirrored(b), 0.01) is not None                                # a flat plate is its own mirror image
    assert _motion(a, prism(corners[:4] + [(0, 28)], 8), 0.01) is None


def test_exploded_parts_leave_along_their_axes_and_stay_clear(unit):
    A = AsmSheets(unit, Options())
    screw = [i.part.category == "screw" for i in unit.instances]
    axis = [int(np.argmax(np.ptp(v, axis=0))) if s else None for (v, _), s in zip(A.mesh, screw)]
    bodies = [(v, t, i.part.id, a) for (v, t), i, a in zip(A.mesh, unit.instances, axis)]
    off, legs = explode.plan(bodies)
    assert (np.count_nonzero(np.abs(off) > 1e-6, axis=1) <= 2).all() and len(legs) == len(bodies) - 1
    box = [(v.min(0) + o, v.max(0) + o) for (v, *_), o in zip(bodies, off)]
    moved = {i for i, *_ in legs}
    big = int(np.argmax([np.prod(h - l) for l, h in box]))
    assert big not in moved                                                       # the heaviest part stays where it is
    for i, s in enumerate(screw):
        if s:
            leg = next(b - a for k, a, b in legs if k == i)
            assert np.argmax(np.abs(leg)) == axis[i]                               # a screw comes out along its thread


def test_a_washer_moves_by_about_its_own_width():
    """One share of the assembly size for all parts left washers and bearings behind the plate they sit on."""
    plate, washer = cut(box(200, 100, 20), cyl(9, 20, (100, 50, 0))), cut(cyl(30, 3, (100, 50, 20)), cyl(9, 3, (100, 50, 20)))
    off, _ = explode.plan([(*raster.mesh(s)[:2], k, None) for k, s in (("P", plate), ("W", washer))])
    assert not off[0].any() and off[1][2] >= 0.8 * 30


def test_a_mesh_keeps_the_size_of_its_part(unit):
    p = next(p for p in unit.parts if p.name == "SHAFT")
    v, t = raster.mesh(p.shape)
    assert np.allclose(sorted(np.ptp(v, axis=0)), sorted(p.size), atol=0.05) and t.max() < len(v)


def test_item_hidden_behind_a_plate_gets_a_view_from_the_other_side(tmp_path):
    save_step(tmp_path / "plate_with_pad.step", box(120, 80, 6), cyl(6, 2, at=(60, 40, -2)))
    a = load_step(tmp_path / "plate_with_pad.step")
    assert a.name == "PLATE WITH PAD" and [p.name for p in a.parts] == ["PART (1)", "PART (2)"]       # unnamed in the file
    sheets = AsmSheets(a, Options()).exploded_sheets("A3", 1, 2)
    assert [s.balloons for s in sheets] == [[1], [2]] and sheets[1].title == "PLATE WITH PAD, SEEN FROM BELOW"
    assert not any(s.issues for s in sheets)


def test_the_assembly_drawing_gives_what_an_installer_needs(unit):
    """Overall sizes, the free holes of the base, shaft diameter and height. All in parentheses: the detail sheets control the sizes."""
    s = AsmSheets(unit, Options()).ga_sheet("A3", 1, 2)
    text = words(s, "dim")
    assert {"(180)", "(120)", "(126)"} <= set(text)
    assert {"(4X Ø9 THRU", "⌴ Ø15 ↧9)", "(156)", "(96)"} <= set(text)
    assert {"(Ø25)", "(78)"} <= set(text)
    assert not any("6.8" in t for t in text)                                       # these four hold the screws of the housing
    assert not s.issues and all(t[0] == "(" or t[-1] == ")" for t in text)


def test_free_slots_are_mounting_holes_too():
    text = words(AsmSheets(load_step(ROOT / "examples" / "bracket_vise.step"), Options()).ga_sheet("A3", 1, 2), "dim")
    assert "(2X SLOT 9 X 22 THRU)" in text and "(32)" in text


def test_a_round_flange_gives_its_bolt_circle(tmp_path):
    at = [(40 * np.cos(a), 40 * np.sin(a)) for a in np.radians(range(0, 360, 60))]
    flange = cut(cyl(100, 10), *[cyl(8, 10, (x, y, 0)) for x, y in at])
    save_step(tmp_path / "hub.step", flange, cyl(40, 30, (0, 0, 10)))
    text = words(AsmSheets(load_step(tmp_path / "hub.step"), Options(up_axis="z")).ga_sheet("A3", 1, 2), "dim")
    assert {"(6X Ø8 THRU", "EQ SP ON Ø80)"} <= set(text)
    save_step(tmp_path / "bolted.step", flange, cyl(40, 30, (0, 0, 10)), *[cyl(8, 14, (x, y, 0)) for x, y in at])
    text = words(AsmSheets(load_step(tmp_path / "bolted.step"), Options(up_axis="z")).ga_sheet("A3", 1, 2), "dim")
    assert not any("Ø8" in t for t in text)                                        # every hole is taken


def test_contacts_are_faces_that_really_touch(tmp_path):
    """On a plate: a block, a second one just above it, a ring, and a disc level with the ring that passes through its hole."""
    save_step(tmp_path / "touch.step", box(100, 60, 10), box(20, 20, 15, (5, 5, 10)), box(20, 20, 16, (5, 35, 10.1)),
              cut(cyl(40, 8, (70, 30, 10)), cyl(30, 8, (70, 30, 10))), cyl(29, 12, (70, 30, 18)))
    a = load_step(tmp_path / "touch.step")
    heights = {10: "plate", 15: "block", 16: "above", 8: "ring", 12: "disc"}
    for p in a.parts:
        p.name, p.kind, p.category = heights[round(bbox(p.shape)[5] - bbox(p.shape)[2])], "make", "part"
    name = {p.id: p.name for p in a.parts}
    seats = find_seats(a, survey_all(a))
    assert {name[k]: sorted({partner for *_, partner in v}) for k, v in seats.items()} == {"plate": ["block", "ring"], "block": ["plate"], "ring": ["plate"]}
