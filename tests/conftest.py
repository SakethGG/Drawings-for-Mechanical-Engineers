"""Shared fixtures. Both examples are drawn once per test run, side by side, through the command line."""
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNS = {"bearing": ("bearing_unit.step", ["sheet=A3", "company=EXAMPLE WORKS", "drawn_by=TEST", 'notes=["FILL WITH GREASE"]']),
        "bracket": ("bracket_vise.step", ["sheet=ANSI B", "standard=ASME", "projection=third", "units=in", "decimals=3"])}

os.environ |= dict(MECHDRAW_CLAUDE="/nowhere/claude", MECHDRAW_CODEX="/nowhere/codex")            # no test may start the programs of the person, which would use their plan


BY_NPM = ("@ECHO off\nGOTO start\n:find_dp0\nSET dp0=%~dp0\nEXIT /b\n:start\nSETLOCAL\nCALL :find_dp0\n{}\n",                       # what npm puts in front of a program,
          '\nIF EXIST "%dp0%\\node.exe" (\n  SET "_prog=%dp0%\\node.exe"\n) ELSE (\n  SET "_prog=node"\n  SET PATHEXT=%PATHEXT:;.JS;=;%\n)\n\n'
          'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\{}" %*')                                      # and in front of a script for node


def stand_in(where, name):
    """A program that runs fake_programs.py with the Python of the tests, whatever is first in PATH. On Windows it lies there as npm would put it: behind a command file, Claude Code as
    a program and Codex as a script for node. Each only starts the real one, which has to end with it."""
    fake = ROOT / "tests" / "fake_programs.py"
    if os.name != "nt":
        exe = where / name
        exe.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{fake}' {name} \"$@\"\n")
        exe.chmod(0o755)
        return exe
    import pip._vendor.distlib as distlib

    def program(file, code):                             # as pip makes them for the commands of a package: a small program, the path of Python, and a zip file with the script
        script = io.BytesIO()
        with zipfile.ZipFile(script, "w") as z:
            z.writestr("__main__.py", code)
        file.write_bytes((Path(distlib.__file__).parent / "t64.exe").read_bytes() + f'#!"{sys.executable}"\n'.encode() + script.getvalue())
    start = f"import runpy, sys\nsys.argv[:1] = [{str(fake)!r}, {name!r}]\nsys.path.insert(0, {str(fake.parent)!r})\nrunpy.run_path({str(fake)!r}, run_name='__main__')\n"
    behind = Path("node_modules", *(("@anthropic-ai", "claude-code", "bin", "claude.exe") if name == "claude" else ("@openai", "codex", "bin", "codex.js")))
    (where / behind).parent.mkdir(parents=True)
    if name == "claude":
        program(where / behind, start)
        line = f'"%dp0%\\{behind}"   %*'
    else:
        program(where / "node.exe", "import runpy, sys\ndel sys.argv[0]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
        (where / behind).write_text(start, encoding="utf-8")
        line = BY_NPM[1].format(behind)
    exe = where / f"{name}.cmd"
    exe.write_text(BY_NPM[0].format(line), encoding="utf-8")
    return exe


def stand_ins(where, mp):
    """Puts such programs in the place of Claude Code and Codex."""
    from mechdraw.ai import programs
    for name in ("claude", "codex"):
        mp.setenv(f"MECHDRAW_{name.upper()}", str(stand_in(where, name)))
    programs.KNOWN.clear()


def commands():
    """The command lines of everything that runs now."""
    cmd = ["ps", "-axwwo", "command"] if os.name != "nt" else ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }"]
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace").stdout.splitlines()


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
