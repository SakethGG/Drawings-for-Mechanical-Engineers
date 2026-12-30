"""Tries the installer and the application on Windows as a person would, and removes both again.

    python packaging/try_windows.py dist/Mechdraw-1.1.0-windows.exe OUT          clicks through the setup, lets the application check itself, opens it twice, quits while it
                                                                                 draws, installs over it and uninstalls. OUT gets pictures and what the application reports
    python packaging/try_windows.py --page http://127.0.0.1:8000/                 draws an example on a page that is running, or is about to: see Start-Windows.bat

GitHub does both, see .github/workflows/windows.yml. Do not do the first on a computer with a Mechdraw that you use: it would be replaced and removed. Needs Pillow.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from ctypes import wintypes
from pathlib import Path

if sys.platform != "win32":
    sys.exit("This is for Windows")
user32 = ctypes.WinDLL("user32")
APP, HOME = (Path(os.environ["LOCALAPPDATA"]) / p for p in ("Programs/Mechdraw", "Mechdraw"))
MENU = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Mechdraw.lnk"
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))                                          # this script sees true pixels, however large the text is
OWN = "http://127.0.0.1:47800/"
SILENT = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
LARGE = (1920, 1080), (1600, 900), (1280, 1024)
BEGUN = time.time()


def say(text):
    print(f"{time.time() - BEGUN:6.1f} s  {text}", flush=True)


def wait(what, test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        got = test()
        if got:
            return got
        time.sleep(0.1)
    raise TimeoutError(f"{what}: not after {seconds} s")


# ----------------------------------------------------------------------------------------- windows and clicks
def windows(inside=None):
    """{handle: (class, text)} of what can be seen, on the screen or inside of a window."""
    found = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(h, _):
        if user32.IsWindowVisible(h):
            name, text, done = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256), ctypes.c_size_t()
            user32.GetClassNameW(h, name, 256)
            user32.SendMessageTimeoutW(h, 0x0D, 256, text, 2, 500, ctypes.byref(done))             # WM_GETTEXT
            found[h] = name.value, text.value
        return True
    user32.EnumChildWindows(inside, look, 0) if inside else user32.EnumWindows(look, 0)
    return found


def one(kind, text=""):
    """The window of this class."""
    return next((h for h, (k, t) in windows().items() if k.startswith(kind) and text in t), None)


def button(window, *names):
    return next((h for h, (k, t) in windows(window).items() if "button" in k.lower() and t.replace("&", "") in names), None)


def click(h):
    user32.PostMessageW(h, 0xF5, 0, 0)                   # BM_CLICK


def mechdraw():
    return one("WindowsForms10", "Mechdraw")


def picture(to):
    from PIL import ImageGrab
    time.sleep(0.5)
    ImageGrab.grab().save(to)


def screen(*sizes):
    """Takes the first of these sizes that the computer knows. Those of GitHub begin with 1024 x 768."""
    mode = (ctypes.c_byte * 220)()                       # DEVMODEW
    ctypes.memmove(ctypes.byref(mode, 68), ctypes.byref(ctypes.c_uint16(220)), 2)
    ctypes.memmove(ctypes.byref(mode, 72), ctypes.byref(ctypes.c_uint32(0x180000)), 4)             # DM_PELSWIDTH | DM_PELSHEIGHT
    for size in sizes:
        ctypes.memmove(ctypes.byref(mode, 172), (ctypes.c_uint32 * 2)(*size), 8)
        if user32.ChangeDisplaySettingsW(ctypes.byref(mode), 0) == 0:
            break
    time.sleep(1)
    say(f"The screen has {user32.GetSystemMetrics(0)} x {user32.GetSystemMetrics(1)}")


def enlarge(steps):
    """Text and windows become larger, as on most laptops: 0 is 100 %, 1 is 125 %, 2 is 150 %. The settings of Windows do it the same way."""
    user32.SystemParametersInfoW(0x9F, steps, None, 1)
    time.sleep(3)


# --------------------------------------------------------------------------------------- what the page would do
def ask(url, method="GET", **form):
    data = urllib.parse.urlencode(form).encode() if form else b"" if method == "POST" else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, {"X-Mechdraw": "1"}, method=method), timeout=30) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def begin(url, example):
    """Opens an example and starts to draw it."""
    job = f"{url}api/jobs/{ask(url + 'api/jobs', 'POST', example=example)['id']}"
    wait("The file is read", lambda: ask(job)["state"] == "ready", 300)
    ask(job + "/draw", "POST")
    return job


def drawn(job):
    """The finished set."""
    j = wait("The set is drawn", lambda: (j := ask(job)) and j["state"] in ("done", "failed") and j, 900)
    if j["state"] == "failed" or j["result"]["summary"]["errors"]:
        raise ValueError(f"Drawn with errors: {j['error']} {j.get('result', {}).get('qa')}")
    say(f"{j['name']}: {j['result']['summary']['sheets']} sheets, no errors")


# ------------------------------------------------------------------------------------------------ the steps
def set_up(setup, out):
    """As a person does it, page by page. The last page starts Mechdraw."""
    subprocess.Popen([setup])
    for n in range(1, 9):
        page = wait("The setup", lambda: one("TWizardForm"), 120)
        press = wait("A button", lambda: button(page, "Next", "Install", "Finish"), 600)
        name, seen = windows(page).get(press, ("", ""))[1].replace("&", ""), windows(page)
        picture(out / f"setup-{n}-{name.lower()}.png")
        click(press)
        if name == "Finish":
            return say("Installed")
        wait("The next page", lambda: windows(page) != seen, 60)
    raise ValueError("The setup has too many pages")


def running():
    """The programs from the folder of the application."""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -like '{APP}\\*' }} | ForEach-Object {{ $_.Name }}"],
                       capture_output=True, text=True)
    return r.stdout.split()


def answer(press, out=None, seconds=20):
    """Presses this button in the message of Mechdraw that appears."""
    message = wait("A message", lambda: one("#32770", "Mechdraw"), seconds)
    if out:
        picture(out)
    click(wait(f"The button {press}", lambda: button(message, press), 5))
    wait("The message is gone", lambda: one("#32770", "Mechdraw") != message, 20)


def close(h, press=None, out=None):
    """The × of the window. press: the answer to the question that follows, if there has to be one."""
    user32.PostMessageW(h, 0x10, 0, 0)                   # WM_CLOSE
    if press:
        answer(press, out)


def place(h):
    r = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def from_the_menu():
    """Starts Mechdraw as a person does it."""
    os.startfile(MENU)
    h = wait("The window", mechdraw, 90)
    wait("The page", lambda: ask(OWN + "api/meta"), 60)
    time.sleep(2)
    return h


def first_start(to):
    """Starts Mechdraw as if it had never been open. The whole window has to be on the screen, and not under the taskbar."""
    (HOME / "window" / "place.json").unlink()
    h = from_the_menu()
    picture(to)
    (x, y, wide, high), area = place(h), wintypes.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)                                   # SPI_GETWORKAREA
    say(f"The window has {wide} x {high} at {x}, {y}. There is room from {area.left}, {area.top} to {area.right}, {area.bottom}")
    assert x >= area.left and y >= area.top and x + wide <= area.right and y + high <= area.bottom
    return h


def quit_and_look(h, press=None):
    close(h, press)
    wait("The window is gone", lambda: not mechdraw(), 30)
    wait("Every program of it has ended", lambda: not running(), 40)


def terminal(home):
    """What Claude Code or Codex would do in a terminal: the Python in the folder of the drawings knows Mechdraw."""
    r = subprocess.run([home / ".venv/Scripts/python.exe", "-m", "mechdraw", "inspect", APP / "app/examples/bracket_vise.step"], cwd=home, capture_output=True, encoding="utf-8")
    assert r.returncode == 0 and json.loads(r.stdout)["parts"], r.stderr


def life(out):
    """Mechdraw is open now: the setup has started it."""
    h = wait("The window", mechdraw, 90)
    meta = wait("The page", lambda: ask(OWN + "api/meta"), 60)
    say(f"Mechdraw {meta['version']} is open")
    assert meta["app"], meta
    time.sleep(3)
    picture(out / "open.png")

    second = subprocess.Popen([APP / "Mechdraw.exe"])
    assert second.wait(40) == 0 and mechdraw() == h and sum(k.startswith("WindowsForms10") and t == "Mechdraw" for k, t in windows().values()) == 1
    say("A second start only shows the first window")

    job = begin(OWN, "bracket_vise")
    wait("It is drawing", lambda: ask(job)["progress"] > 0.2, 120)
    close(h, "Cancel", out / "question.png")
    time.sleep(1)
    assert mechdraw() == h and ask(job)["state"] in ("drawing", "done"), "Cancel has quit it"
    drawn(job)

    begin(OWN, "bearing_unit")
    user32.SetWindowPos(h, None, 30, 20, 1010, 690, 4)
    time.sleep(1)
    quit_and_look(h, "OK")
    say("It quits in the middle of a drawing, and nothing goes on")

    h = from_the_menu()
    assert place(h) == (30, 20, 1010, 690), place(h)
    jobs = ask(OWN + "api/jobs")
    assert [j["state"] for j in jobs if j["name"].startswith("Bracket")] == ["done"] and len(jobs) == 2, jobs
    say("From the start menu it opens at the same place, with the drawings of before")

    terminal(HOME)
    say("An AI tool in a terminal finds its Python")
    return h


def main(setup, out):
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    screen(*LARGE)
    set_up(setup, out)
    h = life(out)

    setup_again = lambda: subprocess.run([setup, *SILENT, f"/LOG={out / 'update.txt'}"], timeout=600).returncode
    (APP / "app" / "old.txt").write_text("from an older version")
    assert setup_again() != 0 and mechdraw() == h and (APP / "app" / "old.txt").exists(), "It was replaced while it was open"
    quit_and_look(h)
    assert setup_again() == 0 and not (APP / "app" / "old.txt").exists() and (APP / "Mechdraw.exe").exists()
    say("A new version replaces the old one, but not while it is open")

    screen((1280, 720))
    quit_and_look(first_start(out / "small.png"))
    say("On a small screen the whole window is there")
    screen(*LARGE)
    enlarge(2)
    h = first_start(out / "150-percent.png")
    assert user32.GetDpiForWindow(h) == 144, user32.GetDpiForWindow(h)
    user32.SetWindowPos(h, None, 60, 45, 1650, 940, 4)
    quit_and_look(h)
    h = from_the_menu()
    assert place(h) == (60, 45, 1650, 940), place(h)
    quit_and_look(h)
    enlarge(0)
    say("It opens at the right places too where everything is shown at 150 %")

    person = Path(tempfile.gettempdir()) / "Jörg & Söhne"                                          # a name that finds mistakes
    home = person / "drawings"
    shutil.copytree(APP, person / "Mechdraw", dirs_exist_ok=True)
    r = subprocess.run([person / "Mechdraw" / "Mechdraw.exe", "--check", out / "check"], env=os.environ | dict(MECHDRAW_HOME=str(home)), timeout=900).returncode
    print((out / "check" / "report.json").read_text(encoding="utf-8") if (out / "check" / "report.json").is_file() else "There is no report")
    if (home / "mechdraw.log").is_file():
        shutil.copyfile(home / "mechdraw.log", out / "check" / "log.txt")
    shutil.rmtree(out / "check" / "window", ignore_errors=True)
    assert r == 0, "The application has found a mistake in itself"
    terminal(home)
    shutil.rmtree(person, ignore_errors=True)
    say("The application has checked itself, in the folder of somebody with an umlaut and an & in the name")

    subprocess.Popen([APP / "unins000.exe"])
    for name, press in (("uninstall", "Yes"), ("uninstalled", "OK")):
        answer(press, out / f"{name}.png", 120)
    wait("It is removed", lambda: not APP.exists() and not MENU.exists(), 90)
    assert len(list((HOME / "data").glob("*/job.json"))) == 2 and not (HOME / ".venv").exists()
    say("Uninstalled. The drawings are still there")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--page"]:
        wait("The page", lambda: ask(sys.argv[2] + "api/meta"), 1200)
        say("The page is there")
        drawn(begin(sys.argv[2], "bracket_vise"))
    else:
        try:
            main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
        except BaseException:
            Path(sys.argv[2]).mkdir(parents=True, exist_ok=True)
            picture(Path(sys.argv[2]) / "mistake.png")
            log = HOME / "mechdraw.log"
            print(log.read_text(encoding="utf-8", errors="replace")[-6000:] if log.is_file() else "There is no log", flush=True)
            raise
