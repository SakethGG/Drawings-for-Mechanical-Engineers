"""Run geometry-kernel work in child processes: parallel, and safe against hangs and crashes.

Linux forks a child for every task; it already holds the shapes of its parent. Windows cannot fork, and on macOS a
fork is not safe, so there the tasks go to helper processes that stay alive between calls, and shapes travel in the
kernel's own binary format. MECHDRAW_START=spawn selects this second way on Linux too, for tests.
"""
from __future__ import annotations

import copyreg
import io
import multiprocessing as mp
import os
import signal
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from multiprocessing.connection import wait

from OCP import TopoDS as topods
from OCP.BinTools import BinTools
from OCP.gp import gp_Trsf

FORK = (os.environ.get("MECHDRAW_START") or ("fork" if sys.platform == "linux" else "spawn")) == "fork"
CONTEXT = mp.get_context("fork" if FORK else "spawn")
MOST = 8                                          # helper processes per process: each takes about 150 MB


# ------------------------------------------------------- shapes in pickles
def _read_shape(data):
    s = topods.TopoDS_Shape()
    BinTools.Read_s(s, io.BytesIO(data))
    return s


def _write_shape(s):
    b = io.BytesIO()
    BinTools.Write_s(s, b)
    return _read_shape, (b.getvalue(),)


def _read_trsf(*v):
    t = gp_Trsf()
    t.SetValues(*v)
    return t


for _t in ("Shape", "Compound", "CompSolid", "Solid", "Shell", "Face", "Wire", "Edge", "Vertex"):
    copyreg.pickle(getattr(topods, "TopoDS_" + _t), _write_shape)
copyreg.pickle(gp_Trsf, lambda t: (_read_trsf, tuple(t.Value(i, j) for i in (1, 2, 3) for j in (1, 2, 3, 4))))


