"""Start Mechdraw. The first start installs what it needs into the folder .venv; later starts take seconds.

Windows: double-click Start-Windows.bat. Mac: double-click Start-Mac.command. Or, in a terminal: python3 start.py
"""
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(ROOT, ".venv")
PYTHON = os.path.join(ENV, *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
MARK = os.path.join(ENV, "mechdraw.txt")                 # what was installed: written last, so an interrupted start is repeated
NEEDS = """Mechdraw needs Python 3.11, 3.12, 3.13 or 3.14 (64-bit).
Newer versions such as 3.15 do not work yet: the geometry library is not available for them.
Install Python 3.13 from https://www.python.org/downloads/release/python-31317/ and start again."""


def say(text):
    print("\n  " + text.replace("\n", "\n  "), flush=True)


def problem():
    """Why this Python cannot run Mechdraw, or None."""
    v, intel_mac = sys.version_info[:2], sys.platform == "darwin" and platform.machine() == "x86_64"
    if not (3, 11) <= v <= (3, 14) or sys.maxsize < 2 ** 32:
        return "This is Python %d.%d%s. %s" % (v + ("" if sys.maxsize > 2 ** 32 else " (32-bit)", NEEDS))
    if intel_mac and v > (3, 13):
        return "On a Mac with an Intel processor, Mechdraw needs Python 3.11, 3.12 or 3.13. This is %d.%d.\n%s" % (v + (NEEDS.splitlines()[-1],))
    if sys.platform == "win32" and "ARM64" in sys.version.upper():
        return 'This is Python for ARM processors. Mechdraw needs the "Windows installer (64-bit)", which also runs on your PC.\n' + NEEDS.splitlines()[-1]
    return None


def runs(*args):
    return subprocess.call([PYTHON] + list(args), cwd=ROOT) == 0


def install():
    """Make sure that .venv holds what requirements.txt asks for."""
    with open(os.path.join(ROOT, "requirements.txt"), "rb") as f:
        want = "%d.%d %s" % (sys.version_info[:2] + (hashlib.sha256(f.read()).hexdigest(),))
    try:
        with open(MARK) as f:
            if f.read() == want and runs("-c", "pass"):
                return
    except OSError:
        pass
    say("First start: installing Mechdraw's packages into this folder.\n"
        "This needs an internet connection, about 600 MB of disk space and a few minutes.\n")
    if not (os.path.exists(PYTHON) and runs("-c", "import pip, sys; sys.exit(sys.version_info[:2] != %r)" % (sys.version_info[:2],))):
        try:
            if os.path.exists(ENV):                      # unfinished, or made by another Python
                shutil.rmtree(ENV)
        except OSError:
            raise SystemExit("The folder .venv is in use. Close Mechdraw, then start again.")
        if subprocess.call([sys.executable, "-m", "venv", ENV]) != 0:
            raise SystemExit("Python could not create the folder .venv."
                             + (" On Ubuntu and Debian, run: sudo apt install python3-venv" if sys.platform == "linux" else ""))
    if not runs("-m", "pip", "install", "--disable-pip-version-check", "--only-binary", ":all:", "-r", "requirements.txt"):
        raise SystemExit("The packages could not be installed. Check the internet connection, then start again.")
    say("Checking the installation. This takes up to a minute.")
    if not runs("-c", "import mechdraw.pipeline, mechdraw.part_sheet, mechdraw.assembly_sheet, mechdraw.web.app"):
        raise SystemExit("The packages are installed, but they do not run on this computer. The lines above say why.")
    with open(MARK, "w") as f:
        f.write(want)


def ask(port):
    """What listens on this port: 'mechdraw', 'other' or None."""
    try:
        socket.create_connection(("127.0.0.1", port), 0.5).close()
    except OSError:
        try:
            with socket.socket() as s:
                if os.name != "nt":                      # a port that was used a moment ago is free
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", port))
            return None
        except OSError:                                  # reserved by the system
            return "other"
    try:
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with direct.open("http://127.0.0.1:%d/api/meta" % port, timeout=5) as r:
            return "mechdraw" if "max_mb" in json.loads(r.read().decode("utf-8")) else "other"
    except (OSError, ValueError):
        return "other"


def main():
    why = problem()
    if why:
        raise SystemExit(why)
    install()
    for port in range(8000, 8020):
        who = ask(port)
        if who == "mechdraw":
            say("Mechdraw is already running. Opening http://127.0.0.1:%d" % port)
            webbrowser.open("http://127.0.0.1:%d" % port)
            return 0
        if who is None:
            break
    else:
        raise SystemExit("The ports 8000 to 8019 are all in use. Close some programs and start again.")
    say("Starting Mechdraw ...")
    try:
        return subprocess.call([PYTHON, "-m", "mechdraw", "serve", "--port", str(port), "--open"], cwd=ROOT)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as e:
        if isinstance(e.code, str):
            say(e.code + "\n")
            sys.exit(1)
        raise
