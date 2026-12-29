"""What a machinist must find on a detail sheet, checked on small solids with known sizes."""
import math
import re

import pytest
import solids as S

from mechdraw.canvas import Arc, Line, within
from mechdraw.features import analyse
from mechdraw.part_sheet import Dims, PartSheet
from mechdraw.qa import check_sheet
from mechdraw.standards import Options
from mechdraw.view import View


@pytest.fixture(scope="module")
def plate():
    return S.draw(S.plate())


@pytest.fixture(scope="module")
def shaft():
    return S.draw(S.shaft())


def errors(sheet, opts):
    return [f for f in check_sheet(sheet, opts) if f["level"] == "error"]


def places(sheet, view):
    return {(d["axis"], round(d["value"], 2)) for d in sheet.dims if d["view"] == view}


def test_features_are_read_from_the_solid():
    f = analyse(S.plate())
    thru = [h for h in f.holes if h.thru]
    assert len(f.holes) == 5 and len(thru) == 4
    assert all(abs(h.d - 6.6) < 1e-6 and [tuple(round(v, 3) for v in q) for q in h.steps] == [(6.6, 0, 14), (11, 14, 20)] for h in thru)
    blind = next(h for h in f.holes if not h.thru)
    assert (round(blind.d, 3), round(blind.hi - blind.lo, 3)) == (10, 7)
    assert [(round(s.w, 3), round(s.w + s.cc, 3), s.thru) for s in f.slots] == [(8, 30, True)]


def test_every_hole_has_size_count_and_place(plate):
    sheet, plan, opts = plate
    text = S.words(sheet, "dim")
    assert "4X Ø6.6 THRU" in text and "⌴ Ø11 ↧6" in text and "SLOT 8 X 30 THRU" in text and "Ø10 ↧7" in text
    # The first hole is located from the datum, the second one from the first: the distance between them is what has to fit.
    assert {("x", 12), ("x", 76), ("x", 50), ("y", 12), ("y", 36), ("y", 30)} <= places(sheet, "front")
    assert not sheet.meta["unplaced"] and not sheet.meta["buried"] and not errors(sheet, opts)


def test_overall_size_is_given_once(plate):
    dims = [(d["axis"], d["value"]) for d in plate[0].dims if d["kind"] == "linear"]
    for size in (("x", 100), ("y", 60), ("z", 20)):
        assert dims.count(size) == 1


def test_a_hole_in_the_far_face_gets_a_view_that_shows_it(plate):
    sheet, plan, _ = plate
    assert "back" in plan.views and "REAR VIEW" in S.words(sheet, "label")
    assert {("x", 30), ("y", 30), ("Ø", 10)} <= places(sheet, "back")            # located in full where it is seen
    assert ("Ø", 10) not in places(sheet, "front")


def test_datums_are_three_faces_in_order_of_size(plate):
    sheet, plan, _ = plate
    assert sorted(sheet.datums) == ["A", "B", "C"]
    assert [d["axis"] for d in plan.describe()["datums"].values()] == ["z", "y", "x"]


def test_shaft_is_one_view_with_diameters_and_a_bearing_seat_datum(shaft):
    sheet, plan, opts = shaft
    assert plan.turned and [v["name"] for v in sheet.views] == ["front", "iso"]
    assert {"2X Ø20", "Ø30", "Ø12"} <= set(S.words(sheet, "dim"))
    assert plan.describe()["axis_datum"] == 20                                     # the seats, not the larger shoulder
    assert {("x", 25), ("x", 40), ("x", 83), ("x", 113)} <= places(sheet, "front")          # the collar is 40 long, 25 from the end
    assert not errors(sheet, opts)


def test_no_tolerances_yet(plate, shaft):
    for sheet, *_ in (plate, shaft):
        text = " ".join(S.words(sheet))
        assert "TOLERANCES: NOT YET ASSIGNED" in text and "±" not in text


def test_inch_drawings_follow_asme_number_style():
    sheet, _, opts = S.draw(S.plate(), standard="ASME", projection="third", units="in", decimals=3, sheet="ANSI B")
    text = S.words(sheet, "dim")
    assert "3.937" in text and ".472" in text and "4X Ø.260 THRU" in text          # no leading zero, equal decimals
    assert not errors(sheet, opts)


@pytest.fixture(scope="module")
def angle():
    """An angle with a hole along each axis. Two of them line up, 25 from the same edge. On the sheet y is up and z is depth."""
    s = S.fuse(S.box(80, 50, 10), S.box(10, 50, 60))
    return S.cut(s, S.cyl(8, 10, (50, 25, 0)), S.cyl(12, 10, (0, 25, 40), "x"), S.cyl(6, 50, (5, 0, 52), "y"))


def test_each_hole_is_located_where_it_looks_round(angle):
    sheet, _, opts = S.draw(angle)
    assert {("Ø", 8), ("x", 50), ("z", 25)} <= places(sheet, "top")
    assert {("Ø", 12), ("y", 40), ("z", 25)} <= places(sheet, "right")
    assert {("Ø", 6), ("x", 5), ("y", 52)} <= places(sheet, "front")
    assert not errors(sheet, opts)


