"""Mechdraw as an application: what the page needs in a window of its own, and the parts of the application that work without one."""
import ast
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from conftest import ROOT
from mechdraw import desktop
from mechdraw.files import put_in_place, take_away

LOCAL = {"X-Mechdraw": "1"}


def put(data, jid, changed, sheets=0):
    d = data / jid
    (d / "out" / "png").mkdir(parents=True)
    (d / "job.json").write_text(json.dumps(dict(id=jid, name=jid[:3], file="a.step", state="done" if sheets else "ready", secret="x")))
    for i in range(sheets):
        (d / "out" / "png" / f"{i + 1:02d}_X.png").write_bytes(b"png")
    if sheets:
        (d / "out" / "manifest.json").write_text("{}")
        os.utime(d / "out" / "manifest.json", (changed, changed))
        changed -= 1000                                  # the file came first, the drawings later
    os.utime(d / "job.json", (changed, changed))


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("MECHDRAW_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MECHDRAW_WORK", str(tmp_path))
    monkeypatch.setenv("MECHDRAW_KEEP_HOURS", "inf")
    import mechdraw.web.app as app
    importlib.reload(app)
    (tmp_path / "data").mkdir()
    put(app.DATA, "aaaaaaaaaaaaaaaa", 1_000_000)
    put(app.DATA, "bbbbbbbbbbbbbbbb", 2_000_000, sheets=2)
    (app.DATA / "notes").mkdir()
    with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        c.app_module = app
        yield c
    monkeypatch.undo()
    importlib.reload(app)


def test_the_list_of_drawings(web):
    """The last change first, nothing is deleted by age here, and other computers and other pages get no list."""
    jobs = web.get("/api/jobs", headers=LOCAL).json()
    assert [j["id"][0] for j in jobs] == ["b", "a"]
    assert jobs[0]["sheets"] == 2 and jobs[0]["picture"] == "png/01_X.png" and jobs[0]["changed"] == 2_000_000
    assert jobs[1]["sheets"] == 0 and jobs[1]["picture"] is None and "secret" not in jobs[0]
    assert web.get("/api/jobs").status_code == 403
    for c in (TestClient(web.app, base_url="http://127.0.0.1", client=("192.168.1.7", 50000)), TestClient(web.app, base_url="http://evil.example", client=("127.0.0.1", 50000))):
        assert c.get("/api/jobs", headers=LOCAL).status_code == 403
    m = web.get("/api/meta").json()
    assert m["keep_hours"] is None and m["app"] is False


def test_a_file_is_saved_where_the_person_wants_it(web, tmp_path, monkeypatch):
    url, asked = "/api/jobs/bbbbbbbbbbbbbbbb/files/", []
    assert web.post(url + "png/01_X.png", headers=LOCAL).status_code == 409             # in a browser: the browser does it
    window = SimpleNamespace(create_file_dialog=lambda kind, directory, save_filename: asked.append(save_filename) or (str(tmp_path / "mine.png") if len(asked) == 1 else None))
    web.app_module.WINDOW = desktop.Window(window)
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(FileDialog=SimpleNamespace(SAVE=30)))
    assert web.get("/api/meta").json()["app"] is True
    assert web.post(url + "png/01_X.png", headers=LOCAL).json() == {"saved": str(tmp_path / "mine.png")}
    assert (tmp_path / "mine.png").read_bytes() == b"png" and asked == ["01_X.png"]
    assert web.post(url + "png/01_X.png", headers=LOCAL).json() == {"saved": None}      # changed their mind
    assert web.post(url + "png/01_X.png").status_code == 403
    assert web.post(url + "../job.json", headers=LOCAL).status_code in (404, 405)
    assert web.post(url + "%2e%2e/job.json", headers=LOCAL).status_code == 404


def test_the_window_knows_of_unsaved_changes(web):
    web.app_module.WINDOW = w = desktop.Window(None)
    assert web.put("/api/window", json={"state": {"unsaved": True}}, headers=LOCAL).json() == {"app": True} and w.unsaved is True
    web.put("/api/window", json={"state": {"unsaved": False}}, headers=LOCAL)
    assert w.unsaved is False
    assert web.put("/api/window", json={"state": {"unsaved": True}}).status_code == 403 and w.unsaved is False
    assert web.put("/api/window", json={"other": 1}, headers=LOCAL).status_code == 422


def test_the_folder_of_the_person(tmp_path, monkeypatch):
    """An AI tool of the person's own finds the guide, the skill and a Python there. Drawings stay when the application starts again."""
    monkeypatch.setenv("MECHDRAW_HOME", str(tmp_path / "My home"))
    where = desktop.home()
    desktop.furnish(where)
    (where / "data" / "mine").write_text("drawing")
    (where / "docs" / "old.md").write_text("from an older version")
    desktop.furnish(where)
    assert (where / "data" / "mine").read_text() == "drawing" and not (where / "docs" / "old.md").exists()
    for f in ("AGENTS.md", "CLAUDE.md", "docs/DRAFTING_RULES.md", ".claude/skills/cad-drawings/SKILL.md"):
        assert (where / f).read_bytes() == (ROOT / f).read_bytes()
    python = where / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    r = subprocess.run([python, "-c", "import sys; print(sys.base_prefix, sys.argv[1])", "a b"], capture_output=True, text=True)
    assert r.stdout.strip() == f"{sys.base_prefix} a b"
    settings = where / ".venv" / "pyvenv.cfg"
    if settings.is_file():                               # Windows: made again only when the application is another one
        good = settings.read_text(encoding="utf-8")
        settings.write_text("home = C:\\elsewhere\n", encoding="utf-8")
        desktop.furnish(where)
        assert settings.read_text(encoding="utf-8") == good
        (where / ".venv" / "mine").touch()
        desktop.furnish(where)
        assert (where / ".venv" / "mine").exists()


