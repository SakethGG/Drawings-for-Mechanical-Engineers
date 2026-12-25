"""Parts as they are drawn in textbooks. Each test holds one habit of a good drawing that a sheet once got wrong."""
import math

import pytest
import solids as S

from mechdraw.features import analyse
from mechdraw.projection import FRAMES, LineString, cut_and_project
from mechdraw.qa import check_sheet
from mechdraw.standards import usable_scales


def drawn(shape, **opts):
    sheet, plan, o = S.draw(shape, **opts)
    assert not [f for f in check_sheet(sheet, o) if f["level"] == "error"]
    return sheet, plan, o


def sizes(sheet, view=None):
    return {(d["axis"], round(d["value"], 2)) for d in sheet.dims if view in (None, d["view"])}


def linear(sheet):
    return sorted(round(d["value"], 2) for d in sheet.dims if d["kind"] == "linear")


@pytest.fixture(scope="module")
def flange():
    return drawn(S.diamond_flange())


@pytest.fixture(scope="module")
def hub():
    return drawn(S.hub())


@pytest.fixture(scope="module")
def ears():
    return drawn(S.three_ears())


@pytest.fixture(scope="module")
def block():
    return drawn(S.bearing_block())


@pytest.fixture(scope="module")
def bracket():
    return drawn(S.inclined_bracket())


@pytest.fixture(scope="module")
def key():
    return drawn(S.keyed_shaft())


# ---- outlines of arcs and tangent lines
def test_tangent_points_get_no_size(flange):
    sheet, *_ = flange
    assert {"2X R17", "Ø64", "2X Ø14 THRU"} <= set(S.words(sheet, "dim"))
    assert linear(sheet) == [14, 22, 33, 96, 130]              # and nothing for the ends of the four tangent lines
    assert not sheet.meta["no_size"]


def test_an_overall_size_that_follows_from_radii_is_for_reference(flange):
    words = S.words(flange[0], "dim")
    assert "(130)" in words and "(64)" not in words            # the diameter says the same


def test_a_section_replaces_the_elevation_it_repeats(flange):
    sheet, plan, _ = flange
    assert len(plan.views) == 2 and len(plan.sections) == 1
    assert "Ø6 THRU" in S.words(sheet, "dim")                  # the cross hole is seen in the section


def test_ears_are_placed_by_a_pitch_circle(ears):
    sheet, *_ = ears
    words = S.words(sheet, "dim")
    assert "6X Ø12 THRU" in words and "3 PLACES EQ SP ON Ø90 PCD" in words
    assert linear(sheet) == [8, 44, 60, 92.5, 102.94] and {"(92.5)", "(102.94)"} <= set(words)      # no coordinates of ears or corners


# ---- turned parts
def test_a_hub_shows_its_diameters_in_the_section(hub):
    sheet, plan, _ = hub
    assert {("Ø", 140), ("Ø", 70), ("Ø", 38)} <= {(d["axis"], d["value"]) for d in sheet.dims if d["view"] == "front" and d["kind"] == "linear"}
    assert "front" in plan.sections and plan.describe()["round_datums"]["A"]["diameter"] == 38          # it sits on its bore
    assert "EQ SP ON Ø108 PCD" in S.words(sheet, "dim")


def test_nothing_runs_across_a_cut_face(hub):
    """The kernel once drew the edge of the fillet, which lies behind the cut face, as a visible line."""
    for name, axis in (("front", 2), ("top", 1)):
        pr, cut, _ = cut_and_project(S.hub(), axis, 0.0, FRAMES[name])
        assert cut is not None
        assert not [k for k in pr.visible if LineString(k.points()).intersection(cut.buffer(-0.7)).length > 0.1]


def test_a_keyway_has_its_length_in_the_long_view_and_the_rest_in_the_cross_section(key):
    sheet, plan, _ = key
    assert ("x", 30) in sizes(sheet, "front")
    cut = next(v["name"] for v in sheet.views if v["name"].startswith("section"))
    values = {v for _, v in sizes(sheet, cut)}
    assert {8, 26} <= values                                   # width, and depth from the far side of the Ø30 shoulder
    assert not any("SLOT" in w for w in S.words(sheet, "dim"))


def test_a_single_view_cut_along_its_axis_needs_no_cutting_line():
    sheet, plan, _ = drawn(S.cup())
    assert plan.views == ["front"] and plan.sections
    assert not any(w.startswith("SECTION") for w in S.words(sheet, "label"))