@pytest.mark.parametrize("projection,side", [("first", 1), ("third", -1)])
def test_projection_puts_the_views_on_the_right_side(angle, projection, side):
    sheet, _, opts = S.draw(angle, projection=projection)
    v = {q["name"]: q["body"] for q in sheet.views}
    assert (v["front"][1] - v["top"][1]) * side > 0                                # first angle: top view below the front
    end = next(n for n in ("right", "left") if n in v)
    assert (v["front"][0] - v[end][0]) * side * (1 if end == "right" else -1) > 0
    assert not errors(sheet, opts)


def unmarked(sheet, opts):
    return [f["message"] for f in check_sheet(sheet, opts) if f["rule"] == "centre-marks"]


def chains(sheet, view):
    """Chain lines and circles inside one view: (horizontal lines, upright lines, radii of circles in model units)."""
    v = next(v for v in sheet.views if v["name"] == view)
    x0, y0, x1, y1 = v["body"]
    inside = lambda x, y: x0 <= x <= x1 and y0 <= y <= y1
    lines = [p for p in sheet.prims if isinstance(p, Line) and p.layer in ("CENTER", "DIM", "CUTTING") and inside((p.x1 + p.x2) / 2, (p.y1 + p.y2) / 2)]
    return sum(abs(p.y1 - p.y2) < 1e-6 for p in lines), sum(abs(p.x1 - p.x2) < 1e-6 for p in lines), \
        sorted(round(p.r / v["scale"], 2) for p in sheet.prims if isinstance(p, Arc) and p.layer == "CENTER" and inside(p.cx, p.cy))


ALL_VIEWS = {"P001": {"plan": {"views": ["top", "bottom", "left", "right", "back"]}}}


def test_every_view_that_shows_a_hole_round_has_its_centre_marks(monkeypatch):
    """The note on a hole stands in one view only. The marks belong to all of them."""
    sheet, _, opts = S.draw(S.hub(), sheet="A2", parts=ALL_VIEWS)
    assert not unmarked(sheet, opts)
    assert chains(sheet, "left")[2] == chains(sheet, "right")[2] != []           # the pitch circle too, once in each
    plate, _, usual = S.draw(S.plate())
    assert "REAR VIEW" in S.words(plate, "label") and not unmarked(plate, usual)           # with the views that the program chooses
    monkeypatch.setattr(Dims, "_centres", lambda self: None)                     # the checker sees it when they are missing
    sheet, _, opts = S.draw(S.hub(), sheet="A2", parts=ALL_VIEWS)
    assert any("right view" in m for m in unmarked(sheet, opts)) and not chains(sheet, "left")[2] == chains(sheet, "right")[2]


def test_no_centre_mark_is_drawn_twice():
    """Beside a hole table the crosses are shorter, to leave room for the tags."""
    holes = [S.cyl(2, 8, (10 + 13 * i + 3 * j, 10 + 11 * j, 0)) for i in range(4) for j in range(3)]
    sheet, _, opts = S.draw(S.cut(S.box(80, 50, 8), *holes), parts={"P001": {"plan": {"views": ["back"]}}})
    assert any("HOLE TABLE" in w for w in S.words(sheet)) and not unmarked(sheet, opts)
    cross = [(round((p.x1 + p.x2) / 2, 1), round((p.y1 + p.y2) / 2, 1), p.x1 == p.x2) for p in sheet.prims if isinstance(p, Line) and p.layer in ("DIM", "CENTER")]
    v = next(v for v in sheet.views if v["name"] == "front")
    at = [(round(v["origin"][0] + x * v["scale"], 1), round(v["origin"][1] + y * v["scale"], 1)) for x, y in ((10 + 13 * i + 3 * j, 10 + 11 * j) for i in range(4) for j in range(3))]
    assert [cross.count((*q, up)) for q in at for up in (True, False)] == [1] * 24


def test_a_shaft_shows_its_axis_in_every_view():
    sheet, _, opts = S.draw(S.shaft(), sheet="A2", parts=ALL_VIEWS)
    assert not unmarked(sheet, opts)
    assert all(chains(sheet, v)[0] >= 1 for v in ("front", "top", "bottom", "back"))
    assert all(min(chains(sheet, v)[:2]) >= 1 for v in ("left", "right"))


def test_a_detail_shows_the_axes_and_threads_of_its_view(monkeypatch):
    """Drawn for its own scale: a cross runs 2 mm past the hole on any scale, and a thread has its true major diameter."""
    block = S.cut(S.box(80, 40, 30), S.cyl(20, 30, (25, 20, 0)), S.cyl(5, 14, (60, 20, 16)))
    plan = dict(front="+z", up="+y", section=dict(axis="y", at=20), details=[dict(view="front", at=[60, 20], radius=6), dict(view="top", at=[60, -24], radius=6.5)])
    opts = Options.from_dict({"sheet": "A3", "parts": {"P001": {"plan": plan}}})
    draw = lambda: PartSheet(S.part(block), opts, {5.0: "M6 X 1"}).build()
    sheet = draw()
    face, cut = (next(v for v in sheet.views if v["label"].startswith(f"DETAIL {q}")) for q in "EF")
    of = lambda v, layer: [p for p in sheet.prims if p.of.split("/")[0] == v["name"] and getattr(p, "layer", "") == layer]
    assert [p.r for p in of(face, "THREAD")] == pytest.approx([3 * face["scale"]])
    assert [math.hypot(p.x2 - p.x1, p.y2 - p.y1) for p in of(face, "CENTER")] == pytest.approx([5 * face["scale"] + 4] * 2)
    assert [isinstance(p, Arc) and p.a1 - p.a0 for p in of(face, "VISIBLE")] == [360]             # a whole circle stays one
    walls = of(cut, "THREAD")
    assert len(of(cut, "CENTER")) == 1 and len(walls) == 2 and abs(walls[0].x1 - walls[1].x1) == pytest.approx(6 * cut["scale"])
    assert not unmarked(sheet, opts)
    monkeypatch.setattr(View, "enlarge", lambda *a: None)                        # the checker sees it when they are missing
    said = " ".join(unmarked(draw(), opts))
    assert "without a centre mark in DETAIL E" in said and "DETAIL E leaves out 2" in said and "DETAIL F leaves out 3" in said


