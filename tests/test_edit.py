"""Changes that a person makes to a finished set by hand (edit.py): what may be changed, what the sheet says then, and what lasts."""
import json
import math
import shutil
import subprocess
import sys

import pytest

import solids as S
from conftest import ROOT
from mechdraw import edit, marks
from mechdraw.backends import to_svg
from mechdraw.canvas import Text, shift
from mechdraw.pipeline import UNFINISHED, rewrite
from mechdraw.qa import check_sheet
from mechdraw.standards import Options


class Set:
    def __init__(self, run):
        self.dir, self.man = run.dir, run.man
        self.base, self.opts = edit.base(run.dir), Options.from_dict(run.man["options"])
        self.sheets = edit.keyed(self.base.sheets)

    def on(self, key, changes=None, added=(), opts=None):
        change = edit.check(dict(changes=changes or {}, added=[dict(a, id=f"new:{i}") for i, a in enumerate(added, 1)]))
        return edit.apply(self.sheets[key], change, opts or self.opts)

    def rules(self, sh):
        out = {}
        for f in check_sheet(sh, self.opts):
            out[f["rule"]] = out.get(f["rule"], "") + f["message"] + ". "
        return out


@pytest.fixture(scope="module")
def mm(bearing):
    return Set(bearing)


@pytest.fixture(scope="module")
def inch(bracket):
    return Set(bracket)


def item(sh, i):
    return next(q for q in sh.items if q["id"] == i)


def words(sh, i):
    return [p.s for p in sh.prims if p.of == i and isinstance(p, Text)]


def first(sh, kind, view=None):
    return next(i for i in sh.items if i["kind"] == kind and (view is None or i["view"] == view))


@pytest.mark.parametrize("which", ["mm", "inch"])
def test_the_stored_sheets_are_the_drawn_ones(which, request):
    s = request.getfixturevalue(which)
    for row, sh in zip(s.man["sheets"], s.base.sheets):
        assert to_svg(sh) == (s.dir / row["files"]["svg"]).read_text(encoding="utf-8")
        at, by = {v["name"]: v["origin"] for v in sh.views}, {}
        assert len({i["id"] for i in sh.items}) == len(sh.items)
        for p in sh.prims:
            by.setdefault(p.of, []).append(p)
        for i in sh.items:                               # a mark that is made again from its numbers is the same mark
            if i["kind"] in marks.DRAW:
                m = [shift(p, *(at[i["view"]] if i["view"] else (0, 0))) for p in marks.DRAW[i["kind"]](i["q"]).prims]
                assert to_svg(edit.dataclasses.replace(sh, prims=m)) == to_svg(edit.dataclasses.replace(sh, prims=by[i["id"]])), i["id"]
        new = edit.apply(sh, dict(changes={v["name"]: dict(move=[0, 0]) for v in sh.views}), s.opts)
        assert check_sheet(new, s.opts) == check_sheet(sh, s.opts) and sorted(to_svg(new).split("\n")) == sorted(to_svg(sh).split("\n"))


def test_a_moved_size_keeps_its_places_on_the_part(mm):
    i = "front/dim:x:-50:50"
    old, new = mm.sheets["P001"], mm.on("P001", {i: dict(move=[4, -9])})
    q, r = item(old, i)["q"], item(new, i)["q"]
    assert (r["a"], r["b"], r["fa"], r["t"]) == (q["a"], q["b"], q["fa"], q["t"]) and r["y"] == pytest.approx(q["y"] - 9) and r["c"] == pytest.approx(q["c"] + 4)
    assert new.meta["hand"]["moved"] == 1 and sorted(d["text"] for d in new.dims) == sorted(d["text"] for d in old.dims)
    assert "dimension-missing" not in mm.rules(new)


