"""Whole drawing sets, made from the two example assemblies through the command line."""
import io
import json
import re
import subprocess
import sys
import zipfile
from collections import Counter
from xml.etree import ElementTree

import ezdxf
import pypdfium2 as pdfium
import pytest
from PIL import Image

from conftest import ROOT

from mechdraw.review import look
from mechdraw.standards import SHEETS


def pdf_text(path):
    doc = pdfium.PdfDocument(path)
    return [p.get_textpage().get_text_range() for p in doc]


def test_set_is_complete_and_clean(bearing):
    m = bearing.man
    assert m["summary"]["errors"] == 0 and m["summary"]["sheets"] == 6
    assert [s["kind"] for s in m["sheets"]] == ["assembly", "exploded"] + ["part"] * 4
    made = {p["id"] for p in m["parts"] if p["kind"] == "make"}
    assert {s["part"] for s in m["sheets"] if s["part"]} == made
    assert "0 errors" in bearing.log


def test_parts_are_sorted_into_made_and_bought(bearing):
    kind = {p["name"]: (p["kind"], p["qty"]) for p in bearing.man["parts"]}
    assert kind["HOUSING"] == ("make", 1) and kind["END COVER"][0] == "make"
    assert any("BEARING" in n and k == "buy" for n, (k, _) in kind.items())
    assert any("SCREW" in n and k == "buy" and q > 1 for n, (k, q) in kind.items())
    assert sum(q for _, q in kind.values()) == bearing.man["summary"]["instances"]


def test_datums_sit_on_the_surfaces_that_mate(bearing):
    plan = {s["title"]: s["plan"] for s in bearing.man["sheets"] if s["plan"]}
    assert plan["SHAFT"]["axis_datum"] == 30 and "BEARING" in plan["SHAFT"]["mates"]["30"]
    assert plan["END COVER"]["axis_datum"] == 61.8                                  # the spigot in the housing, not the larger flange
    assert plan["HOUSING"]["round_datums"]["B"]["diameter"] == 62
    assert all(s["datums"] for s in bearing.man["sheets"] if s["kind"] == "part")


def test_every_item_has_one_row_and_a_balloon(bearing):
    text = pdf_text(bearing.dir / bearing.man["set_pdf"])[1]
    for p in bearing.man["parts"]:
        assert p["name"].split()[0] in text
    assert not [f for f in bearing.man["qa"] if f["rule"] in ("balloons", "parts-list")]


def test_pages_have_the_chosen_size_and_running_numbers(bearing, bracket):
    for s in (bearing, bracket):
        doc = pdfium.PdfDocument(s.dir / s.man["set_pdf"])
        assert len(doc) == len(s.man["sheets"])
        for i, (page, row) in enumerate(zip(doc, s.man["sheets"]), 1):
            assert [round(v / 72 * 25.4) for v in page.get_size()] == [round(v) for v in SHEETS[row["size"]]]
            assert f"{i} OF {len(doc)}" in page.get_textpage().get_text_range()


def test_title_block_carries_the_options(bearing):
    text = pdf_text(bearing.dir / bearing.man["set_pdf"])
    assert all("EXAMPLE WORKS" in t and "FIRST ANGLE" in t and "TOLERANCES: NOT YET ASSIGNED" in t for t in text)
    assert "FILL WITH GREASE" in text[0]


def test_every_file_opens(bearing):
    for row in bearing.man["sheets"]:
        f = {k: bearing.dir / v for k, v in row["files"].items()}
        doc = ezdxf.readfile(f["dxf"])
        assert not doc.audit().errors and len(doc.modelspace()) > 50
        assert ElementTree.parse(f["svg"]).getroot().tag.endswith("svg")
        assert Image.open(f["png"]).width > 1000 and f["pdf"].stat().st_size > 5000
    z = zipfile.ZipFile(bearing.dir / bearing.man["zip"])
    ext = Counter(n.rsplit(".", 1)[-1] for n in z.namelist())
    assert z.testzip() is None and ext["pdf"] == 7 and ext["dxf"] == ext["svg"] == 6


def test_dxf_is_true_size_in_millimetres_with_layers(bearing):
    row = next(s for s in bearing.man["sheets"] if s["title"] == "BASE PLATE")
    doc = ezdxf.readfile(bearing.dir / row["files"]["dxf"])
    names = {e.dxf.layer for e in doc.modelspace()}
    assert {"VISIBLE", "DIM", "CENTER"} <= names and doc.header["$INSUNITS"] == 4


def test_us_set_uses_inches_and_third_angle(bracket):
    text = pdf_text(bracket.dir / bracket.man["set_pdf"])
    assert all("INCHES" in t and "THIRD ANGLE" in t for t in text)
    assert re.search(r"(?<!\d)\.\d{3}\b", text[2])                                # .354, not 0.354
    assert bracket.man["summary"]["errors"] == 0


def test_look_crops_a_zone_for_review(bearing, tmp_path):
    whole, zone = look(bearing.dir, 3, target=tmp_path / "a.png"), look(bearing.dir, 3, "B2-C4", tmp_path / "b.png")
    a, b = Image.open(whole), Image.open(zone)
    assert abs(a.width - 1800) < 5 and abs(b.width - 1800) < 40 and b.height < b.width
    for bad in ((99, ""), (3, "Z9")):
        with pytest.raises(ValueError):
            look(bearing.dir, *bad)


def test_report_and_exit_codes(bearing, tmp_path):
    run = lambda *a: subprocess.run([sys.executable, "-m", "mechdraw", *a], cwd=ROOT, capture_output=True, encoding="utf-8")
    ok = run("check", str(bearing.dir))
    assert ok.returncode == 0 and "0 errors" in ok.stdout
    (tmp_path / "bad.step").write_text("nothing")
    bad = run("draw", str(tmp_path / "bad.step"), "-o", str(tmp_path / "o"))
    assert bad.returncode == 2 and bad.stderr.strip().splitlines()[-1].startswith("error: ")
    man = json.loads((bearing.dir / "manifest.json").read_text(encoding="utf-8"))
    man["summary"]["errors"] = 1
    (tmp_path / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    (tmp_path / "qa_report.md").write_text("one error", encoding="utf-8")
    assert run("check", str(tmp_path)).returncode == 1


def test_pictures_are_not_blank(bearing):
    for row in bearing.man["sheets"]:
        im = Image.open(io.BytesIO((bearing.dir / row["files"]["png"]).read_bytes())).convert("L")
        dark = sum(im.histogram()[:100]) / (im.width * im.height)
        assert 0.005 < dark < 0.3