@pytest.mark.skipif(os.name != "nt", reason="elsewhere the system starts an application only once")
def test_a_second_start_waits_for_the_end_of_the_first():
    """The window of the first is closed, but it is still ending its drawings."""
    from mechdraw import windows
    name = f"Mechdraw test {os.getpid()}"
    first = subprocess.Popen([sys.executable, "-c", f"from mechdraw import windows; print(windows.only_one({name!r}), flush=True); input()"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert first.stdout.readline().strip() == "True"
    threading.Timer(1.5, first.communicate, ["\n"]).start()
    t = time.time()
    assert windows.only_one(name, 30) and 1 < time.time() - t < 20


def test_the_setup_knows_the_name_that_the_application_uses():
    """Otherwise it would replace files while Mechdraw is open."""
    line = lambda file, pattern: re.search(pattern, (ROOT / file).read_text(encoding="utf-8"), re.M)[1]
    assert line("packaging/windows.iss", r"^AppMutex=(.+)$") == line("mechdraw/windows.py", r'^NAME = "(.+?)"')


def test_a_file_is_replaced_while_somebody_reads_it(tmp_path, monkeypatch):
    """Windows says no until the other one has finished."""
    new, old, tries, replace = tmp_path / "new", tmp_path / "old", [], Path.replace

    def busy(self, to):
        tries.append(to)
        if len(tries) < 4:
            raise PermissionError
        return replace(self, to)
    monkeypatch.setattr(Path, "replace", busy)
    new.write_text("new"), old.write_text("old")
    put_in_place(new, old)
    assert old.read_text() == "new" and len(tries) == 4
    monkeypatch.setattr(time, "sleep", lambda s: tries.clear())                       # now the other one never finishes
    tries.clear()
    with pytest.raises(PermissionError):
        put_in_place(old, new)


def test_a_folder_that_is_still_held_is_deleted_a_moment_later(tmp_path, monkeypatch):
    folder, file, real, tries = tmp_path / "job", tmp_path / "file", shutil.rmtree, []
    (folder / "chat").mkdir(parents=True)
    file.write_text("x")
    monkeypatch.setattr(shutil, "rmtree", lambda p, **k: tries.append(p) if len(tries) < 3 else real(p, **k))
    for p in (folder, file, tmp_path / "nothing"):
        take_away(p)
        assert not p.exists()
    assert len(tries) == 3


def test_the_server_inside(tmp_path):
    """It answers at an address of its own, a second one takes the next port, and stop() ends it."""
    code = """if 1:
        import sys, urllib.request
        from mechdraw import desktop
        a, b = desktop.Service(), desktop.Service()
        one, two = a.start(), b.start()
        print(one != two, one.startswith("http://127.0.0.1:"), b"Mechdraw" in urllib.request.urlopen(one).read(), a.busy())
        a.stop(), b.stop()
        print(a.thread.is_alive(), b.thread.is_alive())"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, cwd=ROOT, env=os.environ | {"MECHDRAW_DATA": str(tmp_path)})
    assert r.stdout.split() == ["True", "True", "True", "False", "False", "False"], r.stderr


def test_the_lock_file_holds_every_package():
    """The application is built from packaging/requirements.lock. A package that is added to requirements.txt has to be added there too."""
    from packaging.requirements import Requirement
    name = lambda n: re.sub(r"[-_.]+", "-", n).lower()
    lock = {name(n): v for n, v in re.findall(r"^([\w.-]+)==([\w.]+)", (ROOT / "packaging" / "requirements.lock").read_text(), re.M)}
    for file in ("requirements.txt", "packaging/requirements.txt"):
        for line in (ROOT / file).read_text().splitlines():
            if line and not line.startswith(("#", "-r")):
                q = Requirement(line)
                assert name(q.name) in lock, f"{q.name} is not in the lock file"
                assert q.specifier.contains(lock[name(q.name)]), f"{q} does not allow {lock[name(q.name)]}"


def test_the_licences_in_the_application_are_explained():
    folder = ROOT / "packaging" / "licences"
    page, build, lock = ((folder / f).read_text(encoding="utf-8") for f in ("README.md", "../build_mac.py", "../requirements.lock"))
    assert set(re.findall(r"\]\(([^)/]+\.txt)\)", page)) == {p.name for p in folder.glob("*.txt")}
    listed = lambda name, text: ast.literal_eval(re.search(rf"^{name} = (\{{.*?\}})", text, re.M | re.S)[1])
    assert all(name in page for name in listed("BARE", build))
    assert set(listed("NAMES", (folder / "../build_windows.py").read_text(encoding="utf-8")).values()) <= listed("KERNEL", build)
    kernel = re.search(r"^cadquery-ocp-novtk==(\d+\.\d+\.\d+)", lock, re.M)[1]
    assert f"Open CASCADE {kernel}" in page and f"/V{kernel.replace('.', '_')}" in page                        # its source has to be the one that is built in