@pytest.mark.parametrize("p", [Line(-10, 1, 10, 1), Line(0, 0, 3, 1), Line(6, -9, 6, 9), Line(4, 0, 9, 3), Arc(3, 0, 4), Arc(3, 0, 4, 100, 370), Arc(-3, 1, 4, 100, 370), Arc(0, 0, 2),
                               Arc(0, 0, 9), Arc(20, 0, 3), Arc(0, 6, 7, 0, 90)], ids=str)
def test_what_is_cut_off_at_a_circle(p):
    def points(q, n=4000):
        t = [(i + 0.5) / n for i in range(n)]
        if isinstance(q, Line):
            return [(q.x1 + k * (q.x2 - q.x1), q.y1 + k * (q.y2 - q.y1)) for k in t], math.hypot(q.x2 - q.x1, q.y2 - q.y1)
        a = [math.radians(q.a0 + k * (q.a1 - q.a0)) for k in t]
        return [(q.cx + q.r * math.cos(k), q.cy + q.r * math.sin(k)) for k in a], q.r * math.radians(q.a1 - q.a0)
    P, L = points(p)
    pieces = [points(q) for q in within(p, 0, 0, 5, 0.01)]
    assert sum(k for _, k in pieces) == pytest.approx(L * sum(math.hypot(*q) < 5 for q in P) / len(P), abs=0.03)
    assert all(math.hypot(*q) < 5 + 1e-6 for piece, _ in pieces for q in piece)


def test_tiny_parts_are_enlarged_until_they_can_be_read():
    sheet, _, opts = S.draw(S.cut(S.box(1.6, 0.8, 0.5), S.cyl(0.3, 0.5, (0.4, 0.4, 0))))
    assert sheet.scale == 50 and not errors(sheet, opts)
    assert S.draw(S.box(12, 8, 5))[0].scale <= 10


@pytest.mark.parametrize("name", ["plate", "shaft", "arm"])
def test_the_place_of_a_part_in_space_does_not_matter(name):
    """In many files the parts sit where the assembly has them, far away from zero."""
    arm = lambda: S.fuse(S.cut(S.box(120, 16, 8), S.cyl(5, 8, (110, 8, 0))), S.cut(S.cyl(30, 14, (0, 8, 0)), S.cyl(12, 14, (0, 8, 0))))
    shape = arm() if name == "arm" else getattr(S, name)()
    sheets = [S.draw(S.moved(shape, by))[0] for by in ((0, 0, 0), (310, -270, 95))]
    a, b = (sorted((p.s, round(p.x), p.x, p.y) for p in s.prims if getattr(p, "role", "") in ("dim", "note", "datum")) for s in sheets)
    assert sheets[0].scale == sheets[1].scale and [q[0] for q in a] == [q[0] for q in b]
    assert all(math.dist(p[2:], q[2:]) < 0.05 for p, q in zip(a, b))


def test_a_plate_with_hundreds_of_holes_stays_readable():
    """Too many for a table: every size and count is given, and the largest holes are located."""
    corners = [S.cyl(6, 4, (x, y, 0)) for x in (8, 192) for y in (8, 112)]
    field = [S.cyl(2, 4, (25 + 10 * i, 15 + 6 * j, 0)) for i in range(16) for j in range(16)]
    sheet, _, opts = S.draw(S.cut(S.box(200, 120, 4), *corners, *field))
    words = S.words(sheet, "dim")
    assert "256X Ø2 THRU" in words and "4X Ø6 THRU" in words and not errors(sheet, opts)
    assert not any("HOLE TABLE" in w for w in S.words(sheet)) and any("LIMITED-DIMENSION" in w for w in S.words(sheet))
    assert {"8", "184", "104"} <= set(words) and len(sheet.dims) < 20


def test_engraved_lettering_is_left_to_the_cad_model():
    """Text falls apart into microscopic bores. They get no callout and no section, but the sheet says that it is limited."""
    body = S.cut(S.box(25, 10, 8), S.cyl(0.05, 0.05, (5, 5, 0)), S.cyl(0.04, 0.05, (6, 5, 0)))
    sheet, p, _ = S.draw(body)
    assert not p.sections and not [w for w in S.words(sheet, "dim") if "Ø" in w]
    assert any("LIMITED-DIMENSION" in w for w in S.words(sheet))


def test_options_shape_the_sheet():
    sheet, plan, _ = S.draw(S.plate(), datums=False, sections=False, isometric=False, scale="1:2", sheet="A4", notes=["DEBURR ALL HOLES"])
    assert not sheet.datums and not plan.sections and "iso" not in [v["name"] for v in sheet.views]
    assert sheet.scale == 0.5 and sheet.size_name == "A4" and any("DEBURR ALL HOLES" in w for w in S.words(sheet, "note"))