# -------------------------------------------------------------------- tasks
def run_many(tasks, timeout=60, workers=None):
    """tasks: [(fn, args) or (fn, args, fallback_fn, fallback_args)]. Results come back in order.

    A task that times out, crashes or raises is retried with its fallback; without one, RuntimeError.
    Functions must live at the top of a module. Arguments and results must pickle; shapes do.
    """
    out = [None] * len(tasks)
    todo = [(i, 0) for i in range(len(tasks))][::-1]
    W = min(len(tasks), workers or max(2, (os.cpu_count() or 2) // 2))

    def failed(i, stage, why):
        if stage == 0 and len(tasks[i]) > 2:
            todo.append((i, 1))
        else:
            raise RuntimeError(f"{tasks[i][0].__name__} failed: {why}")
    (_forked if FORK else _helped)(tasks, todo, out, failed, timeout, W)
    return out


def _attempt(fn, args):
    try:
        return True, fn(*args)
    except BaseException as e:                    # the parent decides what a failure means
        return False, f"{type(e).__name__}: {e}"


def _child(conn, fn, args):
    r = _attempt(fn, args)
    try:
        conn.send(r)
    except Exception as e:
        conn.send((False, f"{type(e).__name__}: {e}"))
    finally:
        conn.close()
        os._exit(0)                               # skip kernel destructors: they are slow and may crash


def _forked(tasks, todo, out, failed, timeout, W):
    run = {}
    try:
        while todo or run:
            while todo and len(run) < W:
                i, stage = todo.pop()
                fn, args = tasks[i][2 * stage], tasks[i][2 * stage + 1]
                a, b = CONTEXT.Pipe(duplex=False)
                p = CONTEXT.Process(target=_child, args=(b, fn, args), daemon=True)
                p.start()
                b.close()
                run[a] = (p, i, stage, time.monotonic())
            for c in wait(list(run), timeout=0.25):
                p, i, stage, _ = run.pop(c)
                try:
                    ok, r = c.recv()
                except EOFError:                  # the child died without a word: a kernel crash
                    ok, r = False, "the geometry kernel crashed"
                c.close()
                p.join()
                if ok:
                    out[i] = r
                else:
                    failed(i, stage, r)
            for c, (p, i, stage, t0) in list(run.items()):
                if time.monotonic() - t0 > timeout * (1 + 2 * stage):
                    run.pop(c)
                    p.kill()
                    p.join()
                    c.close()
                    failed(i, stage, f"timed out after {timeout} s")
    finally:
        for c, (p, *_) in run.items():
            p.kill()
            c.close()


# ------------------------------------------------------------------ helpers
IDLE = []                                         # helpers waiting for the next call of run_many


class _Helper:
    def __init__(self):
        self.conn, b = CONTEXT.Pipe()
        self.p = CONTEXT.Process(target=_help, args=(b,), daemon=True)
        self.p.start()
        b.close()
        self.ready, self.job = False, None

    def started(self):
        """Its first message: empty, or why it cannot work."""
        try:
            why = self.conn.recv() if self.conn.poll() else "no answer"
        except (EOFError, OSError):
            why = "it ended at once"
        if why:
            raise RuntimeError(f"a helper process could not start: {why}")
        self.ready = True

    def give(self, i, stage, task):
        self.job = i, stage, time.monotonic()
        try:
            self.conn.send(task)
        except OSError:                           # it died while idle; the wait for its answer will say so
            pass

    def end(self):
        self.p.kill()
        self.p.join()
        self.conn.close()


def _help(conn):
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches every process of a console; the parent ends this one
    threading.stack_size(64 << 20)                # the kernel recurses deeply, and Windows gives it only 3 MB
    t = threading.Thread(target=_serve, args=(conn,))
    t.start()
    t.join()


def _serve(conn):
    """One task after the other, until the parent hangs up."""
    try:
        from . import projection, raster          # noqa: F401  the slow imports come before the first clock starts
        conn.send("")
        while True:
            try:
                fn, args = conn.recv()
            except (EOFError, OSError):
                break
            except Exception as e:                # the task did not survive the journey
                conn.send((False, f"{type(e).__name__}: {e}"))
                continue
            r = _attempt(fn, args)
            try:
                conn.send(r)
            except OSError:
                break
            except Exception as e:
                conn.send((False, f"{type(e).__name__}: {e}"))
    except Exception as e:
        conn.send(f"{type(e).__name__}: {e}")
    finally:
        os._exit(0)


def _helped(tasks, todo, out, failed, timeout, W):
    mine = []
    try:
        while todo or any(h.job for h in mine):
            while len(mine) < min(W, MOST, len(todo) + sum(h.job is not None for h in mine)):
                mine.append(IDLE.pop() if IDLE else _Helper())
            for h in mine:
                if todo and h.ready and not h.job:
                    i, stage = todo.pop()
                    h.give(i, stage, tasks[i][2 * stage:2 * stage + 2])
            for c in wait([h.conn for h in mine if h.job or not h.ready], timeout=0.25):
                h = next(h for h in mine if h.conn is c)
                if not h.ready:
                    h.started()
                    continue
                try:
                    r = c.recv()
                except (EOFError, OSError):       # it died without a word: a kernel crash
                    mine.remove(h)
                    h.end()
                    failed(*h.job[:2], "the geometry kernel crashed")
                    continue
                (i, stage, _), h.job = h.job, None
                if r[0]:
                    out[i] = r[1]
                else:
                    failed(i, stage, r[1])
            for h in [h for h in mine if h.job and time.monotonic() - h.job[2] > timeout * (1 + 2 * h.job[1])]:
                mine.remove(h)
                h.end()
                failed(*h.job[:2], f"timed out after {timeout} s")
            for h in mine:
                if not h.ready and not h.p.is_alive():
                    h.started()
    finally:
        for h in mine:
            if h.job or not h.p.is_alive():
                h.end()
            else:
                IDLE.append(h)


def release():
    """End the idle helpers and give their memory back."""
    while IDLE:
        IDLE.pop().end()


# ------------------------------------------------------------ whole sheets
def _limit(n):
    global MOST
    MOST = n


class Workers:
    """Processes that draw or write whole sheets, and may call run_many themselves.

    A kernel crash takes a pool down with everything in it. What was still open then runs again, each job in a pool
    of its own, so that only the job that crashes is lost.
    """

    def __init__(self, n):
        self.n, self.ex = n, None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.ex:
            self.ex.shutdown(cancel_futures=True)

    def _pool(self, n):
        return ProcessPoolExecutor(n, mp_context=CONTEXT, initializer=_limit, initargs=(max(1, (os.cpu_count() or 2) // n),))

    def run(self, tasks):
        """tasks: {key: (fn, *args)}. Yields (key, result or exception) in the order in which the results arrive."""
        self.ex = self.ex or self._pool(self.n)
        futs, lost = {}, []
        for key, task in tasks.items():
            try:
                futs[self.ex.submit(*task)] = key
            except BrokenProcessPool:
                lost.append(key)
        for f in as_completed(futs):
            e = f.exception()
            if isinstance(e, BrokenProcessPool):
                lost.append(futs[f])
            else:
                yield futs[f], e or f.result()
        if lost:
            self.ex.shutdown()
            self.ex = None
        for key in lost:
            with self._pool(1) as ex:
                f = ex.submit(*tasks[key])
                yield key, f.exception() or f.result()


def end_children_with_me():
    """Windows only: when this process ends, for whatever reason, the system ends everything it started.

    Elsewhere the caller does this through the process group.
    """
    if sys.platform != "win32":
        return
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = ctypes.c_void_p
    job = ctypes.c_void_p(k.CreateJobObjectW(None, None))
    info = (ctypes.c_uint32 * 36)()               # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 144 bytes
    info[4] = 0x2000                              # LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, info, ctypes.sizeof(info))
    k.AssignProcessToJobObject(job, ctypes.c_void_p(k.GetCurrentProcess()))      # the handle stays open until this process ends