def test_the_number_is_not_for_typing(mm, inch):
    i, j = "front/dim:x:-50:50", first(inch.sheets["P001"], "linear")["id"]
    with pytest.raises(ValueError):
        edit.check_change("linear", {"t": "101"})
    new = mm.on("P001", {i: dict(before="2X", after="TYP", tol="+0.1/-0.05")})
    assert words(new, i) == ["2X 100 +0.10/-0.05 TYP"] and "tolerance-not-approved" not in mm.rules(new)      # the person has typed it
    assert words(mm.on("P001", {i: dict(tol="H7")}), i) == ["100 H7 (+0.035/0)"]
    assert words(mm.on("P001", {i: dict(ref=True)}), i) == ["(100)"] and words(mm.on("assembly", {"front/dim:x:-90:90": dict(ref=False)}), "front/dim:x:-90:90") == ["180"]
    t = words(inch.sheets["P001"], j)[0]
    assert words(inch.on("P001", {j: dict(tol="±.005")}), j) == [f"{t} ±.005"] and words(inch.on("P001", {j: dict(tol="±0.0005")}), j) == [f"{t} ±.0005"]
    for bad in ("abc", "±0", "±900"):
        new = mm.on("P001", {i: dict(tol=bad)})
        assert words(new, i) == ["100"] and new.meta["hand"]["lost"][0][0] == i and "edit-lost" in mm.rules(new)


def test_what_is_taken_off_is_told(mm):
    new = mm.on("P001", {"front/dim:x:-50:50": dict(gone=True)})
    r = mm.rules(new)
    assert "100" in r["taken-off"] and "dimension-missing" in r and not words(new, "front/dim:x:-50:50")
    new = mm.on("P003", {"front/dim:Ø:-15:15": dict(gone=True)})          # datum A stands on this size, so it goes too
    assert "A" not in new.datums and "datums" in mm.rules(new)
    note = next(i for i in mm.sheets["P001"].items if i["kind"] == "note" and "R10" in i["q"]["lines"][0])
    assert "R10" in mm.rules(mm.on("P001", {note["id"]: dict(gone=True)}))["taken-off"]


def test_a_note_in_other_words(mm):
    i = next(i["id"] for i in mm.sheets["P001"].items if i["kind"] == "note" and "Ø15" in " ".join(i["q"]["lines"]))
    r = mm.rules(mm.on("P001", {i: dict(lines=["4X Ø9 THRU", "⌴ Ø15 ↧9", "FROM THIS SIDE"])}))
    assert "reworded" not in r
    r = mm.rules(mm.on("P001", {i: dict(lines=["4X Ø9 THRU"])}))
    assert "15" in r["reworded"]
    assert edit.apply(mm.sheets["P001"], dict(changes={i: dict(lines=["漢"])}), mm.opts).meta["hand"]["lost"]


def test_sizes_that_are_added_are_measured(mm, inch):
    new = mm.on("P001", added=[
        dict(kind="linear", view="front", dir="h", p=[-50, 26], r=[78, 48], off=40, c=0), dict(kind="linear", view="front", dir="v", p=[-50, 26], r=[78, 48], off=5, c=0, before="2X"),
        dict(kind="aligned", view="front", p=[-78, -48], r=[-50, -26], off=8, c=0), dict(kind="round", view="front", at=[50, 26], radius=3.4, **{"as": "dia"}, g=[-18, -14], tol="H7"),
        dict(kind="round", view="front", at=[80, 50], radius=10, **{"as": "rad"}, g=[20, 20]), dict(kind="axis", view="front", p=[-78, 48], r=[78, 48]), dict(kind="cross", view="front", at=[50, 26], radius=3.4),
        dict(kind="note", view="front", at=[0, 0], g=[12, 10], lines=["MASK"]), dict(kind="note", view="front", at=[90, 10], g=[12, 10], lines=["EDGE"]), dict(kind="text", view="", at=[250, 60], lines=["ONE", "TWO"])])
    assert not new.meta["hand"]["lost"] and new.meta["hand"]["added"] == 10
    assert [" ".join(words(new, f"new:{k}")) for k in range(1, 6)] == ["128", "2X 22", f"{math.hypot(28, 22):.2f}".rstrip("0"), "Ø6.8 H7 (+0.015/0)", "R10"]
    assert (item(new, "new:8")["q"]["lead"], item(new, "new:9")["q"]["lead"]) == ("surface", "note")       # a dot on a face, an arrow on an edge
    q = item(new, "new:1")["q"]
    assert q["y"] == pytest.approx(26 + 40) and "tolerance-not-approved" not in mm.rules(new)
    a = next(l for l in edit.places(mm.sheets["P003"], "front")[2] if l[0] != l[2] and l[1] != l[3])
    b = next(l for l in edit.places(mm.sheets["P003"], "front")[2] if l[1] == l[3])
    assert words(mm.on("P003", added=[dict(kind="angle", view="front", lines=[list(a), list(b)], c=[12, 3])]), "new:1")[0] in ("45°", "135°")
    pts = [p for p in edit.places(inch.sheets["P001"], "front")[0] if p[2] == "corner"]
    p, r = min(pts), max(pts)
    assert words(inch.on("P001", added=[dict(kind="linear", view="front", dir="h", p=p[:2], r=r[:2], off=-30, c=0)]), "new:1") == [f"{(r[0] - p[0]) / 25.4:.3f}".lstrip("0")]