def test_plan_overrides_reach_the_drawing():
    plan = {"views": ["front", "top"], "section": False, "origin": {"x": 100}, "notes": ["Mask the slot"], "scale": "1:2"}
    sheet, p, _ = S.draw(S.plate(), parts={"P001": {"plan": plan}})
    assert [v["name"] for v in sheet.views] == ["front", "top", "iso"] and not p.sections
    assert p.origin[0] == 100 and sheet.scale == 0.5
    assert {(100 - 12) * 0.5, 100 * 0.5} in [set(d["at"]) for d in sheet.dims if d["view"] == "front" and d["value"] == 12 and d["axis"] == "x"]
    assert any("MASK THE SLOT" in w for w in S.words(sheet, "note"))


def test_datums_can_be_chosen():
    want = {"A": {"axis": "z", "at": 20}, "B": {"diameter": 10}, "C": {"axis": "x", "at": 100}}
    sheet, p, opts = S.draw(S.plate(), parts={"P001": {"plan": {"datums": want}}})
    d = p.describe()
    assert sorted(sheet.datums) == ["A", "B", "C"] and d["datums"]["A"]["at"] == 20 and d["round_datums"]["B"]["diameter"] == 10
    assert ("x", 76) in places(sheet, "front") and ("x", 12) in places(sheet, "front") and p.origin[0] == 100
    assert not errors(sheet, opts)
    for bad, hint in (({"A": {"axis": "z", "at": 3}}, "0, 7, 14, 20"), ({"A": {"diameter": 9}}, "6.6, 10, 11"), ({"B": {"axis": "z", "at": 0}}, "without a gap")):
        with pytest.raises(ValueError, match=hint):
            S.draw(S.plate(), parts={"P001": {"plan": {"datums": bad}}})


def test_the_datum_leader_points_at_the_datum_itself():
    """A counterbored hole shows two circles. The letter belongs to the one that was asked for."""
    for d in (6.6, 11):
        sheet, *_ = S.draw(S.plate(), parts={"P001": {"plan": {"datums": {"A": {"axis": "z", "at": 0}, "B": {"diameter": d}}}}})
        v = next(v for v in sheet.views if v["name"] == "front")
        o, k = v["origin"], v["scale"]
        gap = [abs(math.dist((o[0] + x * k, o[1] + y * k), end) - d / 2 * k) for x in (12, 88) for y in (12, 48) for a, b, *_ in sheet.leaders for end in (a, b)]
        assert min(gap) < 0.02 and sorted(sheet.datums) == ["A", "B"]


def test_a_hidden_datum_bore_gets_its_letter_in_the_section():
    """The wide bore is closed on both sides by smaller ones, so no view shows it as a circle."""
    body = S.cut(S.box(80, 60, 30), S.cyl(12, 30, (40, 30, 0)), S.cyl(24, 14, (40, 30, 8)))
    sheet, p, opts = S.draw(body, parts={"P001": {"plan": {"datums": {"A": {"axis": "z", "at": 0}, "B": {"diameter": 24}}}}})
    words = S.words(sheet, "dim")
    assert p.sections and sorted(sheet.datums) == ["A", "B"] and not errors(sheet, opts)
    assert {"Ø12 THRU", "Ø24 X 14 LONG", "8"} <= set(words)         # size, length and distance from the datum


def test_different_bores_from_both_ends_are_told_apart():
    """A housing with a wide seat on one side and a narrower one on the other."""
    body = S.cut(S.box(80, 60, 40), S.cyl(20, 40, (40, 30, 0)), S.cyl(32, 10, (40, 30, 30)), S.cyl(28, 8, (40, 30, 0)))
    sheet, p, opts = S.draw(body)
    seen_from_above = 1 if p.F.holes[0].steps[-1][0] == 32 else -1            # the part may have been turned over
    near, far = ("⌴ Ø32 ↧10", "⌴ Ø28 ↧8")[::seen_from_above]
    assert {"Ø20 THRU", near + " NEAR SIDE", far + " FAR SIDE"} <= set(S.words(sheet, "dim")) and not errors(sheet, opts)


def test_a_hole_that_no_view_shows_is_reported():
    """Counterbored hole from the side, on a sheet with one view and no section."""
    body = S.cut(S.box(80, 60, 30), S.cyl(5, 80, (0, 30, 15), "x"), S.cyl(9, 6, (0, 30, 15), "x"))
    sheet, _, opts = S.draw(body, sections=False, parts={"P001": {"plan": {"views": ["front"], "front": "+z"}}})
    assert any("section would show it: Ø5 THRU ⌴ Ø9 ↧6" in f["message"] for f in check_sheet(sheet, opts))


AS_IT_STANDS = {"front": "+z", "up": "+y"}


def complete(sheet, opts):
    """Nothing is left to the CAD model, and the checker agrees."""
    return not (sheet.meta["no_size"] or sheet.meta["unseen"] or sheet.meta["buried"] or errors(sheet, opts)
                or any("LIMITED" in w for w in S.words(sheet, "note")))


