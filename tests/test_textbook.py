"""Parts as they are drawn in textbooks. Each test holds one habit of a good drawing that a sheet once got wrong."""
import math

import pytest
import solids as S

from mechdraw.projection import FRAMES, LineString, cut_and_project
from mechdraw.qa import check_sheet


def drawn(shape, **opts):
    sheet, plan, o = S.draw(shape, **opts)
    assert not [f for f in check_sheet(sheet, o) if f["level"] == "error"]
    return sheet, plan, o


@pytest.fixture(scope="module")
def hub():
    return drawn(S.hub())


def test_nothing_runs_across_a_cut_face(hub):
    """The kernel once drew the edge of the fillet, which lies behind the cut face, as a visible line."""
    for name, axis in (("front", 2), ("top", 1)):
        pr, cut, _ = cut_and_project(S.hub(), axis, 0.0, FRAMES[name])
        assert cut is not None
        assert not [k for k in pr.visible if LineString(k.points()).intersection(cut.buffer(-0.7)).length > 0.1]


def test_a_cut_through_a_point_of_contact_is_still_hatched():
    """Two bores that touch each other in the cutting plane: the kernel then loses the cut face."""
    s = S.cut(S.box(60, 40, 40), S.cyl(20, 40, (20, 20, 0)), S.cyl(20, 40, (40, 20, 0)))
    _, cut, _ = cut_and_project(s, 1, 20.0, FRAMES["top"])
    assert cut is not None and cut.area == pytest.approx(20 * 40, rel=0.02)
