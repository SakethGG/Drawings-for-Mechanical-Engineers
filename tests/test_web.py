"""The web interface, driven the way the browser drives it."""
import importlib
import io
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
