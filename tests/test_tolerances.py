"""Limits from the tables, and accepted tolerances on a sheet: the right text at the right size, and nothing that nobody accepted."""
import copy
from types import SimpleNamespace

import pytest
import shapely
import solids as S

from mechdraw.approval import effect
from mechdraw.canvas import Text
from mechdraw.limits import bearing, general, iso_limits
from mechdraw.qa import check_sheet
from mechdraw.standards import Options
from mechdraw.tolerances import check_entry, deviations, parse_id, size_limits
from mechdraw.view import View

# Published values in micrometres: Miki Pulley and Simply Bearings, see docs/REFERENCE_PATTERNS.md (I286).
PUBLISHED = {
    "H7": {5: (12, 0), 10: (15, 0), 18: (18, 0), 30: (21, 0), 50: (25, 0), 62: (30, 0), 120: (35, 0), 180: (40, 0), 250: (46, 0), 400: (57, 0)},
    "H8": {30: (33, 0), 62: (46, 0), 100: (54, 0)}, "H11": {30: (130, 0)}, "F7": {30: (41, 20), 62: (60, 30)}, "G7": {30: (28, 7), 62: (40, 10)},
    "E8": {30: (73, 40)}, "Js7": {30: (10.5, -10.5)}, "K7": {30: (6, -15), 62: (9, -21), 100: (10, -25)}, "K8": {30: (10, -23)}, "M7": {30: (0, -21), 62: (0, -30)},
    "N7": {30: (-7, -28), 62: (-9, -39)}, "N9": {8: (0, -36), 30: (0, -52)}, "P7": {30: (-14, -35), 62: (-21, -51)}, "P9": {8: (-15, -51)},
    "g6": {30: (-7, -20), 62: (-10, -29)}, "h6": {25: (0, -13), 62: (0, -19)}, "f7": {30: (-20, -41), 62: (-30, -60)}, "e8": {30: (-40, -73)}, "d9": {30: (-65, -117)},
    "js6": {30: (6.5, -6.5)}, "k5": {30: (11, 2)}, "k6": {30: (15, 2), 62: (21, 2), 100: (25, 3)}, "m6": {30: (21, 8), 62: (30, 11)}, "n6": {30: (28, 15)}, "p6": {30: (35, 22), 62: (51, 32)}}


@pytest.mark.parametrize("cls", PUBLISHED)
def test_limits_are_those_of_the_published_tables(cls):
    for d, (up, lo) in PUBLISHED[cls].items():
        got = iso_limits(d, cls.replace("Js", "JS"))
        assert (round(got[0] * 1000, 1), round(got[1] * 1000, 1)) == (up, lo), f"{cls} at {d}"


def test_general_tolerances_and_bearings():
    assert [general(v, "m") for v in (3, 6, 30, 100, 400, 1000)] == [0.1, 0.1, 0.2, 0.3, 0.5, 0.8]
    assert [general(v, "f") for v in (3, 30, 120)] == [0.05, 0.1, 0.15] and general(0.3, "m") is None
    assert bearing(30, bore=True) == (0, -0.010) and bearing(62, bore=False) == (0, -0.013)


@pytest.mark.parametrize("kind, d, value", [("hole", 30, "k6"), ("shaft", 30, "H7"), ("hole", 30, "Z7"), ("hole", 30, "H12"), ("hole", 600, "H7"), ("hole", 30, "+0.1/+0.1"),
                                            ("hole", 3, "±5"), ("hole", 30, "m"), ("hole", 30, "K9"), ("hole", 30, "")])
def test_impossible_sizes_are_refused(kind, d, value):
    with pytest.raises(ValueError):
        size_limits(kind, d, value)


def test_texts():
    assert deviations(0.03, 0, "mm", 3) == "+0.030/0" and deviations(0.1, -0.1) == "±0.1" and deviations(0.1, -0.05) == "+0.10/-0.05"
    assert deviations(0.0254, -0.0254, "in") == "±.0010"
    assert parse_id("hole:z:9@12,-4.5") == ("hole", 2, (9.0,), (12.0, -4.5)) and parse_id("face:y:-20:-") == ("face", 1, (-20.0,), "-")
    for bad in ("hole:9", "hole:w:9", "face:x:3", "length:x:3", "shaft:x:9@1,2", "", None, 7):
        with pytest.raises(ValueError):
            parse_id(bad)