# ---- cast and welded shapes
def test_a_bearing_block_stands_on_its_base_and_is_sized_across_the_middle(block):
    sheet, plan, _ = block
    assert plan.describe()["origin"]["y"] == plan.F.box[1]      # heights start at the seat
    assert {("x", 150), ("x", 126), ("y", 15), ("y", 60)} <= sizes(sheet)
    assert "R30" in S.words(sheet, "dim") and "(90)" in S.words(sheet, "dim")


def test_a_screw_hole_in_the_middle_is_not_a_main_bore():
    s = S.fuse(S.box(80, 50, 10), S.box(10, 50, 60))
    s = S.cut(s, S.cyl(6.6, 10, (0, 25, 40), "x"))
    _, plan, _ = drawn(s)
    assert not plan.datum_round                                 # its sizes start at a face


def test_a_sloping_plate_gets_its_angle_and_an_auxiliary_view(bracket):
    sheet, plan, _ = bracket
    assert len(plan.tilts) == 1 and any(v["label"].startswith("VIEW ") for v in sheet.views)
    assert "35°" in S.words(sheet, "dim") and "Ø20 THRU" in S.words(sheet, "dim") and "2X Ø6.6 THRU" in S.words(sheet, "dim")
    assert 12 in {round(d["value"], 2) for d in sheet.dims if d["axis"] == "aligned"}                    # the thickness, square to the slope


def test_the_auxiliary_view_can_be_switched_off():
    _, plan, _ = S.draw(S.inclined_bracket(), parts={"P001": {"plan": {"auxiliary": False}}})
    assert not plan.tilts


# ---- holes
def square(d):
    return S.cut(S.box(80, 60, 10), S.cyl(d, 10, (40, 30, 0)), *(S.cyl(5, 10, (x, y, 0)) for x in (25, 55) for y in (15, 45)))


@pytest.mark.parametrize("middle,circle", [(8, False), (30, True)])
def test_a_square_of_holes_needs_a_real_centre_to_be_a_pitch_circle(middle, circle):
    sheet, *_ = drawn(square(middle))
    assert any("EQ SP" in w for w in S.words(sheet, "dim")) == circle


def test_equal_steps_are_one_dimension():
    s = S.cut(S.box(110, 30, 10), *(S.cyl(6, 10, (15 + 20 * i, 15, 0)) for i in range(5)))
    sheet, *_ = drawn(s)
    assert "4X 20 (=80)" in S.words(sheet, "dim") and ("x", 15) in sizes(sheet)


def test_a_rib_gets_its_thickness_and_one_position():
    """25 and 35 from the edge leave the reader to work out that the rib is 10 thick."""
    s = S.fuse(S.box(90, 60, 12), S.box(12, 60, 70), S.box(43, 10, 30, (12, 25, 12)))
    s = S.cut(s, S.cyl(9, 12, (75, 14, 0)))
    sheet, *_ = drawn(s)
    assert {("z", 25), ("z", 10)} <= sizes(sheet) and ("z", 35) not in sizes(sheet)     # the depth of the part lies along z on the sheet


def test_a_groove_gets_its_width():
    s = S.cut(S.box(80, 40, 30), S.box(14, 40, 12, (20, 0, 18)), S.cyl(6, 30, (60, 12, 0)))
    sheet, *_ = drawn(s)
    assert {("x", 20), ("x", 14)} <= sizes(sheet) and ("x", 34) not in sizes(sheet)


def test_a_side_that_is_also_the_end_of_the_part_closes_no_chain():
    s = S.fuse(S.box(60, 40, 10), S.box(15, 40, 30, (45, 0, 0)))
    sheet, *_ = drawn(s)
    x = [v for a, v in sizes(sheet) if a == "x"]
    assert len(x) == 2 and 60 in x                       # two of 45, 15 and 60, never all three


def test_hole_positions_are_exact():
    f = analyse(S.cut(S.box(50, 50, 5), S.cyl(6, 5, (12.3456, 7.0044, 0))))
    assert math.dist(f.holes[0].c, (12.3456, 7.0044)) < 1e-4


def test_a_cut_through_a_point_of_contact_is_still_hatched():
    """Two bores that touch each other in the cutting plane: the kernel then loses the cut face."""
    s = S.cut(S.box(60, 40, 40), S.cyl(20, 40, (20, 20, 0)), S.cyl(20, 40, (40, 20, 0)))
    _, cut, _ = cut_and_project(s, 1, 20.0, FRAMES["top"])
    assert cut is not None and cut.area == pytest.approx(20 * 40, rel=0.02)


def test_iso_sheets_keep_to_the_recommended_scales():
    iso = usable_scales("ISO")
    assert {1, 2, 5, 10, 0.5, 0.2, 0.1} <= {round(s, 6) for s in iso}
    assert not {3, 0.75, 8} & {round(s, 6) for s in iso}
