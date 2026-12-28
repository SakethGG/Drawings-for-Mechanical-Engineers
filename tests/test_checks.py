"""The checker must catch a bad sheet. Each test plants one fault in a good sheet and expects its rule."""
import copy
import math

import numpy as np
import pytest
import solids as S
from shapely.geometry import Polygon

from mechdraw.canvas import Line, Text
from mechdraw.projection import Curve, Projection, hatch_lines, tidy
from mechdraw.qa import check_sheet
from mechdraw.standards import Options
from mechdraw.view import View


@pytest.fixture(scope="module")
def good():
    sheet, _, opts = S.draw(S.plate())
    assert not [f for f in check_sheet(sheet, opts) if f["level"] == "error"]
    return sheet, opts


def found(sheet, opts):
    return {f["rule"] for f in check_sheet(sheet, opts) if f["level"] == "error"}


@pytest.fixture
def sheet(good):
    return copy.deepcopy(good[0])


def test_overlapping_text(sheet, good):
    t = next(p for p in sheet.prims if isinstance(p, Text) and p.role == "dim")
    sheet.add(copy.copy(t))
    assert "text-overlap" in found(sheet, good[1])


def test_text_outside_the_border(sheet, good):
    sheet.add(Text(sheet.size[0] - 2, 100, "LOST", role="note"))
    assert "inside-frame" in found(sheet, good[1])


def test_text_on_the_outline_of_the_part(sheet, good):
    t = next(p for p in sheet.prims if isinstance(p, Text) and p.role == "dim" and not p.rot)
    sheet.add(Line(t.x - 20, t.y + t.h / 2, t.x + 20, t.y + t.h / 2, "VISIBLE"))
    assert "text-on-geometry" in found(sheet, good[1])


def test_missing_dimension(sheet, good):
    sheet.dims = [d for d in sheet.dims if d["value"] != 76]
    assert "dimension-missing" in found(sheet, good[1])


def test_views_out_of_line(sheet, good):
    v = next(v for v in sheet.views if v["name"] == "top")
    v["origin"] = (v["origin"][0] + 1, v["origin"][1])
    assert "view-alignment" in found(sheet, good[1])


def test_datum_letter_used_twice(sheet, good):
    sheet.datums.append("A")
    assert "datums" in found(sheet, good[1])


def test_planned_datum_without_a_letter(sheet, good):
    sheet.datums.remove("A")
    assert any(f["rule"] == "datums" and "datum A" in f["message"] for f in check_sheet(sheet, good[1]))


def test_small_lettering(sheet, good):
    sheet.add(Text(60, 60, "TINY", h=1.2, role="dim"))
    assert "text-height" in found(sheet, good[1])


def test_blocks_on_top_of_each_other(sheet, good):
    sheet.blocks.append(("notes", next(b for n, b in sheet.blocks if n == "title block")))
    assert "block-overlap" in found(sheet, good[1])


def test_a_leader_that_ends_in_the_open(sheet, good):
    _, elbow, _ = next(k for k in sheet.leaders if k[2] == "note")
    sheet.leaders.append((elbow, elbow, "note"))
    assert "leader-target" in found(sheet, good[1])


@pytest.fixture(scope="module")
def cut_sheet():
    sheet, plan, opts = S.draw(S.hub())
    assert plan.sections and not [f for f in check_sheet(sheet, opts) if f["level"] == "error"]
    return sheet, opts


def test_a_section_without_hatching(cut_sheet):
    sheet = copy.deepcopy(cut_sheet[0])
    sheet.prims = [p for p in sheet.prims if getattr(p, "layer", "") != "HATCH"]
    assert "empty-section" in found(sheet, cut_sheet[1])


def test_a_line_across_a_cut_face(cut_sheet):
    sheet = copy.deepcopy(cut_sheet[0])
    h = max((p for p in sheet.prims if getattr(p, "layer", "") == "HATCH"), key=lambda p: math.hypot(p.x2 - p.x1, p.y2 - p.y1))
    x, y = (h.x1 + h.x2) / 2, (h.y1 + h.y2) / 2
    sheet.add(Line(x, y - 4, x, y + 4, "VISIBLE"))
    assert "line-in-section" in found(sheet, cut_sheet[1])


def test_a_speck_is_found_and_a_short_edge_is_not(cut_sheet):
    sheet = copy.deepcopy(cut_sheet[0])
    rules = lambda: {f["rule"] for f in check_sheet(sheet, cut_sheet[1])}
    assert "stray-line" not in rules()
    sheet.add(Line(20, 20, 30, 20, "VISIBLE"), Line(30, 20, 30.2, 20.1, "VISIBLE"), Line(30.2, 20.1, 40, 40, "VISIBLE"))
    assert "stray-line" not in rules()                           # a tiny corner of an outline
    sheet.add(Line(25, 20, 25, 20.2, "VISIBLE"))
    assert "stray-line" in rules()