@pytest.mark.parametrize("entry, why", [
    (dict(type="size", value="H7"), "not the name"), (dict(feature="face:x:0:-", type="size", value="H7"), "no size"), (dict(feature="hole:z:9", type="geometric", symbol="flatness", value=0.1), "cannot stand"),
    (dict(feature="hole:z:9", type="geometric", symbol="position", value=0.1), "datum"), (dict(feature="face:x:0:-", type="geometric", symbol="flatness", value=0.1, datums=["A"]), "0 datum"),
    (dict(feature="hole:z:9", type="geometric", symbol="position", value="0.1", datums=["A"]), "width"), (dict(feature="hole:z:9", type="roughness", value=1.7), "one of"),
    (dict(feature="length:x:0:9", type="roughness", value=1.6), "surface"), (dict(feature="hole:z:9", type="thread", value="6H"), "type must"), (dict(feature="hole:z:9", type="size", value="H7", note="x"), "unknown key")])
def test_entries_are_checked(entry, why):
    with pytest.raises(ValueError, match=why):
        check_entry(entry)
    with pytest.raises(ValueError, match="parts.P001.tolerances"):
        Options.from_dict({"parts": {"P001": {"tolerances": [entry]}}})


def drawn(shape, *entries, **opts):
    sheet, plan, o = S.draw(shape, parts={"P001": {"tolerances": list(entries)}}, **opts)
    return sheet, o, [f for f in check_sheet(sheet, o) if f["rule"].startswith(("tolerance", "position")) or f["level"] == "error"]


@pytest.fixture(scope="module")
def seat():
    """A shaft with everything on the seat that is datum A, a run-out next to it, and a length."""
    return drawn(S.shaft(), dict(feature="shaft:x:20", type="size", value="k6"), dict(feature="shaft:x:20", type="geometric", symbol="cylindricity", value=0.01),
                 dict(feature="shaft:x:20", type="roughness", value=0.8), dict(feature="shaft:x:30", type="geometric", symbol="runout", value=0.02, datums=["A"]))


def test_a_seat_carries_all_that_was_accepted(seat):
    sheet, _, bad = seat
    text = S.words(sheet, "dim")
    assert not bad
    assert any("Ø20 k6 (+0.015/+0.002)" in t for t in text) and "│⌭│0.01│" in text and "√Ra 0.8" in text and any("│↗│0.02│A│" in t for t in text)
    assert any("GENERAL TOLERANCES: NOT YET ASSIGNED" in t for t in S.words(sheet))
    assert all(q["printed"] for q in sheet.meta["tolerances"])


def test_what_nobody_accepted_is_an_error(seat):
    sheet, o, _ = copy.deepcopy(seat)
    rules = lambda: {f["rule"] for f in check_sheet(sheet, o)}
    assert "tolerance-not-approved" not in rules()
    for t in ("Ø12 H7 (+0.018/0)", "25 ±0.1", "│⌖│Ø0.1│A│", "√Ra 1.6", "30 +0.1/0", "│40│"):
        sheet.add(Text(60, 60, t, role="dim"))
        assert "tolerance-not-approved" in rules(), t
        sheet.prims.pop()


def test_accepted_but_impossible_is_an_error():
    _, _, bad = drawn(S.shaft(), dict(feature="shaft:x:21", type="size", value="k6"), dict(feature="shaft:x:30", type="geometric", symbol="runout", value=0.02, datums=["D"]))
    assert {f["rule"] for f in bad} == {"tolerance-missing", "tolerance-datum"} and any("no such feature" in f["message"] for f in bad)


def test_sizes_that_lead_to_a_toleranced_position_stand_in_a_box():
    hole = dict(feature="hole:z:6.6", type="geometric", symbol="position", value=0.3, datums=["A", "B", "C"])
    sheet, o, bad = drawn(S.plate(), hole)
    boxed = sorted(d["value"] for d in sheet.dims if d["text"].startswith("│"))
    assert not bad and len(boxed) >= 2 and all(v in (12, 36, 48, 76, 88) for v in boxed), boxed
    assert not any("│100│" in t or "│60│" in t for t in S.words(sheet, "dim"))                # the outline keeps its tolerance
    free = S.draw(S.plate())[0]
    assert not any("│" in t for t in S.words(free, "dim"))
    to_hole = next(d["span"] for d in sheet.dims if d["text"].startswith("│") and d["axis"] == "x")
    _, _, bad = drawn(S.plate(), hole, dict(feature=f"length:x:{to_hole[0]:g}:{to_hole[1]:g}", type="size", value="±0.1"))
    assert {f["rule"] for f in bad} == {"tolerance-exact"}


