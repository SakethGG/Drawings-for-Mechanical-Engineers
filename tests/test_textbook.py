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


@pytest.fixture(scope="module")
def hub():
    return drawn(S.hub())


def test_nothing_runs_across_a_cut_face(hub):
    """The kernel once drew the edge of the fillet, which lies behind the cut face, as a visible line."""
    for name, axis in (("front", 2), ("top", 1)):
        pr, cut, _ = cut_and_project(S.hub(), axis, 0.0, FRAMES[name])
        assert cut is not None
        assert not [k for k in pr.visible if LineString(k.points()).intersection(cut.buffer(-0.7)).length > 0.1]


def test_a_single_view_cut_along_its_axis_needs_no_cutting_line():
    sheet, plan, _ = drawn(S.cup())
    assert plan.views == ["front"] and plan.sections
    assert not any(w.startswith("SECTION") for w in S.words(sheet, "label"))


def test_a_screw_hole_in_the_middle_is_not_a_main_bore():
    s = S.fuse(S.box(80, 50, 10), S.box(10, 50, 60))
    s = S.cut(s, S.cyl(6.6, 10, (0, 25, 40), "x"))
    _, plan, _ = drawn(s)
    assert not plan.datum_round                                 # its sizes start at a face


# ---- holes
def square(d):
    return S.cut(S.box(80, 60, 10), S.cyl(d, 10, (40, 30, 0)), *(S.cyl(5, 10, (x, y, 0)) for x in (25, 55) for y in (15, 45)))


@pytest.mark.parametrize("middle,circle", [(8, False), (30, True)])
def test_a_square_of_holes_needs_a_real_centre_to_be_a_pitch_circle(middle, circle):
    sheet, *_ = drawn(square(middle))
    assert any("EQ SP" in w for w in S.words(sheet, "dim")) == circle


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
