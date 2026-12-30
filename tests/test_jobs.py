"""Child processes: both ways to start them must survive hangs and crashes and give the same results."""
import json
import multiprocessing as mp
import os
import pickle
import subprocess
import sys
import time

import pytest
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from conftest import ROOT
from mechdraw import children, jobs
from mechdraw.files import take_away
from mechdraw.loader import _signature, bbox
from mechdraw.raster import matrix
from solids import plate


def add(a, b):
    return a + b


def die(*_):
    os._exit(3)


def hang(*_):
    time.sleep(60)


def fail(*_):
    raise ValueError("no such thing")


def box_of(shape):
    return bbox(shape)


@pytest.fixture(params=["fork", "spawn"])
def way(request, monkeypatch):
    if request.param == "fork" and sys.platform != "linux":
        pytest.skip("only Linux forks")
    monkeypatch.setattr(jobs, "FORK", request.param == "fork")
    monkeypatch.setattr(jobs, "CONTEXT", mp.get_context(request.param))
    yield request.param
    jobs.release()


def test_results_come_back_in_order(way):
    assert jobs.run_many([(add, (i, 1)) for i in range(9)], 30) == list(range(1, 10))


def test_a_crash_a_hang_and_an_error_take_the_fallback(way):
    t = time.time()
    assert jobs.run_many([(die, (), add, (1, 1)), (hang, (), add, (2, 2)), (fail, (), add, (3, 3)), (add, (4, 4))], 2) == [2, 4, 6, 8]
    assert time.time() - t < 40


@pytest.mark.parametrize("task, why", [(die, "crashed"), (hang, "timed out"), (fail, "no such thing")])
def test_without_a_fallback_the_reason_is_told(way, task, why):
    with pytest.raises(RuntimeError, match=why):
        jobs.run_many([(add, (1, 1)), (task, ())], 1.5)
    assert jobs.run_many([(add, (1, 2))], 30) == [3]          # and the next call works again


def test_shapes_reach_the_child(way):
    s = plate()
    assert jobs.run_many([(box_of, (s,))], 30)[0] == pytest.approx(bbox(s), abs=1e-9)


def test_shapes_and_positions_survive_a_pickle():
    s = plate()
    r = pickle.loads(pickle.dumps(s))
    assert _signature(r)[:2] == pytest.approx(_signature(s)[:2], rel=1e-12)
    t, m = gp_Trsf(), gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(1, 2, 3), gp_Dir(1, 1, 0)), 0.7)
    m.SetTranslation(gp_Vec(10, -20, 30))
    t.Multiply(m)
    assert abs(matrix(pickle.loads(pickle.dumps(t))) - matrix(t)).max() < 1e-12


def test_a_crash_loses_only_its_own_sheet(way):
    with jobs.Workers(2) as pool:
        got = dict(pool.run({"a": (add, 1, 1), "bad": (die,), "b": (add, 2, 2), "wrong": (fail,), "c": (add, 3, 3)}))
        again = dict(pool.run({"d": (add, 4, 4)}))
    assert [got[k] for k in "abc"] == [2, 4, 6] and again == {"d": 8}
    assert isinstance(got["bad"], Exception) and isinstance(got["wrong"], ValueError)


def test_both_ways_draw_the_same(bracket, tmp_path):
    """The way that Windows and macOS take, compared with the usual one."""
    cmd = [sys.executable, "-m", "mechdraw", "draw", str(ROOT / "examples" / "bracket_vise.step"), "-o", str(tmp_path)]
    for k in ("sheet", "standard", "projection", "units", "decimals", "date"):
        cmd += ["--set", f"{k}={json.dumps(bracket.man['options'][k])}"]
    r = subprocess.run(cmd, cwd=ROOT, env={**os.environ, "MECHDRAW_START": "spawn"}, capture_output=True, timeout=300)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    for f in sorted((bracket.dir / "svg").iterdir()):
        assert (tmp_path / "svg" / f.name).read_bytes() == f.read_bytes(), f.name


def alive(pid):
    if os.name == "nt":
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


ONE_MORE = "import subprocess, sys, time\np = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\nprint(p.pid, flush=True)\n"


def test_a_program_ends_with_all_that_it_has_started(tmp_path):
    here = tmp_path / "here"
    here.mkdir()
    p = children.hold(subprocess.Popen([sys.executable, "-c", ONE_MORE + "time.sleep(60)"], cwd=here, stdout=subprocess.PIPE, text=True, **children.apart()))
    second = int(p.stdout.readline())
    assert alive(p.pid) and alive(second)
    t = time.time()
    children.end(p)
    take_away(here)                                      # Windows refuses this as long as one of them is there
    assert not here.exists() and time.time() - t < 3
    p.communicate(timeout=10)
    end = time.time() + 10
    while alive(second) and time.time() < end:
        time.sleep(0.05)
    assert not alive(second)


@pytest.mark.skipif(os.name != "nt", reason="elsewhere only the program itself ends, and what it has started belongs to the group of whoever asks")
def test_a_question_that_takes_too_long_does_not_wait_for_what_it_has_started():
    t = time.time()
    with pytest.raises(subprocess.TimeoutExpired):
        children.run([sys.executable, "-c", ONE_MORE + "time.sleep(60)"], 3)
    assert time.time() - t < 20


def test_what_a_program_writes_is_text():
    r = children.run([sys.executable, "-c", "import sys; sys.stdout.reconfigure(encoding='utf-8'); print(input(), '✓'); sys.exit(3)"], 30, input="Hello\n")
    assert (r.stdout.strip(), r.returncode) == ("Hello ✓", 3)