def test_a_size_from_an_edge_that_is_no_datum_of_the_position_keeps_its_tolerance():
    hole = dict(feature="hole:z:6.6", type="geometric", symbol="position", value=0.3, datums=["A", "B"])
    sheet, _, bad = drawn(S.plate(), hole)
    across = {ax: [d["text"] for d in sheet.dims if d.get("span") and d["axis"] == ax and 0.0 in d["span"] and d["value"] in (12, 48, 88)] for ax in "xy"}
    assert across["y"] and all("│" in t for t in across["y"]) and across["x"] and not any("│" in t for t in across["x"]), across       # C is the edge at x = 0
    assert [f["rule"] for f in bad] == ["position-datum"] and bad[0]["level"] == "warning"
    plan = sheet.meta["plan"]
    f = next(f for f in sheet.meta["features"] if f.get("id") == hole["feature"])
    assert effect(hole, f, {}, plan).endswith("along x, so the distance from an edge stays under the general tolerance there. Datum C would hold it.")
    assert effect(hole | dict(datums=["A", "B", "C"]), f, {}, plan) == ""
    assert "along y" in effect(hole | dict(datums=["B"]), f, {}, dict(datums={}, round_datums={"B": dict(diameter=9, axis="y")}))         # the axis of a bore holds two ways


def test_a_shoulder_inside_a_bore_can_carry_a_tolerance():
    """The counterbore in front of the shoulder is no hole in it."""
    ring = S.cut(S.cyl(80, 60, (0, 60, 0)), S.cyl(30, 60, (0, 60, 0)), S.cyl(50, 20, (0, 60, 40)))
    block = S.fuse(ring, S.cut(S.box(90, 20, 60, (-45, 0, 0)), S.cyl(80, 60, (0, 60, 0))))
    sheet, _, bad = drawn(block, dict(feature="face:z:40:+", type="geometric", symbol="runout", value=0.03, datums=["B"]))
    assert not bad and "│↗│0.03│B│" in S.words(sheet, "dim")
    v = SimpleNamespace(s=2.0, proj=SimpleNamespace(hatches=[("", shapely.box(0, 0, 10, 10))]))
    through, past = (1.0, -9, 10, 0, None, 30, 10, 0, 39), (2.0, 30, 40, 0, None, 30, 10, 0, 30)
    assert View._through_air(v, [through, past]) == [(26.0, *through[1:]), past]              # the way through the cut material costs more


def test_a_pitch_circle_stands_in_a_box():
    sheet, _, bad = drawn(S.hub(), dict(feature="hole:x:13", type="geometric", symbol="position", value=0.3, datums=["A"]))
    assert not bad and any("EQ SP ON │Ø108│ PCD" in t for t in S.words(sheet, "dim")), S.words(sheet, "dim")


def test_title_block_names_the_general_tolerance():
    assert any("TOLERANCES: ISO 2768-m" in t for t in S.words(S.draw(S.shaft(), general_tolerance="m")[0]))
    assert any("TOLERANCES: HOUSE RULE 7" in t for t in S.words(S.draw(S.shaft(), general_tolerance="House rule 7")[0]))
    assert any("TOLERANCES: NOT YET ASSIGNED" in t for t in S.words(S.draw(S.shaft())[0]))


def test_tolerances_in_inches():
    sheet, _, bad = drawn(S.shaft(), dict(feature="shaft:x:20", type="size", value="h7"), dict(feature="shaft:x:30", type="geometric", symbol="runout", value=0.0254, datums=["A"]), units="in", decimals=3)
    assert not bad and any("h7 (0/-.0008)" in t for t in S.words(sheet, "dim")) and any(".0010" in t for t in S.words(sheet, "dim"))


def test_many_holes_in_a_table():
    """A position tolerance on holes that stand in a table is not lost without a word."""
    s = S.box(160, 90, 10)
    for i in range(6):
        for j in range(2 + i % 3):
            s = S.cut(s, S.cyl(5, 10, (14 + 23 * i + 3 * j, 12 + 21 * j + 2 * i, 0)))
    sheet, _, bad = drawn(s, dict(feature="hole:z:5", type="geometric", symbol="position", value=0.2, datums=["A"]))
    assert sheet.meta["tolerances"][0]["printed"] and not bad or any(f["rule"] == "tolerance-missing" for f in bad)