def test_a_section_whose_cutting_line_has_no_letters(cut_sheet):
    sheet = copy.deepcopy(cut_sheet[0])
    letter = next(v["label"] for v in sheet.views if v["label"].startswith("SECTION"))[-1]
    sheet.prims.remove(next(p for p in sheet.prims if isinstance(p, Text) and p.role == "section" and p.s == letter))
    assert "view-letters" in found(sheet, cut_sheet[1])


def test_dimension_lines_too_close_together(sheet, good):
    a, b = max(sheet.dimlines, key=lambda q: math.dist(*q))
    n = (0, 4) if abs(a[1] - b[1]) < 1e-6 else (4, 0)
    sheet.dimlines.append(((a[0] + n[0], a[1] + n[1]), (b[0] + n[0], b[1] + n[1])))
    assert "dimension-spacing" in {f["rule"] for f in check_sheet(sheet, good[1])}


@pytest.mark.parametrize("scale", [0.75, 1 / 3])
def test_a_scale_that_is_not_recommended(sheet, good, scale):
    sheet.scale = scale
    assert "standard-scale" in {f["rule"] for f in check_sheet(sheet, good[1])}


def test_an_arrow_meets_the_part_of_a_circle_that_is_drawn():
    corners = [(0, 0), (100, 0), (100, 60), (0, 60), (0, 0)]
    half = Curve("arc", c=(85, 30), r=10, a0=100, a1=260)                 # the near side of this circle merges into the part
    view = View("front", Projection(visible=[Curve("line", [a, b]) for a, b in zip(corners, corners[1:])] + [half]), 1.0, Options())
    view.callout([((85, 30), 10)], ["Ø20"])
    (tip, *_), = view.finish().leaders
    assert math.dist(tip, (85, 30)) == pytest.approx(10)
    assert 100 < math.degrees(math.atan2(tip[1] - 30, tip[0] - 85)) % 360 < 260


def test_a_number_that_steps_over_a_line_stays_tied_to_its_arrow():
    """ASME, level numbers: the 6 does not fit between its arrows, and an extension line of the 20 runs where it would stand next to them."""
    corners = [(0, 0), (60, 0), (60, 40), (0, 40), (0, 0)]
    view = View("front", Projection(visible=[Curve("line", [a, b]) for a, b in zip(corners, corners[1:])]), 1.0, Options.from_dict({"standard": "ASME"}))
    for a, b in ((24, 30), (17, 37), (0, 40)):
        view.dim("left", a, b, 0, 0, b - a)
    prims = view.finish().prims
    six = next(p for p in prims if isinstance(p, Text) and p.s == "6")
    lines = [sorted((p.y1, p.y2)) for p in prims if isinstance(p, Line) and p.layer == "DIM" and p.x1 == p.x2 == pytest.approx(six.x)]
    assert not any(six.y - 0.5 < y < six.y + six.h + 0.5 for y in (17, 37))
    gap = min(min(abs(lo - six.y - six.h), abs(six.y - hi)) for lo, hi in lines)
    assert gap < 1.5 and not any(lo < six.y + six.h and hi > six.y for lo, hi in lines)


def test_a_note_with_several_sizes_is_unclear(sheet, good):
    """Which of the two radii belongs to which corner?"""
    def unclear(*notes):
        sheet.meta["notes"] = list(notes)
        return sum(f["rule"] == "unclear-size" for f in check_sheet(sheet, good[1]))
    assert unclear("UNMARKED FILLETS: R3", "UNMARKED ROUNDS: R1", "DEBURR ALL EDGES, 0.2 TO 0.5") == 0
    assert unclear("UNMARKED FILLETS: R3, R5", "UNMARKED CHAMFERS: 1 X 45° TO 3 X 45°, PER CAD MODEL") == 2


def test_a_leader_keeps_off_the_arrows_of_a_cutting_plane():
    round_part = Projection(visible=[Curve("arc", c=(0, 0), r=20)])
    view = View("left", round_part, 1.0, Options())
    view.cut_line(True, 0, "C", 1)
    view.callout([((0, -20), 0)], ["NOTE"])
    (tip, elbow, _), = view.finish().leaders
    assert not (-1 < elbow[0] < 7 and abs(elbow[1] + 25) < 1)


def test_hatching_outside_a_view(sheet, good):
    x0, y0, x1, y1 = next(v["body"] for v in sheet.views if v["name"] == "front")
    sheet.add(Line(x0, y0, x0 - 30, y0 - 30, "HATCH"))
    assert "hatching" in found(sheet, good[1])


def test_hatching_stops_at_the_edge_of_a_region_with_untidy_corners():
    """Two corners a rounding error apart, as they come out of a section cut."""
    e = 1.2e-14
    region = Polygon([(129.54, -20.193), (118.11, -20.193 - e), (118.11, -20.193), (118.11, 54.737), (118.11 + 3 * e, 54.737 + 2 * e),
                      (121.92 + 2 * e, 58.547), (121.92, 58.547 - 2 * e), (129.54, 58.547 - 2 * e), (129.54, -20.193 + e)])
    lines = np.array(hatch_lines(tidy(region), 3, 45))
    assert len(lines) > 20 and lines[..., 0].min() > 118.1 and lines[..., 0].max() < 129.55
