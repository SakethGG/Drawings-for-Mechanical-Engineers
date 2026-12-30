"""What the application needs from Windows itself: a message without a window, one Mechdraw at a time, the place of the window, and pictures for the check.

Only desktop.py uses this, and only there: elsewhere the module cannot even be imported.
"""
from __future__ import annotations

import ctypes
import json
import os
import time
import winreg
from ctypes import wintypes
from pathlib import Path

user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.restype = kernel32.OpenProcess.restype = wintypes.HANDLE
NAME = "Mechdraw"                                        # of the window, and of the mutex that the installer looks for too, see packaging/windows.iss
WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"           # where Microsoft says to look for its version
GET_WEBVIEW2 = "https://developer.microsoft.com/microsoft-edge/webview2/consumer/"


def tell(text, choice=False):
    """A message of the system. choice: with Cancel next to OK. Returns whether it was OK."""
    return user32.MessageBoxW(None, text, NAME, 0x50000 | (0x31 if choice else 0x10)) == 1          # in front of everything


def can_show_pages():
    """The window shows the page with WebView2 of Microsoft. It belongs to Windows 11, and nearly every Windows 10 has got it with an update."""
    for top, where in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_CURRENT_USER, "SOFTWARE\\")):
        try:
            with winreg.OpenKey(top, where + WEBVIEW2) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def program(pid):
    """The file name of a program that runs."""
    process = wintypes.HANDLE(kernel32.OpenProcess(0x1000, False, pid))                             # PROCESS_QUERY_LIMITED_INFORMATION
    name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    kernel32.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
    kernel32.CloseHandle(process)
    return Path(name.value).name.lower()


def other_window():
    """The window of another Mechdraw, or None."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(h, _):
        text, pid = ctypes.create_unicode_buffer(64), wintypes.DWORD()
        user32.GetWindowTextW(h, text, 64)
        if text.value == NAME and user32.IsWindowVisible(h):
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value != os.getpid() and program(pid.value) == program(os.getpid()):
                found.append(h)
        return True
    user32.EnumWindows(look, 0)
    return found[0] if found else None


def only_one(name=NAME, seconds=30):
    """Windows starts a program as often as somebody opens it. Two would show the same drawings and forget each other's settings, so the second one brings the window of
    the first to the front. Returns whether this one shall go on."""
    mutex = wintypes.HANDLE(kernel32.CreateMutexW(None, True, name))                                # stays until this process ends
    if ctypes.get_last_error() != 183:                                                              # ERROR_ALREADY_EXISTS
        return True
    end = time.time() + seconds                                                                     # the first one may still be starting, or on its way out
    while time.time() < end:
        h = other_window()
        if h:
            if user32.IsIconic(h):
                user32.ShowWindow(h, 9)                                                             # SW_RESTORE
            user32.SetForegroundWindow(h)
            return False
        if kernel32.WaitForSingleObject(mutex, 200) in (0, 0x80):                                   # it has ended: WAIT_OBJECT_0, WAIT_ABANDONED
            return True
    tell("Mechdraw is running already, but its window does not appear. End Mechdraw in the Task Manager, then start it again.")
    return False


def keep_place(window, file):
    """The window opens where it was closed, in the same size. The first time it opens in the middle of the screen: the toolkit asks for that too late."""
    from System import Func, Type                        # .NET, which the window toolkit has loaded
    from System.Drawing import Rectangle
    from System.Windows.Forms import FormStartPosition, FormWindowState, Screen
    place = []

    def put():
        window.native.Bounds = place[0]

    def before():
        form, edge = window.native, 8                    # a window has an edge that is not seen
        try:
            x, y, wide, high, full = json.loads(file.read_text(encoding="utf-8"))
            area = Screen.GetWorkingArea(Rectangle(x, y, wide, high))                               # of the nearest screen: the one of last time may be gone
        except (OSError, ValueError):
            area, wide, high, full = Screen.GetWorkingArea(form.Bounds), form.Width, form.Height, False
            x, y = area.Left + (area.Width - wide) // 2, area.Top + (area.Height - high) // 2
        wide, high = min(max(wide, form.MinimumSize.Width), area.Width + 2 * edge), min(max(high, form.MinimumSize.Height), area.Height + 2 * edge)
        place.append(Rectangle(max(area.Left - edge, min(x, area.Right + edge - wide)), max(area.Top, min(y, area.Bottom + edge - high)), wide, high))
        form.StartPosition = FormStartPosition.Manual
        put()
        if full:
            form.WindowState = FormWindowState.Maximized

    def shown():                                         # the toolkit may have changed the size for a screen with large text
        if window.native.WindowState == FormWindowState.Normal and window.native.Bounds != place[0]:
            window.native.Invoke(Func[Type](put))

    def closing():
        form = window.native
        b = form.Bounds if form.WindowState == FormWindowState.Normal else form.RestoreBounds
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps([b.X, b.Y, b.Width, b.Height, form.WindowState == FormWindowState.Maximized]), encoding="utf-8")
    window.events.before_show += before
    window.events.shown += shown
    window.events.closing += closing


def in_front(window):
    """For the check: the window stays on top, and nobody clicks into it by accident."""
    from System import Func, Type

    def fix():
        window.native.TopMost, window.native.Enabled = True, False
    window.native.Invoke(Func[Type](fix))


def picture(window, file):
    """What the window shows, also where something else covers it."""
    from System import Func, Type
    from System.Drawing import Bitmap, Graphics
    from System.Drawing.Imaging import ImageFormat

    def take():
        b = window.native.Bounds
        image = Bitmap(b.Width, b.Height)
        g = Graphics.FromImage(image)
        paper = g.GetHdc()
        user32.PrintWindow(wintypes.HWND(window.native.Handle.ToInt64()), wintypes.HDC(paper.ToInt64()), 2)          # PW_RENDERFULLCONTENT
        g.ReleaseHdc(paper)
        image.Save(str(file), ImageFormat.Png)
    window.native.Invoke(Func[Type](take))