def test_a_shape_between_two_plates_gets_a_cut():
    """From the front only its hidden lines could be seen, from above only its width. Neither shows what it looks like."""
    sheet, plan, opts = S.draw(S.wedge_between())
    assert plan.views == ["front", "top"] and plan.sections == {"front#0": (2, 15.0)}
    assert places(sheet, "section D") == {("x", 30), ("x", 40), ("x", 60), ("x", 75), ("y", 38)}
    assert S.words(sheet, "section") == ["D", "D"] and "SECTION D-D" in S.words(sheet, "label") and complete(sheet, opts)


def test_a_cut_without_the_datums_is_measured_from_a_hole():
    """The datum edges are not in this cut. Nobody could measure from there, but the Ø8 hole is in it and has its place in the front view."""
    sheet, plan, opts = S.draw(S.tab_behind(), parts={"P001": {"plan": AS_IT_STANDS}})
    assert plan.sections["front#0"] == (2, 15.0) and {("x", 25), ("y", 42)} <= places(sheet, "front")
    assert places(sheet, "section E") == {("x", 5), ("x", 7), ("x", 11), ("x", 13), ("y", 14), ("y", 28)} and complete(sheet, opts)


def test_a_view_is_added_for_what_only_one_side_shows():
    sheet, plan, opts = S.draw(S.side_notch())
    assert plan.views == ["front", "top", "right", "back"] and list(plan.sections) == ["top"]        # a plain view, no second cut
    assert ("z", 5) in places(sheet, "right") and complete(sheet, opts)
    assert S.draw(S.plate())[1].views == ["front", "top", "back"]                                    # without the notch nobody needs it


def test_an_added_view_takes_the_place_of_a_planned_one():
    """The rounded edge asks for the view from the right. The one from the left shows it as well, and the pocket too. Its depth needs a
    cut, which goes into the view from the top instead of standing next to it."""
    sheet, plan, opts = S.draw(S.side_pocket(), parts={"P001": {"plan": AS_IT_STANDS}})
    assert plan.views == ["front", "top", "left"] and plan.sections == {"top": (1, 22.0)} and complete(sheet, opts)
    assert {("R", 8), ("y", 15), ("y", 14), ("z", 12), ("z", 10)} <= places(sheet, "left") and ("x", 8) in places(sheet, "top")


def test_views_that_a_person_has_chosen_stay():
    """Only the cut may come on top, and `section: false` rules that out too. The checker then says what is missing."""
    views = {"views": ["front", "top"]}
    assert S.draw(S.side_notch(), parts={"P001": {"plan": views | {"section": False}}})[1].views == ["front", "top"]
    assert S.draw(S.wedge_between(), parts={"P001": {"plan": views}})[1].sections == {"front#0": (2, 15.0)}
    sheet, plan, opts = S.draw(S.wedge_between(), parts={"P001": {"plan": views | {"section": False}}})
    assert plan.views == ["front", "top"] and not plan.sections
    assert any(f["rule"] == "needs-view" and "a section across z at 15 would" in f["message"] for f in check_sheet(sheet, opts))


def test_added_views_must_make_the_sheet_better(monkeypatch):
    """When the sheet with more views has errors, the first plan is drawn."""
    from mechdraw import qa
    real = qa.check_sheet
    monkeypatch.setattr(qa, "check_sheet", lambda sh, o: real(sh, o) + [dict(level="error", rule="x", message="x")] * any(v["name"] == "section D" for v in sh.views))
    sheet, plan, _ = S.draw(S.wedge_between())
    assert plan.sections == {} and [v["name"] for v in sheet.views] == ["front", "top", "iso"]


def test_a_wall_hidden_behind_one_at_the_same_height_gets_its_own_size():
    """The lug behind the plate is as wide as the first window, 24. In the front view the 24 says nothing about the lug, which cannot be
    seen there, and no other planned view shows its width."""
    sheet, plan, opts = S.draw(S.two_windows(), parts={"P001": {"plan": AS_IT_STANDS}})
    assert plan.views == ["front", "top", "back"] and complete(sheet, opts)
    assert ("y", 24) in places(sheet, "front") and ("y", 24) in places(sheet, "back")


def test_two_sizes_too_close_together_leave_on_opposite_sides():
    """At 1:2 the sides of the windows, 24 and 26 wide, are 0.5 mm apart on paper. Neither window is left out: one is given on the left."""
    sheet, plan, opts = S.draw(S.two_windows(), scale="1:2", parts={"P001": {"plan": AS_IT_STANDS}})
    assert {("y", 24), ("y", 26)} <= places(sheet, "front") and complete(sheet, opts)
    body = next(v["body"] for v in sheet.views if v["name"] == "front")
    x = lambda t: [p.x for p in sheet.prims if getattr(p, "s", "") == t and p.rot]
    assert min(x("24")) < body[0] and min(x("26")) > body[2]


def test_every_radius_has_its_place():
    """Eight radii on one part. The note keeps one for the inside corners and one for the outside edges, all others stand at a leader."""
    sheet, plan, opts = S.draw(S.many_radii())
    notes = [n for n in sheet.meta["notes"] if n.startswith("UNMARKED")]
    leaders = [w for w in S.words(sheet, "dim") if re.fullmatch(r"R\d+", w)]
    assert notes == ["UNMARKED FILLETS: R5", "UNMARKED ROUNDS: R4"] and complete(sheet, opts)
    assert sorted(leaders, key=lambda t: int(t[1:])) == ["R2", "R3", "R6", "R7", "R8", "R10"]