def test_a_size_starts_from_the_part_only(mm):
    line = dict(kind="linear", dir="h", p=[1, 2], r=[3, 4], off=5, c=0)
    for key, view in (("P001", "front"), ("P001", "iso"), ("assembly", "front"), ("P001", "bottom")):
        new = mm.on(key, added=[dict(line, view=view)])
        assert len(new.meta["hand"]["lost"]) == 1 and len(new.items) == len(mm.sheets[key].items) and "edit-lost" in mm.rules(new)


@pytest.mark.parametrize("bad", [
    [], {"x": 1}, {"changes": []}, {"changes": {"a": 1}}, {"added": [{"kind": "line"}]}, {"added": [{"kind": "text", "id": "1", "view": "", "at": [0, 0], "lines": ["A"]}]},
    {"added": [{"kind": "text", "id": "new:1", "view": "", "at": [0, math.nan], "lines": ["A"]}]}, {"added": [{"kind": "text", "id": "new:1", "view": "", "at": [0, 0], "lines": [" "]}]},
    {"added": [{"kind": "linear", "id": "new:1", "view": "front", "dir": "x", "p": [0, 0], "r": [1, 1], "off": 1, "c": 0}]},
    {"added": [{"kind": "linear", "id": "new:1", "view": "front", "dir": "h", "p": [0, 0], "r": [1, 1], "off": 1, "c": 0, "value": 7}]}])
def test_changes_that_make_no_sense_are_refused(bad):
    with pytest.raises(ValueError):
        edit.check(bad)


def test_views_stay_in_line(mm):
    old, at = mm.sheets["P002"], lambda sh: {v["name"]: v["origin"] for v in sh.views}
    new = mm.on("P002", {"front": dict(move=[4, 6]), "top": dict(move=[30, -5]), "iso": dict(gone=True)})
    a, b = at(old), at(new)
    assert b["front"] == pytest.approx((a["front"][0] + 4, a["front"][1] + 6)) and b["top"] == pytest.approx((a["top"][0] + 4, a["top"][1] + 1)) and "iso" not in b
    assert not {"view-alignment", "projection"} & set(mm.rules(new)) and len(new.dims) == len(old.dims)
    with pytest.raises(ValueError):
        mm.on("P002", {"front": dict(gone=True)})
    assert "inside-frame" in mm.rules(mm.on("P002", {"front": dict(move=[0, 90])}))


def test_the_checker_sees_what_only_a_hand_can_do(mm):
    i, q = "front/dim:x:-50:50", item(mm.sheets["P001"], "front/dim:x:-50:50")["q"]
    assert "0.0 mm" in mm.rules(mm.on("P001", {i: dict(move=[0, -60 - q["y"]])}))["dimension-on-outline"]          # the edge of the plate is at -60
    b, size = item(mm.sheets["assembly"], "front/balloon:2")["q"], item(mm.sheets["assembly"], "front/dim:y:-63:63")["q"]
    y = (size["a"] + size["b"]) / 2 + 15
    assert "balloon 2" in mm.rules(mm.on("assembly", {"front/balloon:2": dict(move=[size["y"] - 3 - b["g"][0], y - b["g"][1]])}))["text-on-line"]
    d, q = item(mm.sheets["P001"], "front/datum:B")["q"], item(mm.sheets["P001"], i)["q"]
    assert "text-on-line" not in mm.rules(mm.sheets["P001"])
    assert "'B'" in mm.rules(mm.on("P001", {"front/datum:B": dict(move=[-d["p"][0] + 20, q["y"] - d["p"][1] + d["stem"] + 5])}))["text-on-line"]
    new = mm.on("P001", added=[dict(kind="text", view="", at=[mm.sheets["P001"].frame[2] - 60, 20], lines=["OVER THE TITLE BLOCK"])])
    assert "a text" in mm.rules(new)["block-overlap"]


