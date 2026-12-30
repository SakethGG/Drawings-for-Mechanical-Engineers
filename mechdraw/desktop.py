"""Mechdraw as an application: the server and a window that shows the page, in one process. No browser, no terminal.

The packages in packaging/ start this module. It also works from the sources: pip install -r packaging/requirements.txt, then python -m mechdraw.desktop.
Everything that belongs to the person lies in home(), never inside the application, so an update leaves it alone.
"""
from __future__ import annotations

import contextlib
import logging
import os
import platform
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import children

if sys.platform == "win32":
    from . import windows

ROOT = Path(__file__).resolve().parents[1]               # the sources, also inside the application
PORTS = range(47800, 47820)                              # one of these if possible: the page remembers settings per address, and the port is a part of that
MAC, WINDOWS = sys.platform == "darwin", sys.platform == "win32"
FOR_AI = ("AGENTS.md", "CLAUDE.md", "docs", ".claude/skills")      # what an AI tool of the person's own reads, see docs/AI_REVIEW.md
QUESTION = "Mechdraw is still drawing, or there are changes that are not saved. Quit all the same?"
STARTING = """<!DOCTYPE html><meta charset="utf-8"><title>Mechdraw</title><style>body { margin: 0; height: 100vh; display: grid; place-content: center; text-align: center;
background: #e8eef3; color: #10202f; font: 15px/1.5 system-ui, "Segoe UI", sans-serif; cursor: default; } h1 { font-size: 30px; font-weight: 400; margin: 0 0 6px; } p { margin: 0; color: #50657a; max-width: 60ch; }
</style><h1>%s</h1><p>%s</p>"""


def home():
    """The folder with the drawings of this person."""
    if os.environ.get("MECHDRAW_HOME"):
        return Path(os.environ["MECHDRAW_HOME"]).resolve()
    if MAC:
        return Path.home() / "Library" / "Application Support" / "Mechdraw"
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Mechdraw"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "mechdraw"


def log_file(where):
    return Path.home() / "Library" / "Logs" / "Mechdraw.log" if MAC and not os.environ.get("MECHDRAW_HOME") else where / "mechdraw.log"