def test_what_an_auxiliary_view_shows_is_not_left_to_the_model():
    """The leaning eye is round about an axis of its own. VIEW D shows it in true size, so the note about the CAD model has no place."""
    sheet, plan, opts = S.draw(S.inclined_eye())
    assert plan.F.freeform > 0.12 and "view D" in [v["name"] for v in sheet.views]
    assert not sheet.meta["limited"] and complete(sheet, opts)


def test_a_radius_without_a_place_is_reported(monkeypatch):
    """No room for more leaders: the note says that some radii are left to the model, the checker names them."""
    from mechdraw.part_sheet import Dims
    call = Dims.call

    def full(self, v, targets, lines, covers=(), weight=5, datum=None):
        if lines == ["R3"]:
            self.model_defined.append((lines[0], None, "note"))
            return False
        return call(self, v, targets, lines, covers, weight, datum)
    monkeypatch.setattr(Dims, "call", full)
    sheet, plan, opts = S.draw(S.many_radii())
    assert "UNMARKED ROUNDS: R4, IN PLACES R3 PER CAD MODEL" in sheet.meta["notes"] and sheet.meta["limited"]
    assert sheet.meta["no_size"] == [{"what": "radius", "size": "R 3"}]
    assert "unclear-size" in [f["rule"] for f in check_sheet(sheet, opts)]


def test_a_bore_with_a_ledge_at_its_end_is_not_a_through_hole():
    """The opening in the floor is square, so the round part of the hole stops at the floor."""
    body = S.cut(S.box(60, 60, 20), S.cyl(30, 12, (30, 30, 8)), S.box(10, 10, 8, (25, 25, 0)))
    sheet, *_ = S.draw(body)
    assert "Ø30 ↧12" in S.words(sheet, "dim")


def test_a_rounded_floor_belongs_to_the_bore():
    """Depth is measured to the flat bottom, and a bore with a bottom is never called a through hole."""
    sheet, p, opts = S.draw(S.cup(floor=4, notches=4))
    text = S.words(sheet, "dim")
    assert {"Ø30 ↧18", "R4", "4X R4 X 4 DEEP"} <= set(text) and not any("THRU" in t for t in text)
    assert not errors(sheet, opts) and not sheet.meta["no_size"]
    stepped = S.rounded(S.cut(S.box(60, 60, 30), S.cyl(10, 30, (30, 30, 0)), S.cyl(24, 12, (30, 30, 18))), 2, lambda q: abs(q[2] - 18) < 1e-6 and abs(q[0] - 30) > 8)
    assert {"Ø10 THRU", "⌴ Ø24 ↧12"} <= set(S.words(S.draw(stepped)[0], "dim"))
    drilled = S.cut(S.box(40, 40, 30), S.cyl(12, 14, (20, 20, 16)), S.ball(12, (20, 20, 16)))
    assert "Ø12 ↧20" in S.words(S.draw(drilled)[0], "dim")


def test_a_shallow_recess_around_a_square_opening_is_not_a_through_hole():
    """Another face of the part lies at the same height as the floor of the recess. That must not confuse it."""
    body = S.cut(S.fuse(S.cyl(60, 3), S.cyl(50, 20, (0, 0, 3))), S.cyl(30, 3), S.box(12, 12, 23, (-6, -6, 0)))
    text = S.words(S.draw(body)[0], "dim")
    assert "Ø30 ↧3" in text and "Ø30 THRU" not in text


def test_a_lip_in_front_of_a_closed_space_is_not_a_through_hole():
    pocket = S.cut(S.box(50, 50, 25, (-25, -25, 0)), S.box(29, 29, 15, (-14.5, -14.5, 7)), S.cyl(28, 3, (0, 0, 22)), S.cyl(3, 7))
    lip = next(h for h in analyse(pocket).holes if h.d > 20)
    assert not lip.thru and lip.depth == pytest.approx(3)
    walls = S.cut(S.box(80, 80, 40), S.box(70, 70, 30, (5, 5, 5)), S.cyl(28, 5, (40, 40, 35)))       # a hole in the wall of a box is one
    assert next(h for h in analyse(walls).holes).thru


def test_a_ring_groove_is_one_note():
    body = S.cut(S.cyl(60, 20), S.cut(S.cyl(44, 5, (0, 0, 15)), S.cyl(34, 5, (0, 0, 15))))
    sheet, p, opts = S.draw(body)
    text = S.words(sheet, "dim")
    assert "GROOVE Ø34 TO Ø44 ↧5" in text and not {"Ø34", "Ø44", "Ø44 ↧5"} & set(text)
    assert not errors(sheet, opts) and not sheet.meta["no_size"]


def test_equal_holes_from_both_ends_stay_on_their_axis():
    body = S.cut(S.box(80, 50, 60), *[S.cyl(8, 15, (x, 20, z)) for x in (25, 60) for z in (0, 45)])
    F = analyse(body)
    assert sorted((*(round(v, 3) for v in h.c), h.entry) for h in F.holes) == [(25, 20, -1), (25, 20, 1), (60, 20, -1), (60, 20, 1)]
    assert {"4X Ø8 ↧15", "2 EACH END"} <= set(S.words(S.draw(body)[0], "dim"))