@pytest.mark.parametrize("g", [(18, 14), (-18, 14), (18, -14), (-18, -14)])
def test_the_text_of_an_added_diameter_stands_outward(mm, g):
    new = mm.on("P001", added=[dict(kind="round", view="front", at=[50, 26], radius=3.4, **{"as": "dia"}, g=list(g))])
    q = item(new, "new:1")["q"]
    t = next(p for p in new.prims if p.of == "new:1" and isinstance(p, Text))
    assert (q["g"][0] - q["tip"][0]) * g[0] > 0 and q["sh"] * g[0] > 0 and t.anchor == ("start" if g[0] > 0 else "end")


def test_a_hole_table_stays_what_it_says():
    body = S.box(160, 90, 10)
    for i in range(6):
        for j in range(2 + i % 3):
            body = S.cut(body, S.cyl(5, 10, (14 + 23 * i + 3 * j, 12 + 21 * j + 2 * i, 0)))
    sh, _, opts = S.draw(body)
    tag = first(sh, "tag")
    new = edit.apply(sh, dict(changes={tag["id"]: dict(move=[2, 9])}), opts)
    bag = lambda s: sorted((d["axis"], d["value"], d["text"]) for d in s.dims)
    assert sum(d["kind"] == "table" for d in sh.dims) > 30 and bag(new) == bag(sh)
    assert item(new, tag["id"])["q"]["lead"] and not {"dimension-missing", "taken-off"} & {f["rule"] for f in check_sheet(new, opts)}


def test_notes_and_revisions(mm):
    old = mm.sheets["P001"]
    n = item(old, "notes")["q"]
    new = mm.on("P001", {"notes": dict(lines=n["lines"] + ["PRESSURE TEST AT 2 BAR"]), "revisions": dict(rows=[["A", "INITIAL RELEASE", "2026-01-05", "T"], ["B", "HOLE MOVED", "2026-02-01", "T"]])})
    foot = lambda sh: min(p.y for p in sh.prims if p.of == "notes")
    assert any("PRESSURE TEST" in w for w in words(new, "notes")) and foot(new) == pytest.approx(foot(old)) and "inside-frame" not in mm.rules(new)
    assert "HOLE MOVED" in words(new, "revisions") and "B" in words(new, "title") and "B" not in words(old, "title")


# ------------------------------------------------------------ writing the set
@pytest.fixture
def copy(bearing, tmp_path):
    shutil.copytree(bearing.dir, tmp_path / "set")
    return tmp_path / "set"


def stamps(d):
    return {f.relative_to(d).as_posix(): f.stat().st_mtime_ns for f in d.rglob("*.*") if f.parent.name in ("svg", "dxf", "pdf", "png")}


def test_only_the_changed_sheet_is_written_again(copy, bearing):
    before = stamps(copy)
    m = rewrite(copy, bearing.man["options"], dict(version=1, sheets={"P001": dict(changes={"front/dim:x:-50:50": dict(before="2X", move=[0, -9])})}))
    row = next(s for s in m["sheets"] if s["part"] == "P001")
    assert {f for f, t in stamps(copy).items() if t != before.get(f)} == set(row["files"].values()) and row["by_hand"] == {"moved": 1, "reworded": 1}
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(copy / m["set_pdf"])
    assert "2X 100" in pdf[row["page"] - 1].get_textpage().get_text_range() and "2X 100" in (copy / row["files"]["dxf"]).read_text(encoding="utf-8", errors="replace")
    saved = edit.load(copy)["sheets"]["P001"]["changes"]["front/dim:x:-50:50"]
    assert saved["from"] and "Changed by hand" in (copy / "qa_report.md").read_text(encoding="utf-8")
    again = rewrite(copy, m["options"], dict(version=1, sheets={}))               # all taken back
    assert not (copy / edit.FILE).exists() and (copy / row["files"]["svg"]).read_text(encoding="utf-8") == (bearing.dir / row["files"]["svg"]).read_text(encoding="utf-8")
    assert again["qa"] == bearing.man["qa"] and not (copy / UNFINISHED).exists()


