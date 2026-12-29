"""Shared fixtures. Both examples are drawn once per test run, side by side, through the command line."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNS = {"bearing": ("bearing_unit.step", ["sheet=A3", "company=EXAMPLE WORKS", "drawn_by=TEST", 'notes=["FILL WITH GREASE"]']),
        "bracket": ("bracket_vise.step", ["sheet=ANSI B", "standard=ASME", "projection=third", "units=in", "decimals=3"])}

os.environ |= dict(MECHDRAW_CLAUDE="/nowhere/claude", MECHDRAW_CODEX="/nowhere/codex")            # no test may start the programs of the person, which would use their plan


def stand_ins(where, mp):
    """Puts scripts in the place of Claude Code and Codex: see fake_programs.py. They run with the Python of the tests, whatever is first in PATH."""
    from mechdraw.ai import programs
    for name in ("claude", "codex"):
        exe = where / name
        exe.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{ROOT / 'tests' / 'fake_programs.py'}' {name} \"$@\"\n")
        exe.chmod(0o755)
        mp.setenv(f"MECHDRAW_{name.upper()}", str(exe))
    programs.KNOWN.clear()


@pytest.fixture(scope="session")
def sets(tmp_path_factory):
    base = tmp_path_factory.mktemp("sets")
    run = {}
    for k, (f, opts) in RUNS.items():
        cmd = [sys.executable, "-m", "mechdraw", "draw", str(ROOT / "examples" / f), "-o", str(base / k)]
        for o in opts:
            cmd += ["--set", o]
        run[k] = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    out = {}
    for k, p in run.items():
        log = p.communicate(timeout=300)[0]
        assert p.returncode == 0, log
        out[k] = SimpleNamespace(dir=base / k, log=log, man=json.loads((base / k / "manifest.json").read_text(encoding="utf-8")))
    return out


@pytest.fixture(scope="session")
def bearing(sets):
    return sets["bearing"]


@pytest.fixture(scope="session")
def bracket(sets):
    return sets["bracket"]