def test_chamfers_and_tapers_inside_a_bore_are_given():
    """Left out without a word in an early version: the worst mistake a drawing can make."""
    ring = S.cut(S.cyl(40, 30), S.cyl(20, 30), S.cone(22, 20, 1), S.cone(20, 22, 1, (0, 0, 29)))
    assert "2X 1 X 45°" in S.words(S.draw(ring)[0], "dim")
    lead = S.cut(S.cyl(40, 30), S.cyl(20, 30), S.cone(24, 20, 8))
    sheet, _, opts = S.draw(lead)
    assert "Ø24 TO Ø20 X 8 LONG" in S.words(sheet, "dim") and not errors(sheet, opts)
    sunk = S.cut(S.box(60, 40, 12), S.cyl(6, 12, (30, 20, 0)), S.cone(12, 6, 3, (30, 20, 0)), S.cone(6, 12, 3, (30, 20, 9)))
    assert "⌵ Ø12 X 90° BOTH ENDS" in S.words(S.draw(sunk)[0], "dim")


def test_a_chamfer_around_an_outline_counts_once():
    """Eight faces around the plate and four holes, one cut. "12X" would send the reader looking for twelve places."""
    at = [(x, y, 0) for x in (15, 65) for y in (15, 45)]
    plate = S.rounded(S.box(80, 60, 12), 10, lambda q: abs(q[2] - 6) < 1)
    plain = S.cut(plate, *[S.cyl(9, 12, q) for q in at])
    sheet, _, opts = S.draw(S.chamfered(plain, 1, lambda q: q[2] < 1e-6))
    assert {"1 X 45° ALL AROUND", "4X Ø9 THRU", "⌵ Ø11 X 90°"} <= set(S.words(sheet, "dim")) and not errors(sheet, opts)
    deep = S.cut(plain, *[S.cyl(15, 6, (x, y, 6)) for x, y, _ in at])
    sheet, _, opts = S.draw(S.chamfered(deep, 1, lambda q: q[2] < 1e-6))
    assert {"1 X 45° ALL AROUND", "4X Ø9 THRU", "⌴ Ø15 ↧6", "4X 1 X 45°"} <= set(S.words(sheet, "dim")) and not errors(sheet, opts)


def test_two_chamfers_that_meet_in_a_groove_are_two():
    pin = S.chamfered(S.cyl(20, 10), 1, lambda q: q[2] > 9.99)
    ring = S.chamfered(S.cut(S.cyl(40, 10), S.cyl(20, 10)), 1, lambda q: q[2] > 9.99 and math.hypot(q[0], q[1]) < 11)
    sheet, _, _ = S.draw(S.cut(S.fuse(pin, ring), S.cyl(6, 10)))
    assert "2X 1 X 45°" in S.words(sheet)


def test_both_sides_of_a_rib_are_located_in_one_view():
    sheet, _, opts = S.draw(S.fuse(S.box(90, 60, 12), S.box(12, 60, 70), S.box(40, 10, 40, (12, 25, 12))), up_axis="z")
    at = {d["value"]: d["view"] for d in sheet.dims if d["value"] in (25, 10)}
    assert len(at) == 2 and len(set(at.values())) == 1 and not errors(sheet, opts)


def test_equal_tapers_share_one_note():
    pegs = [q for x in (20, 60, 100) for q in (S.cyl(12, 6, (x, 20, 10)), S.cone(12, 6, 9, (x, 20, 16)))]
    sheet, _, opts = S.draw(S.fuse(S.box(120, 40, 10), *pegs))
    assert [t for t in S.words(sheet, "dim") if " X 18.43°" in t or " LONG" in t] in (["3X 9 X 18.43°"], ["3X Ø12 TO Ø6 X 9 LONG"])
    assert not errors(sheet, opts)


def test_a_star_of_arcs_and_lines_is_given_in_full():
    sheet, _, opts = S.draw(S.cut(S.cyl(50, 12), S.moved(S.star(), (0, 0, 6))))
    text = S.words(sheet, "dim")
    assert "5X INTERNAL PROFILE EQ SP" in text and "JOINED BY TANGENT LINES" in text and "FORM PER CAD MODEL" not in text
    on = [float(m[1]) for t in text for m in [re.fullmatch(r"5X R2 CENTERED ON Ø([\d.]+)", t)] if m]
    # Centre of a corner rounding: r / sin(half the corner angle) inwards from the corner.
    tip, valley = (15, 0), (8 * math.cos(math.pi / 5), 8 * math.sin(math.pi / 5))
    half = math.atan2(valley[1], tip[0] - valley[0])
    inner = math.pi - half - math.pi / 5
    assert on == pytest.approx([2 * (15 - 2 / math.sin(half)), 2 * (8 + 2 / math.sin(inner))], abs=0.02)


def test_what_has_no_size_is_named():
    """An oblique face cannot be dimensioned yet, so the sheet and the check have to say so."""
    knife = S.tilted(S.box(200, 200, 100, (-100, -100, 28)), (30, 20, 28), (1, 0.4, 0), 10)
    sheet, _, opts = S.draw(S.cut(S.box(60, 40, 30), knife))
    assert {"what": "compound angle"} in sheet.meta["no_size"]
    assert any(f["rule"] == "limited-dimension" and "1 compound angle" in f["message"] for f in check_sheet(sheet, opts))
    assert any("LIMITED-DIMENSION" in w for w in S.words(sheet))


