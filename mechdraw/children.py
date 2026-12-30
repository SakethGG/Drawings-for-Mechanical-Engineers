"""The programs that Mechdraw starts: none opens a window of its own, and each ends together with everything that it has started.

On a Mac and on Linux a process group does this. Windows has no such thing, so there a job object holds the program and all that it starts. It matters most
for Claude Code and Codex: what npm installs only starts the real program, which would go on working, and use the plan of the person, after a stop.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

WINDOWS = sys.platform == "win32"


def _kernel():
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    for name in ("CreateJobObjectW", "GetCurrentProcess", "OpenProcess", "GetConsoleWindow"):
        getattr(k, name).restype = ctypes.c_void_p
    return ctypes, k


def _job(pid=0):
    """Windows: a job object with the process pid in it, or this one. What is in it ends when its last handle is closed."""
    ctypes, k = _kernel()
    job = ctypes.c_void_p(k.CreateJobObjectW(None, None))
    info = (ctypes.c_uint32 * 36)()                      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 144 bytes
    info[4] = 0x2000                                     # LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, info, ctypes.sizeof(info))
    process = ctypes.c_void_p(k.OpenProcess(0x0101, False, pid) if pid else k.GetCurrentProcess())           # PROCESS_SET_QUOTA | PROCESS_TERMINATE
    k.AssignProcessToJobObject(job, process)
    if pid:
        k.CloseHandle(process)
    return k, job


class _Job:
    def __init__(self, pid):
        self.k, self.job = _job(pid)

    def end(self):
        """Comes back when nothing of it runs any more. Its files and its folder are free a moment later, see files.take_away."""
        self.k.TerminateJobObject(self.job, 1)
        for _ in range(200):
            if not self.left():
                break
            time.sleep(0.01)

    def left(self):
        """How many programs are in it."""
        import ctypes
        count = (ctypes.c_uint32 * 12)()                 # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, 48 bytes
        self.k.QueryInformationJobObject(self.job, 1, count, ctypes.sizeof(count), None)
        return count[10]                                 # ActiveProcesses

    def __del__(self):
        self.k.CloseHandle(self.job)


def end_children_with_me():
    """Windows only: when this process ends, for whatever reason, the system ends everything it started. Elsewhere whoever has started this process does that, see `end`."""
    if WINDOWS:
        _job()                                           # the handle stays open until this process ends


def unseen():
    """For subprocess and asyncio. Windows opens a black window for a program like Python when its parent has no console to share, as in the application."""
    return dict(creationflags=subprocess.CREATE_NO_WINDOW) if WINDOWS and not _kernel()[1].GetConsoleWindow() else {}


def apart():
    """The same for a program that `end` shall end with all that it has started. It needs `hold` right after its start."""
    return dict(start_new_session=True, **unseen())


def hold(p):
    if WINDOWS:
        p.job = _Job(p.pid)
    return p


def end(p, politely=False):
    """Ends a program that was started with `apart`, and everything it has started. politely: it may clean up first. Windows does not know this."""
    if WINDOWS:
        return p.job.end()
    try:
        os.killpg(p.pid, signal.SIGTERM if politely else signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def left(p):
    """Whether something of a program that was started with `apart` still runs, be it only what it has started."""
    if WINDOWS:
        return bool(p.job.left())
    try:
        os.killpg(p.pid, 0)
        return True
    except (ProcessLookupError, PermissionError):        # a Mac says the second when all of it has ended just now
        return False


def run(cmd, timeout, **more):
    """subprocess.run with what the program writes, as text. On Windows something that it has started would keep the pipes open after the time is up, so there all of it ends."""
    text = dict(encoding="utf-8", errors="replace")
    if not WINDOWS:
        return subprocess.run(cmd, timeout=timeout, capture_output=True, **text, **more)
    given = more.pop("input", None)
    with hold(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **text, **unseen(), **({} if given is None else dict(stdin=subprocess.PIPE)), **more)) as p:
        try:
            out, err = p.communicate(given, timeout)
        finally:
            end(p)
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)