def furnish(where):
    """An AI tool of the person's own starts in this folder with "python -m mechdraw", so it needs the guide, the skill and the Python of the application.
    They are written again at every start, because an update or another place of the application changes them."""
    (where / "data").mkdir(parents=True, exist_ok=True)
    for name in FOR_AI:
        src, dst = ROOT / name, where / name
        if src.is_dir():
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, dirs_exist_ok=True)          # Windows does not delete what somebody has open
        elif src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    env = where / ".venv"
    if WINDOWS:                                          # an environment as python -m venv makes it: a terminal there starts no scripts without their ending
        made_by = lambda: (env / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
        if not (env / "pyvenv.cfg").is_file() or not {f"home = {Path(sys.executable).parent}", f"version = {platform.python_version()}"} <= set(made_by()):
            r = children.run([sys.executable, "-m", "venv", "--clear", "--without-pip", "--system-site-packages", str(env)], 120, stdin=subprocess.DEVNULL)
            if r.returncode:
                raise OSError(r.stderr.strip() or r.stdout.strip())
    else:
        python = env / "bin" / "python"
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n', encoding="utf-8")
        python.chmod(0o755)


def listen():
    """A socket that only this computer can reach."""
    for port in (*PORTS, 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":                              # there it would let two programs share the port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return s
        except OSError:
            s.close()
    raise OSError("No free port on this computer")


class Window:
    """What the server needs from the window, see WINDOW in web/app.py."""
    unsaved = False

    def __init__(self, window):
        self.window = window

    def save(self, file):
        """Asks for a place and puts a copy of the file there. None: the person changed their mind."""
        import webview
        to = self.window.create_file_dialog(webview.FileDialog.SAVE, directory=str(Path.home() / "Downloads"), save_filename=file.name)
        to = to[0] if isinstance(to, (list, tuple)) and to else to
        if not to:
            return None
        shutil.copyfile(file, to)
        return str(to)


class Service:
    """The web server in a thread of this process."""

    def __init__(self):
        self.server, self.thread, self.app = None, None, None

    def start(self):
        import uvicorn

        from .web import app
        sock = listen()
        self.app = app
        self.server = uvicorn.Server(uvicorn.Config(app.app, log_config=None, timeout_graceful_shutdown=2))
        self.thread = threading.Thread(target=self.server.run, kwargs=dict(sockets=[sock]), name="server")
        self.thread.start()
        while not self.server.started:
            if not self.thread.is_alive():
                raise RuntimeError("The server inside Mechdraw did not start")
            time.sleep(0.02)
        return f"http://127.0.0.1:{sock.getsockname()[1]}/"

    def busy(self):
        return bool(self.app and self.app.RUNNING)

    def stop(self):
        """Ends the drawings that are being made too: see lifespan in web/app.py."""
        if self.thread and self.thread.is_alive():
            self.server.should_exit = True
            self.thread.join(20)


def at_quit(fn):
    """On a Mac, Quit ends the process inside the window toolkit: nothing after webview.start() is reached."""
    if not MAC:
        return
    from AppKit import NSApplicationWillTerminateNotification
    from Foundation import NSNotificationCenter
    NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(NSApplicationWillTerminateNotification, None, None, lambda _: fn())


def apart():
    """Gives the page of the check a memory of its own, which is gone afterwards. What the person has chosen in the application must neither take part in the check, where it
    could start an AI, nor change. private_mode of the window toolkit is not the way: on a Mac it deletes the choices of the person."""
    import objc
    import WebKit
    from webview.platforms.cocoa import BrowserView
    page = BrowserView.WebKitHost                        # its methods call it by this name, so it cannot be replaced by a class made from it

    def initWithFrame_configuration_(self, frame, config):
        config.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
        return objc.super(page, self).initWithFrame_configuration_(frame, config)
    objc.classAddMethods(page, [objc.selector(initWithFrame_configuration_, signature=WebKit.WKWebView.instanceMethodForSelector_("initWithFrame:configuration:").signature)])


def fail(window, error):
    from html import escape
    logging.exception("Mechdraw could not start")
    window.load_html(STARTING % ("Mechdraw could not start", f"{escape(str(error) or type(error).__name__)}<br>Details are in {escape(str(log_file(home())))}"))


class Check:
    """python -m mechdraw.desktop --check FOLDER: goes through the application as a person would, in the real window, and leaves pictures of it and report.json."""

    def __init__(self, folder):
        self.folder, self.report = Path(folder).resolve(), dict(ok=False, steps=[])
        self.folder.mkdir(parents=True, exist_ok=True)
        self.begun = time.time()

    def step(self, name, **more):
        self.report["steps"].append(dict(step=name, seconds=round(time.time() - self.begun, 1), **more))

    def until(self, window, test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if window.run_js(f"!!({test})"):
                return
            time.sleep(0.1)
        raise TimeoutError(f"Not reached in {seconds} s: {test}")

    def picture(self, window, name):
        if WINDOWS:
            time.sleep(0.8)
            windows.picture(window, self.folder / f"{name}.png")
        if not MAC:
            return
        import AppKit
        from PyObjCTools import AppHelper
        done = threading.Event()
        AppHelper.callAfter(window.native.orderFrontRegardless)
        try:                                             # hidden behind a locked screen, for example: the page does not paint then
            self.until(window, "document.visibilityState == 'visible'", 10)
            time.sleep(0.8)
        except TimeoutError:
            self.report.setdefault("not_visible", []).append(name)

        def got(image, error):
            if image:
                png = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation()).representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
                png.writeToFile_atomically_(str(self.folder / f"{name}.png"), True)
            done.set()
        AppHelper.callAfter(lambda: window.native.contentView().takeSnapshotWithConfiguration_completionHandler_(None, got))
        done.wait(20)

    def __call__(self, window, face, service):
        import json
        shown = lambda s: f"document.querySelector('{s}') && !document.querySelector('{s}').hidden"
        saved = self.folder / "saved.pdf"
        if MAC:                                          # on top, on every desktop, because the page pauses while it cannot be seen, and not to be clicked by accident
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: (window.native.setCollectionBehavior_(1 | 1 << 8), window.native.setLevel_(3), window.native.setIgnoresMouseEvents_(True), window.native.orderFrontRegardless()))
        if WINDOWS:
            windows.in_front(window)
        try:
            self.until(window, shown("#upload") + " && document.querySelector('#examples button')", 60)
            if window.run_js("localStorage.length"):
                raise ValueError("The page knows choices of the person. They could start an AI, see apart()")
            self.step("the page is there")
            window.run_js("document.querySelector('#examples button').click()")
            self.until(window, shown("#setup"), 180)
            time.sleep(1.5)
            self.step("the model is read", preview=window.run_js("!!document.querySelector('#stage3d canvas') && document.querySelector('#nogl').hidden"))
            self.picture(window, "setup")
            window.run_js("document.querySelector('#generate').click()")
            self.until(window, shown("#sheets") + " && document.querySelector('#page').naturalWidth", 600)
            self.step("the set is drawn", sheets=window.run_js("document.querySelectorAll('#rail .thumb').length"))
            time.sleep(1)
            self.picture(window, "sheets")
            window.create_file_dialog = lambda *a, **k: str(saved)                  # a person answers this one
            window.run_js("[...document.querySelectorAll('a[href*=\"download=true\"]')].find(a => a.href.includes('.pdf')).click()")
            self.until(window, "document.querySelector('#toast').textContent.startsWith('Saved')", 20)
            if not saved.read_bytes().rstrip().endswith(b"%%EOF"):
                raise ValueError("The saved PDF is not complete")
            self.step("a PDF is saved", bytes=saved.stat().st_size)
            window.run_js("document.querySelector('.brand').click()")
            self.until(window, shown("#mine"), 20)
            time.sleep(1)
            self.step("it is in the list", drawings=window.run_js("document.querySelectorAll('#mine-list li').length"))
            self.picture(window, "start")
            self.report["ok"] = True
        except Exception as e:
            self.report["error"] = f"{type(e).__name__}: {e}"
            self.picture(window, "error")
        (self.folder / "report.json").write_text(json.dumps(self.report, indent=1), encoding="utf-8")
        window.destroy()


def main(check=None):
    where = home()
    if WINDOWS and not check and not windows.only_one():
        return 0
    where.mkdir(parents=True, exist_ok=True)
    log = log_file(where)
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.is_file() and log.stat().st_size > 1 << 20:
        with contextlib.suppress(OSError):               # Windows: another one writes into it
            log.replace(log.with_suffix(".old.log"))
    logging.basicConfig(filename=log, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    for k, v in dict(MECHDRAW_DATA=where / "data", MECHDRAW_WORK=where, MECHDRAW_KEEP_HOURS="inf").items():
        os.environ[k] = str(v)                           # web/app.py reads them when it is imported
    if sys.flags.isolated:                               # in the application: what somebody has set for another Python is not for the programs that this one starts
        for k in [k for k in os.environ if k.startswith("PYTHON")]:
            del os.environ[k]
        os.environ["PYTHONNOUSERSITE"] = "1"

    if WINDOWS and not windows.can_show_pages():
        logging.error("WebView2 is missing")
        if windows.tell("Mechdraw needs WebView2 to show its window. It is a free part of Windows from Microsoft, and it is missing on this computer.\n\n"
                        "Press OK to open the page of Microsoft where you can download it. Start Mechdraw again when it is installed.", True):
            os.startfile(windows.GET_WEBVIEW2)
        return 1
    import webview

    from . import __version__
    logging.info("Mechdraw %s, Python %s, %s", __version__, sys.version.split()[0], sys.executable)
    service = Service()
    screen = webview.screens[0] if webview.screens else None
    wide, high = (min(1440, screen.width - 60), min(920, screen.height - 100)) if screen else (1440, 920)
    window = webview.create_window("Mechdraw", html=STARTING % ("Mechdraw", "Starting…"), width=wide, height=high, min_size=(min(1000, wide), min(640, high)), background_color="#E8EEF3", text_select=True)
    face = Window(window)

    def closing():
        window.confirm_close = face.unsaved or service.busy()

    def run():
        try:
            try:
                furnish(where)
            except OSError:                              # the page works without it
                logging.exception("The folder for AI tools could not be renewed")
            url = service.start()
            service.app.WINDOW = face
            logging.info("The page is at %s", url)
            window.load_url(url)
        except Exception as e:
            fail(window, e)
        if check:
            check(window, face, service)

    if MAC and check:
        apart()
    if MAC:                                              # opens where it was closed, in the same size
        window.events.before_show += lambda: (window.native.setFrameUsingName_("Mechdraw"), window.native.setFrameAutosaveName_("Mechdraw"))
    if WINDOWS and not check:
        windows.keep_place(window, where / "window" / "place.json")
    window.events.closing += closing
    at_quit(service.stop)
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    webview.start(run, private_mode=False, storage_path=str((check.folder if check else where) / "window"), localization={"global.quitConfirmation": QUESTION}, debug=bool(os.environ.get("MECHDRAW_DEBUG")),
                  **(dict(icon=str(ROOT / "packaging" / "icon.ico")) if WINDOWS else {}))
    service.stop()
    return 0 if not check or check.report["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main(Check(sys.argv[2]) if sys.argv[1:2] == ["--check"] and len(sys.argv) == 3 else None))
    except Exception as e:                               # before there is a window that could show it
        logging.exception("Mechdraw could not start")
        if WINDOWS:
            windows.tell(f"Mechdraw could not start.\n\n{type(e).__name__}: {e}\n\nDetails are in {log_file(home())}")
        raise