def test_single_dimensions_can_be_asked_for_and_dropped():
    ribs = [S.box(2, 40, 1 + 0.2 * i, (3 + 6.1 * i, 0, 10)) for i in range(19)]
    body = S.fuse(S.box(120, 40, 10), *ribs)
    draw = lambda **plan: S.draw(body, parts={"P001": {"plan": {"front": "-y", "up": "+z", **plan}}})
    sheet, p, _ = draw()
    left = [q["at"] for q in sheet.meta["no_size"] if q.get("axis") == "x"]
    given = [d["value"] for d in sheet.dims if d["axis"] == "x"]
    assert left and p.origin[0] == 0
    want, drop = left[0], next(v for v in given if 0 < v < 100)
    again, *_ = draw(dims={"x": [want]}, skip_dims={"x": [drop]})
    now = [d["value"] for d in again.dims if d["axis"] == "x"]
    assert want in now and drop not in now
    with pytest.raises(ValueError, match="outside the part"):
        draw(dims={"x": [500]})
    assert any("no view shows" in i for i in draw(dims={"x": [57.77]})[0].issues)


def test_a_flag_note_points_at_its_place():
    flag = {"text": "Sealing surface. Keep free of scratches", "view": "front", "at": [100, 45]}
    sheet, _, opts = S.draw(S.plate(), parts={"P001": {"plan": {"notes": ["Deburr", flag]}}})
    assert S.words(sheet, "flag") == ["1", "1"]                                      # in the list and at the place
    notes = S.words(sheet, "note")
    assert "SEALING SURFACE. KEEP FREE OF SCRATCHES" in notes and "2. DEBURR" in notes and not errors(sheet, opts)
    v = next(v for v in sheet.views if v["name"] == "front")
    spot = tuple(v["origin"][i] + c * v["scale"] for i, c in enumerate(flag["at"]))
    assert any(k == "flag" and math.dist(a, spot) < 1e-6 for a, b, k in sheet.leaders)
    with pytest.raises(ValueError, match="no view 'left'"):
        S.draw(S.plate(), parts={"P001": {"plan": {"notes": [{**flag, "view": "left"}]}}})


def test_a_coating_needs_a_word_about_the_sizes():
    for said, note in (({}, False), ({"coating": "after"}, True)):
        sheet, _, opts = S.draw(S.box(30, 20, 10), default_finish="ANODISE BLACK", **said)
        assert any("ALL DIMENSIONS APPLY AFTER COATING" in w for w in S.words(sheet, "note")) == note
        assert any(f["rule"] == "coating" for f in check_sheet(sheet, opts)) != note
    sheet, *_ = S.draw(S.box(30, 20, 10), coating="after")                           # no finish, nothing to say
    assert not S.words(sheet, "note")


def test_the_surface_that_locates_the_part_is_the_datum():
    from mechdraw.part_sheet import PartPlan
    ring = S.cut(S.cyl(60, 12), S.cyl(20, 12))                                      # a wheel: the rim is larger, the bore does the work
    alone, fitted = PartPlan(S.part(ring), Options()), PartPlan(S.part(ring), Options(), fits={20.0: (2, 240.0, "BEARING")})
    assert alone.describe()["axis_datum"] == 60 and fitted.describe()["round_datums"]["A"]["diameter"] == 20


@pytest.mark.parametrize("bad", [{"scale": "big"}, {"sheet": "A9"}, {"units": "ft"}, {"decimals": 9}, {"formats": ["exe"]}, {"sheet_size": "A3"},
                                 {"datums": "yes"}, {"parts": {"P001": {"plan": {"sections": 1}}}}, {"parts": {"P001": {"mat": "BRASS"}}},
                                 {"coating": "maybe"}, {"parts": {"P001": {"plan": {"dims": [12]}}}}, {"parts": {"P001": {"plan": {"notes": [{"text": "X"}]}}}}])
def test_wrong_options_are_refused_by_name(bad):
    with pytest.raises(ValueError, match=str(next(iter(bad)) if "parts" not in bad else "Known keys|must look like|each note is text")):
        S.draw(S.box(10, 10, 10), **bad)


@pytest.mark.parametrize("plan, say", [
    ({"views": ["inside"]}, "may hold front, top"), ({"views": 5}, "may hold front, top"), ({"scale": "huge"}, "a ratio such as 1:2"), ({"front": "+q"}, "one of +x"),
    ({"front": "+x", "up": "-x"}, "two different axes"), ({"section": "diagonal"}, "must look like"), ({"section": True}, "must look like"),
    ({"section": {"at": 5}}, "must look like"), ({"section": {"view": "top", "at": 999}}, "does not cut the part, which goes from"), ({"section": {"axis": "x", "at": 0}}, "does not cut the part")])
def test_a_plan_that_cannot_be_drawn_is_refused(plan, say):
    with pytest.raises(ValueError) as e:
        S.draw(S.plate(), parts={"P001": {"plan": plan}})
    assert say in str(e.value)


def test_texts_keep_to_known_wording(plate):
    """Agents and shops search for these words, so a change must be deliberate."""
    for t in S.words(plate[0], "dim"):
        assert re.fullmatch(r"[0-9A-Z Ø⌴⌵↧.°()-]+", t), t
