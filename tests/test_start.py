"""The start files: the right Python, and files that Windows and macOS accept."""
import importlib.util
import io
import socket
import sys
import tokenize

import pytest

from conftest import ROOT


@pytest.fixture
def start():
    spec = importlib.util.spec_from_file_location("start", ROOT / "start.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_present_python_will_do(start):
    assert start.problem() is None


@pytest.mark.parametrize("version", [(3, 9, 6), (3, 10, 1), (3, 15, 3)])
def test_too_old_and_too_new_versions_are_named(start, monkeypatch, version):
    monkeypatch.setattr(sys, "version_info", version)
    assert "This is Python %d.%d" % version[:2] in start.problem() and "Install Python 3.13" in start.problem()


def test_an_intel_mac_needs_an_older_python(start, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "version_info", (3, 14, 1))
    monkeypatch.setattr(start.platform, "machine", lambda: "x86_64")
    assert "Intel" in start.problem()
    monkeypatch.setattr(start.platform, "machine", lambda: "arm64")
    assert start.problem() is None


def test_a_port_in_use_is_noticed(start):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.listen()
        s.settimeout(0.1)
        start.urllib.request.build_opener = lambda *_: type("O", (), {"open": lambda *a, **k: (_ for _ in ()).throw(OSError())})()
        assert start.ask(port) == "other"
    assert start.ask(port) is None


def test_the_line_ends_and_the_right_to_run():
    bat, mac = ROOT / "Start-Windows.bat", ROOT / "Start-Mac.command"
    b = bat.read_bytes()
    assert b.isascii() and b.count(b"\n") == b.count(b"\r\n") > 20
    assert b"\r" not in mac.read_bytes()
    if sys.platform != "win32":
        assert mac.stat().st_mode & 0o100


def newer_f_strings(text):
    """Lines with an f-string that only Python 3.12 and later can read: its own quote, or a backslash, inside of the braces."""
    out, open_ = [], []
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type in (tokenize.FSTRING_START, tokenize.STRING) and open_ and (open_[-1] in t.string or "\\" in t.string):
            out.append(t.start[0])
        if t.type == tokenize.FSTRING_START:
            open_.append(t.string.lstrip("rRfF"))
        elif t.type == tokenize.FSTRING_END:
            open_.pop()
    return out


@pytest.mark.skipif(sys.version_info < (3, 12), reason="this Python would not have read the files")
def test_python_3_11_can_read_every_file():
    assert newer_f_strings('a = f"{b if c == "in" else d}"\nb = f"{c[\'d\']}"') == [1]
    bad = {str(f.relative_to(ROOT)): n for d in ("mechdraw", "tests") for f in (ROOT / d).rglob("*.py") if (n := newer_f_strings(f.read_text(encoding="utf-8")))}
    assert not bad
