"""The web interface, driven the way the browser drives it."""
import importlib
import io
import re
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from conftest import ROOT

STEP = ROOT / "examples" / "bracket_vise.step"


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("MECHDRAW_DATA", str(tmp_path_factory.mktemp("jobs")))
    mp.setenv("MECHDRAW_MAX_MB", "2")
    import mechdraw.web.app as app
    importlib.reload(app)                                 # settings are read when the module loads
    with TestClient(app.app) as c:
        yield c
    mp.undo()


def wait(web, jid, *states, limit=120):
    end = time.time() + limit
    while time.time() < end:
        j = web.get(f"/api/jobs/{jid}").json()
        if j["state"] in states:
            return j
        assert j["state"] != "failed", j["error"]
        time.sleep(0.15)
    raise AssertionError(f"still {j['state']} after {limit} s")


@pytest.fixture(scope="module")
def job(web):
    """An uploaded file, drawn once with chosen options."""
    r = web.post("/api/jobs", files={"file": ("My vise_v2.step", STEP.read_bytes())})
    assert r.status_code == 201
    j = wait(web, r.json()["id"], "ready")
    opts = {"sheet": "A4", "exploded_sheet": False, "formats": ["pdf", "dxf"], "parts": {"P002": {"material": "BRASS", "name": "Soft jaw"}}}
    assert web.post(f"/api/jobs/{j['id']}/draw", json=opts).status_code == 202
    assert web.post(f"/api/jobs/{j['id']}/draw", json=opts).status_code == 409        # not twice at the same time
    return wait(web, j["id"], "done")


def test_the_page_and_its_choices(web):
    page = web.get("/")
    assert page.status_code == 200 and "app.js" in page.text and "default-src 'self'" in page.headers["content-security-policy"]
    script = web.get("/app.js")
    assert page.headers["cache-control"] == script.headers["cache-control"] == "no-cache"                          # never a new page with old scripts
    assert web.get("/app.js", headers={"If-None-Match": script.headers["etag"]}).status_code == 304
    m = web.get("/api/meta").json()
    assert {"A4", "A3", "A2", "A1", "A0", "ANSI B"} <= set(m["sheets"]) and len(m["examples"]) == 2 and m["max_mb"] == 2


def test_upload_lists_the_parts(web, job):
    assert job["name"] == "My vise v2" and job["file"] == "My vise_v2.step"
    assert [(p["id"], p["kind"]) for p in job["model"]["parts"]][:2] == [("P001", "make"), ("P002", "make")]
    m = web.get(f"/api/jobs/{job['id']}/model").json()
    assert len(m["parts"]) == 4 and len(m["instances"]) == 6 and all(p["v"] and p["t"] and p["e"] for p in m["parts"])


def test_options_reach_the_drawings(web, job):
    r = job["result"]
    assert r["summary"]["errors"] == 0 and [s["size"] for s in r["sheets"]] == ["A4"] * 3
    jaw = next(s for s in r["sheets"] if s["part"] == "P002")
    assert jaw["title"] == "SOFT JAW" and next(p for p in r["parts"] if p["id"] == "P002")["material"] == "BRASS"
    svg = web.get(f"/api/jobs/{job['id']}/files/{jaw['files']['svg']}")
    assert svg.status_code == 200 and "BRASS" in svg.text


def test_downloads(web, job):
    base = f"/api/jobs/{job['id']}/files/"
    pdf = web.get(base + job["result"]["set_pdf"], params={"download": True})
    assert pdf.content[:5] == b"%PDF-" and "attachment" in pdf.headers["content-disposition"]
    names = zipfile.ZipFile(io.BytesIO(web.get(base + job["result"]["zip"]).content)).namelist()
    assert sum(n.endswith(".dxf") for n in names) == 3 and not any(n.endswith(".svg") for n in names)


@pytest.mark.parametrize("path", ["../job.json", "..%2Fjob.json", "%2e%2e/input.step", "../../../../etc/passwd", "/etc/passwd", "nothing.pdf"])
def test_only_drawings_can_be_fetched(web, job, path):
    r = web.get(f"/api/jobs/{job['id']}/files/{path}")
    assert r.status_code == 404 and "root:" not in r.text


@pytest.mark.parametrize("name,data,code", [
    ("notes.txt", b"ISO-10303-21;", 415), ("part.sldasm", b"x", 415), ("fake.step", b"hello", 415), ("empty.step", b"", 422),
    ("big.step", b"ISO-10303-21;" + b" " * (2 << 20), 413)])
def test_wrong_files_are_refused_with_a_reason(web, name, data, code):
    r = web.post("/api/jobs", files={"file": (name, data)})
    assert r.status_code == code and len(r.json()["detail"]) > 10