def test_a_new_title_reaches_every_sheet(copy, bearing):
    o = json.loads(json.dumps(bearing.man["options"]))
    o["checked_by"], o["parts"]["P001"] = "B. OTHER", dict(name="Foot plate", material="STEEL S235")
    old = next(s for s in bearing.man["sheets"] if s["part"] == "P001")["files"]["svg"]
    m = rewrite(copy, o)
    assert [s["kind"] for s in m["sheets"]] == [s["kind"] for s in bearing.man["sheets"]] and not (copy / old).exists()      # it has a new file name
    for s in m["sheets"]:
        assert "B. OTHER" in (copy / s["files"]["svg"]).read_text(encoding="utf-8")
    exploded = next(s for s in m["sheets"] if s["kind"] == "exploded")
    svg = (copy / exploded["files"]["svg"]).read_text(encoding="utf-8")
    assert "FOOT PLATE" in svg and "STEEL S235" in svg and "exploded" in edit.keyed(edit.base(copy).sheets)
    plate = next(s for s in m["sheets"] if s["part"] == "P001")
    assert plate["title"] == "FOOT PLATE" and not any(f["rule"] == "material" and f["page"] == plate["page"] for f in m["qa"])
    with pytest.raises(ValueError, match="units"):
        rewrite(copy, o | dict(units="in"))


def test_a_set_that_was_interrupted_is_written_whole(copy, bearing):
    before = stamps(copy)
    (copy / UNFINISHED).touch()
    rewrite(copy, bearing.man["options"])
    assert all(t != before[f] for f, t in stamps(copy).items()) and not (copy / UNFINISHED).exists()


def test_changes_outlive_a_new_drawing_of_the_sheet(copy, bearing, tmp_path):
    """The generator puts this size somewhere else when the views change. What the person has moved keeps its distance from the part."""
    i, o = "front/dim:x:-50:50", json.loads(json.dumps(bearing.man["options"]))
    rewrite(copy, o, dict(version=1, sheets={"P001": dict(changes={i: dict(move=[0, 10]), "right/label:SECTION D-D": dict(move=[0, 3])})}))
    now = lambda: item(edit.apply(edit.keyed(edit.base(copy).sheets)["P001"], edit.load(copy)["sheets"]["P001"], Options.from_dict(o)), i)["q"]
    was, others = now()["y"], {s["part"]: (copy / s["files"]["svg"]).read_text(encoding="utf-8") for s in bearing.man["sheets"] if s["part"] not in (None, "P001")}
    o["parts"]["P001"] = dict(plan=dict(views=["top", "right"], section=False))
    (tmp_path / "o.json").write_text(json.dumps(o))
    cmd = [sys.executable, "-m", "mechdraw", "draw", str(ROOT / "examples" / "bearing_unit.step"), "-o", str(copy), "-c", str(tmp_path / "o.json"), "--only", "P001", "--keep"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=200)
    m = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    row = next(s for s in m["sheets"] if s["part"] == "P001")
    assert len(m["sheets"]) == len(bearing.man["sheets"]) and "top" in row["views"], r.stderr
    assert now()["y"] == pytest.approx(was, abs=1e-4) and row["by_hand"] == {"moved": 1, "lost": 1}
    assert r.returncode == 1 and "edit-lost" in r.stdout and "SECTION D-D" in r.stdout                             # the section is gone, and that is told
    assert all((copy / s["files"]["svg"]).read_text(encoding="utf-8") == others[s["part"]] for s in m["sheets"] if s["part"] in others)


def test_the_command_line(copy, tmp_path):
    run = lambda *a: subprocess.run([sys.executable, "-m", "mechdraw", *a], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=100)
    example = (ROOT / "docs" / "EDITING.md").read_text(encoding="utf-8").split("```json\n")[1].split("```")[0]
    (tmp_path / "e.json").write_text(example, encoding="utf-8")
    r = run("edit", str(copy), "--changes", str(tmp_path / "e.json"))
    assert r.returncode == 0 and "0 errors" in r.stdout, r.stdout + r.stderr
    r = run("edit", str(copy))
    assert "P001: 2 changed, 1 added" in r.stdout and '"before": "2X"' in r.stdout and "P003: 1 changed, 0 added" in r.stdout
    (tmp_path / "e.json").write_text(json.dumps(dict(version=1, sheets={"P001": dict(changes=[])})))
    r = run("edit", str(copy), "--changes", str(tmp_path / "e.json"))
    assert r.returncode == 2 and "error:" in r.stderr and "Traceback" not in r.stderr
    (copy / edit.STORE).unlink()
    r = run("edit", str(copy), "--changes", str(tmp_path / "e.json"))
    assert r.returncode == 2 and "Draw it again" in r.stderr
    assert run("edit", str(tmp_path), "--changes", str(tmp_path / "e.json")).returncode == 2