def test_a_broken_step_file_fails_politely(web):
    jid = web.post("/api/jobs", files={"file": ("x.stp", b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n")}).json()["id"]
    end = time.time() + 60
    while (j := web.get(f"/api/jobs/{jid}").json())["state"] != "failed":
        assert time.time() < end
        time.sleep(0.15)
    assert "Traceback" not in j["error"] and "STEP" in j["error"]
    assert web.post(f"/api/jobs/{jid}/draw", json={}).status_code == 409


def test_bad_options_are_refused(web, job):
    for bad in ({"sheet": "A9"}, {"units": "ft"}, {"parts": 5}, [1], {"notes": "one"}, {"parts": {"P001": {"x": 1}}}):
        r = web.post(f"/api/jobs/{job['id']}/draw", json=bad)
        assert r.status_code == 422 and len(r.json()["detail"]) > 10
    assert web.get(f"/api/jobs/{job['id']}").json()["state"] == "done"                    # the finished set is still there


def test_unknown_jobs(web):
    for jid in ("A" * 16, "../../etc", "x"):
        assert web.get(f"/api/jobs/{jid}").status_code == 404
    assert web.post("/api/jobs", data={"example": "nope"}).status_code == 404


def test_stop_and_delete(web):
    jid = web.post("/api/jobs", data={"example": "bracket_vise"}).json()["id"]
    wait(web, jid, "ready")
    web.post(f"/api/jobs/{jid}/draw", json={})
    wait(web, jid, "drawing")
    j = web.post(f"/api/jobs/{jid}/cancel").json()
    assert j["state"] == "ready" and j["error"] == "Cancelled" and "result" not in j
    assert web.delete(f"/api/jobs/{jid}").status_code == 204 and web.get(f"/api/jobs/{jid}").status_code == 404


def test_a_sheet_is_changed_on_the_page(web, job):
    base, page = f"/api/jobs/{job['id']}", next(s["page"] for s in job["result"]["sheets"] if s["part"] == "P002")
    assert web.get(base).json()["editable"]
    o = web.get(f"{base}/sheets/{page}").json()
    size = next(i for i in o["state"]["items"] if i["kind"] == "linear")
    assert o["key"] == "P002" and size["may"] == ["move", "gone", "before", "after", "tol", "ref"] and "value" not in o and o["views"][0]["places"]["points"]
    t = web.post(f"{base}/sheets/{page}/try", json={"change": {"changes": {size["id"]: {"before": "2X"}}}, "options": {"company": "Other works"}}).json()
    assert f"2X {size['text']}" in next(i for i in t["items"] if i["id"] == size["id"])["svg"] and "Other works" in next(i for i in t["items"] if i["kind"] == "title")["svg"]
    svg = lambda j: web.get(f"{base}/files/{j['result']['sheets'][page - 1]['files']['svg']}").text
    assert "2X " + size["text"] not in svg(job)                                               # a try writes nothing
    for bad in ([], {"x": {}}, {"change": []}, {"options": {"units": "in"}}, {"options": {"parts": {"P002": []}}}, {"options": {"company": 5}}, {"options": {"parts": {"P002": {"plan": "x"}}}}, {"change": {"added": [{"kind": "line"}]}}):
        r = web.post(f"{base}/sheets/{page}/try", json=bad)
        assert r.status_code == 422 and len(r.json()["detail"]) > 10, bad
    assert web.get(f"{base}/sheets/99").status_code == 422 and web.post(f"{base}/edits", json={"sheets": {"P077": {}}}).status_code == 422

    r = web.post(f"{base}/edits", json={"sheets": {"P002": {"changes": {size["id"]: {"before": "2X"}}}}, "options": {"company": "Other works", "parts": {"P002": {"name": "Hard jaw"}}}})
    j = r.json()
    row = j["result"]["sheets"][page - 1]
    assert r.status_code == 200 and j["state"] == "done" and row["title"] == "HARD JAW" and row["by_hand"] == {"reworded": 1} and "2X " + size["text"] in svg(j)
    assert j["options"]["parts"]["P002"] == {"material": "BRASS", "name": "Hard jaw"} and j["options"]["company"] == "Other works"
    assert web.get(f"{base}/sheets/{page}").json()["change"]["changes"][size["id"]] == {"before": "2X"}

    # other views: only this sheet is drawn again, and the change is still on it
    assert web.post(f"{base}/sheets/1/plan", json={"plan": {"views": ["top"]}}).status_code == 422       # the assembly has no such plan
    assert web.post(f"{base}/sheets/{page}/plan", json={"plan": {"views": ["inside"]}}).status_code == 422
    assert web.post(f"{base}/sheets/{page}/plan", json={"plan": {"section": {"view": "top", "at": 9999}}}).status_code == 202
    before = svg(j)
    j = wait(web, job["id"], "done")
    assert "does not cut the part" in j["error"] and svg(j) == before and "plan" not in j["options"]["parts"]["P002"]         # the set is still the old one
    assert web.post(f"{base}/sheets/{page}/plan", json={"plan": {"section": False, "views": ["top", "right"]}}).status_code == 202
    j = wait(web, job["id"], "done")
    assert not j["error"] and j["options"]["parts"]["P002"]["plan"] == {"section": False, "views": ["top", "right"]} and j["result"]["sheets"][page - 1]["by_hand"] == {"reworded": 1}
    assert len(j["result"]["sheets"]) == 3 and "2X " + size["text"] in svg(j)

    # drawing the whole set again keeps the change as well
    assert web.post(f"{base}/draw", json=j["options"]).status_code == 202
    j = wait(web, job["id"], "done")
    assert j["result"]["sheets"][page - 1]["by_hand"] == {"reworded": 1} and "2X " + size["text"] in svg(j)

    # a set from before the editor has no stored sheets
    import mechdraw.web.app as app
    (app.DATA / job["id"] / "out" / "sheets.json.gz").unlink()
    assert not web.get(base).json()["editable"]
    r = web.get(f"{base}/sheets/{page}")
    assert r.status_code == 422 and "Draw it again" in r.json()["detail"]


# ------------------------------------------------------------- the CAD Viewer
def test_a_model_is_only_looked_at(web, tmp_path):
    from test_viewer import SIDES, block, stl
    data = stl(tmp_path / "x.stl", (block(10), SIDES), (block(3, (0, 0, 10)), SIDES)).read_bytes()
    assert web.post("/api/jobs", files={"file": ("Clamp.STL", data)}).status_code == 415                                  # a drawing needs a STEP file
    r = web.post("/api/jobs", data={"view": "true"}, files={"file": ("Clamp.STL", data)})
    assert r.status_code == 201 and r.json()["view"]
    j = wait(web, r.json()["id"], "ready")
    base = f"/api/jobs/{j['id']}"
    assert j["model"]["unique"] == 2 and j["model"]["drawable"] is False
    m = web.get(f"{base}/model").json()
    assert m["unit"] == "" and [p["name"] for p in m["parts"]] == ["BODY 1", "BODY 2"] and all(p["v"] and p["t"] and p["e"] for p in m["parts"])
    off = web.get(f"{base}/apart").json()["offsets"]
    assert off[0] == [0, 0, 0] and any(off[1]) and web.get(f"{base}/apart").json()["offsets"] == off
    no = web.post(f"{base}/draw", json={})
    assert no.status_code == 409 and "STEP" in no.json()["detail"] and web.get(base).json()["state"] == "ready"


def test_a_model_opens_while_a_set_is_drawn(web, monkeypatch):
    import asyncio
    import mechdraw.web.app as app
    monkeypatch.setattr(app, "SLOTS", asyncio.Semaphore(0))                   # somebody draws, and it takes forever
    wait(web, web.post("/api/jobs", data={"example": "bracket_vise", "view": "true"}).json()["id"], "ready", limit=60)


def test_a_step_file_from_the_viewer_can_be_drawn(web):
    jid = web.post("/api/jobs", data={"example": "bracket_vise", "view": "true"}).json()["id"]
    j = wait(web, jid, "ready")
    assert j["view"] and j["model"]["drawable"] and len(web.get(f"/api/jobs/{jid}/apart").json()["offsets"]) == j["model"]["instances"]
    assert web.post(f"/api/jobs/{jid}/draw", json={"assembly_sheet": False, "exploded_sheet": False, "sheet": "A4", "formats": ["pdf"]}).status_code == 202
    assert wait(web, jid, "done")["result"]["sheets"]


@pytest.mark.parametrize("name,says", [("gear.SLDPRT", "SolidWorks"), ("notes.txt", "STEP, IGES"), ("none", "STEP, IGES")])
def test_what_the_viewer_cannot_open(web, name, says):
    r = web.post("/api/jobs", data={"view": "true"}, files={"file": (name, b"x")})
    assert r.status_code == 415 and says in r.json()["detail"]


def test_a_damaged_model_fails_politely(web):
    jid = web.post("/api/jobs", data={"view": "true"}, files={"file": ("x.glb", b"glTF no")}).json()["id"]
    end = time.time() + 60
    while (j := web.get(f"/api/jobs/{jid}").json())["state"] != "failed":
        assert time.time() < end
        time.sleep(0.15)
    assert "Traceback" not in j["error"] and "GLB" in j["error"] and web.get(f"/api/jobs/{jid}/apart").status_code == 404


def test_nothing_lies_over_the_button_of_the_viewer():
    """The frames of the sheet on the start page cover all of it. One of them took the clicks and drops that were for the CAD Viewer."""
    css = (ROOT / "mechdraw" / "web" / "static" / "style.css").read_text(encoding="utf-8")
    frames = re.findall(r"^\.paper::(before|after) \{([^}]*)\}", css, re.M)
    assert [f for f, _ in frames] == ["before", "after"] and all("pointer-events: none" in rule for _, rule in frames)
