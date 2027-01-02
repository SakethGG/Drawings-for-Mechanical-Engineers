"""Web interface: upload a STEP file, choose options, watch the progress, browse, change and download the set, let an AI model
build the parts again from their sheets, let it review the set, and decide about what it suggests.

Every job is a folder (input.step, parts.json, model.json.gz, options.json, out/, job.json), so results survive
a restart. What was opened in the CAD Viewer is a job too: its file may have another format, and only a STEP file with solids can be drawn. Geometry work runs in child processes: a bad file can crash a child but not the server.

There is no login. The server listens on 127.0.0.1 unless told otherwise; put it behind your own
authentication before you expose it. What uses an API key or the plan of a person works only on the computer that runs the server.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import math
import mimetypes
import os
import re
import secrets
import shlex
import shutil
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__, approval, children, edit, rebuild, viewer
from ..ai import programs
from ..ai.programs import PROGRAMS
from ..ai.providers import OWN_ADDRESS, PROVIDERS, AIError, connect
from ..files import put_in_place, take_away
from ..standards import ANSI_SERIES, DENSITY, ISO_SERIES, SCALES, SHEETS, Options, scale_text
from . import assistant, keys, tools

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                                   # the folder that holds the mechdraw package
DATA = Path(os.environ.get("MECHDRAW_DATA", ROOT / "data")).resolve()
WORK = Path(os.environ.get("MECHDRAW_WORK", ROOT)).resolve()             # where an AI tool of the person's own starts: with AGENTS.md, the skill and a .venv
WINDOW = None                                            # the window of the application, when the page is shown in one: see desktop.py
MAX_BYTES = int(float(os.environ.get("MECHDRAW_MAX_MB", "300")) * 1024 * 1024)
KEEP_HOURS = float(os.environ.get("MECHDRAW_KEEP_HOURS", "168"))
REVIEW_LIMIT = float(os.environ.get("MECHDRAW_REVIEW_SECONDS", "7200"))     # also for a rebuild
APART_LIMIT = float(os.environ.get("MECHDRAW_APART_SECONDS", "120"))         # to find out how a model comes apart
READ_LIMIT = float(os.environ.get("MECHDRAW_READ_SECONDS", "600"))
DRAW_LIMIT = float(os.environ.get("MECHDRAW_DRAW_SECONDS", "3600"))
EXAMPLES = {"bearing_unit": ("Bearing unit", ROOT / "examples" / "bearing_unit.step"),
            "bracket_vise": ("Bracket and clamp jaw", ROOT / "examples" / "bracket_vise.step")}
KEPT = (approval.FILE, rebuild.FILE, edit.FILE)          # outlive the drawings: what was decided, which sheets were tested, and what was changed by hand
ON_A_SET = {"review": "reviewing", "rebuild": "rebuilding", "compare": "comparing", "sheet": "redrawing"}     # tasks on a finished set, which stays whatever happens
NEXT = "options.next.json"                               # options that become the ones of the job when the drawing has worked
JOB_ID = re.compile(r"[A-Za-z0-9_-]{16}")
PROGRESS = re.compile(r"\s*(\d+)%\s+(.*)")
SLOTS = asyncio.Semaphore(int(os.environ.get("MECHDRAW_JOBS", "1")))
LOOKS = asyncio.Semaphore(2)                             # to open a model in the CAD Viewer takes seconds, so it does not wait for a set that is being drawn
RUNNING: dict[str, asyncio.subprocess.Process | None] = {}
APART: dict[str, asyncio.Task] = {}                      # models that are being taken apart for the CAD Viewer
CANCELLED: set[str] = set()
GONE: set[str] = set()                                   # deleted by the person
TASKS: set = set()
LOCK = threading.Lock()                                  # one thread at a time in the job.json files

for _ext, _type in ((".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"), (".woff2", "font/woff2")):
    mimetypes.add_type(_type, _ext)                      # Windows takes these from its registry, where other programs change them


# --------------------------------------------------------------------- jobs
def folder(jid):
    if not JOB_ID.fullmatch(jid) or not (DATA / jid / "job.json").is_file():
        raise HTTPException(404, "This drawing job does not exist any more")
    return DATA / jid


def read(d):
    with LOCK:
        return json.loads((d / "job.json").read_text(encoding="utf-8"))


def save(d, new=False, **change):
    """Change some fields of a job. A job that was deleted in the meantime stays deleted: FileNotFoundError."""
    f, t = d / "job.json", d / "job.json.tmp"
    with LOCK:
        j = {} if new else json.loads(f.read_text(encoding="utf-8"))
        j.update(change)
        t.write_text(json.dumps(j), encoding="utf-8")
        put_in_place(t, f)
    return j


async def child(jid, args, limit, env=None):
    """Run one module in its own process group, feeding its progress lines into job.json. Returns (exit code, last error)."""
    d = DATA / jid
    p = children.hold(await asyncio.create_subprocess_exec(
        sys.executable, "-m", *args, cwd=ROOT, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE, env={**os.environ, "PYTHONUTF8": "1", **(env or {})}, limit=1 << 20, **children.apart()))
    RUNNING[jid] = p
    err = ""

    async def follow():
        nonlocal err
        with open(d / "log.txt", "a", encoding="utf-8") as log:
            async for raw in p.stderr:
                line = raw.decode("utf-8", "replace").rstrip()
                log.write(line + "\n")
                m = PROGRESS.match(line)
                if m:
                    save(d, progress=int(m[1]) / 100, message=m[2])
                elif line.startswith("error: "):
                    err = line[7:]
        await p.wait()
    try:
        await asyncio.wait_for(follow(), limit)
    except asyncio.TimeoutError:
        err = f"Stopped after {limit / 60:.0f} minutes. Try fewer sheets or a simplified assembly."
    finally:
        kill(p)
        RUNNING[jid] = None
    return p.returncode, err


def kill(p):
    """End a child and everything it started."""
    if p and p.returncode is None:
        children.end(p)


async def run(jid, kind, ai=None):
    """kind: read, draw or one of ON_A_SET. ai: the choices for a review or a rebuild, with the key. It goes to the child process only, by its environment.
    For a single sheet it holds the part. card: the change from the chat that is carried out by this. wish: who builds the parts again when the set is drawn."""
    d, then = DATA / jid, None
    try:
        async with LOOKS if kind == "read" and read(d).get("view") else SLOTS:
            if not d.exists() or jid in CANCELLED:
                return
            j = read(d)
            name, model, out, options = j["name"], str(d / "input.step"), str(d / "out"), str(d / "options.json")
            if kind == "read":
                save(d, state="reading", progress=0.05, message="Reading the file")
                code, err = await child(jid, ["mechdraw.web.worker", str(d), "view" if j.get("view") else "draw", name], READ_LIMIT)
                good = code == 0 and (d / "parts.json").exists()
                after = "ready"
            elif kind in ON_A_SET:
                save(d, state=ON_A_SET[kind], progress=0.01, message="Starting")
                args = {"review": ["review", model, "-o", out, "-c", options, "--name", name], "rebuild": ["rebuild", model, "-o", out],
                        "compare": ["rebuild", model, "-o", out, "--hand-in", str(readers_of(jid)), "--by", "Your own AI tool"],
                        "sheet": ["draw", model, "-o", out, "-c", str(d / NEXT), "--name", name, "--keep", "--only", (ai or {}).get("part", "")]}[kind]
                more = [f"--{k}={ai[v]}" for k, v in (("provider", "provider"), ("model", "model"), ("base-url", "base_url"), ("note", "note")) if ai.get(v)] if ai else []
                started = time.time() - 2
                code, err = await child(jid, ["mechdraw", *args, *more, *(f"--part={p}" for p in (ai or {}).get("parts") or ())],
                                        DRAW_LIMIT if kind == "sheet" else REVIEW_LIMIT, {PROVIDERS[ai["provider"]]["env"]: ai["key"]} if ai and ai.get("key") else None)
                if not d.exists() or jid in CANCELLED:
                    return
                found = d / "out" / ("manifest.json" if kind == "sheet" else rebuild.FILE)
                if not (code == 0 or kind != "review" and code == 1 and found.is_file() and found.stat().st_mtime > started):      # 1: a sheet gave another part
                    err = err or "It stopped. See log.txt in the job folder."
                elif kind == "sheet":                    # the sheet is there, so its plan holds from now on
                    (d / NEXT).replace(d / "options.json")
                    if (ai or {}).get("card"):
                        assistant.mark(d, ai["card"], "accepted")
                save(d, state="done", progress=1, message="", error=err)         # the drawings are still there
                return
            else:
                save(d, state="drawing", progress=0.01, message="Starting")
                kept = {n: (d / "out" / n).read_bytes() for n in KEPT if (d / "out" / n).is_file()}
                shutil.rmtree(d / "out", ignore_errors=True)
                for n, data in kept.items():
                    (d / "out").mkdir(exist_ok=True)
                    (d / "out" / n).write_bytes(data)
                code, err = await child(jid, ["mechdraw", "draw", model, "-o", out, "-c", options, "--name", name], DRAW_LIMIT)
                good = code in (0, 1) and (d / "out" / "manifest.json").exists()       # 1: drawn, with findings
                after = "done"
            if not d.exists() or jid in CANCELLED:
                return
            if good:
                if (ai or {}).get("card"):
                    assistant.mark(d, ai["card"], "accepted")
                then, why = await granted(d, (ai or {}).get("wish"))
                if jid in CANCELLED:
                    return
                if then:
                    save(d, state="queued", task="rebuild", progress=0, message="Waiting for a free slot", error="")
                else:
                    save(d, state=after, progress=1, message="", error=why, **(dict(task="rebuild") if why else {}))
            else:
                save(d, state="failed", error=err or "The geometry kernel could not process this file. See log.txt in the job folder.")
    except Exception as e:                               # never leave a job spinning
        if (d / "job.json").exists():
            save(d, state="failed", error=f"{type(e).__name__}: {e}")
    finally:
        RUNNING.pop(jid, None)
        stopped = jid in CANCELLED
        CANCELLED.discard(jid)
        if jid in GONE:                                  # deleted while it ran
            remove(d)
        elif then and not stopped:
            start(jid, "rebuild", then)


def readers_of(jid):
    """What an AI tool of the person's own gets to read. It lies outside of the job and of this project, so that nothing next to it gives the answer away."""
    return keys.file().parent / "readers" / jid


def remove(d):
    take_away(d)
    take_away(readers_of(d.name))


def start(jid, kind, ai=None):
    RUNNING[jid] = None
    t = asyncio.create_task(run(jid, kind, ai))
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)


async def housekeeping():
    while True:
        for d in DATA.iterdir():
            f = d / "job.json"
            last, hours = (when(d), KEEP_HOURS) if f.exists() else (d.stat().st_mtime, 24)          # without job.json: what is left of a deleted job
            if JOB_ID.fullmatch(d.name) and d.name not in RUNNING and d.name not in assistant.WORKING and time.time() - last > hours * 3600:
                remove(d)
        await asyncio.sleep(3600)


def when(d):
    """The last change of a job, or the last word about it in the chat, in seconds since 1970."""
    return max((f.stat().st_mtime for f in (d / "job.json", d / "out" / "manifest.json", d / tools.CHAT / "chat.json") if f.is_file()), default=time.time())


@asynccontextmanager
async def lifespan(app):
    DATA.mkdir(parents=True, exist_ok=True)
    for d in DATA.iterdir():                             # jobs cut off by a restart
        if JOB_ID.fullmatch(d.name) and (d / "job.json").exists() and read(d).get("state") in ("queued", "reading", "drawing", *ON_A_SET.values()):
            save(d, state="done" if read(d).get("task") in ON_A_SET else "failed", error="The server was restarted while this job was running. Start it again.")
    t = asyncio.create_task(housekeeping())
    yield
    for q in (t, *APART.values()):
        q.cancel()
    await assistant.stop_all()
    for p in RUNNING.values():
        kill(p)


app = FastAPI(title="Mechdraw", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(GZipMiddleware, minimum_size=2000)


@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    if not request.url.path.startswith("/api/docs"):
        r.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
                                                "object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
    if not request.url.path.startswith("/api/"):         # after an update the files of the page have to fit together, so a browser asks each time. What has not changed is not sent again
        r.headers["Cache-Control"] = "no-cache"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    return r


def at_home(request):
    """Is this the computer that runs the server? Other computers have another address, and a trick with DNS shows in the host name."""
    here = ("127.0.0.1", "::1", "localhost")
    return bool(request.client) and request.client.host in here and request.url.hostname in here


def local(request: Request):
    """A key or a plan costs money, and paths and the list of drawings are private. So this answers only to the page itself, on the computer that runs the server:
    other web pages cannot send this header."""
    if not at_home(request) or request.headers.get("x-mechdraw") != "1":
        raise HTTPException(403, "This is only possible on the computer that runs Mechdraw, at http://127.0.0.1 or http://localhost")


# ---------------------------------------------------------------------- API
@app.get("/api/meta")
def meta(request: Request):
    """Everything the form needs, so the choices live in standards.py only. at_home: whether the page may offer what `local` allows."""
    return dict(version=__version__, sheets={k: SHEETS[k] for k in ISO_SERIES + ANSI_SERIES}, iso=ISO_SERIES, ansi=ANSI_SERIES,
                scales=[scale_text(s) for s in SCALES], defaults=Options().to_dict(), max_mb=MAX_BYTES // (1024 * 1024),
                materials=["ALUMINIUM 6061-T6", "ALUMINIUM 7075-T6", "STEEL S235", "STEEL S355", "STEEL C45 (1045)", "STEEL 42CRMO4 (4140)",
                           "STAINLESS STEEL 304", "STAINLESS STEEL 316", "CAST IRON EN-GJL-250", "BRASS", "BRONZE", "COPPER",
                           "TITANIUM TI-6AL-4V", "ABS", "PLA", "PETG", "NYLON PA12", "POM (DELRIN)", "PEEK", "POLYCARBONATE", "RUBBER"],
                weighed=sorted(DENSITY), keep_hours=KEEP_HOURS if math.isfinite(KEEP_HOURS) else None, app=bool(WINDOW), at_home=at_home(request),
                viewer=list(viewer.FORMATS), examples=[dict(id=k, name=n) for k, (n, p) in EXAMPLES.items() if p.exists()])


@app.post("/api/jobs", status_code=201)
async def create(file: UploadFile | None = File(None), example: str = Form(""), view: bool = Form(False)):
    """view: only to look at it, in the CAD Viewer. That opens more formats than can be drawn."""
    jid = secrets.token_urlsafe(12)
    d = DATA / jid
    if example:
        if example not in EXAMPLES:
            raise HTTPException(404, "Unknown example")
        name, src = EXAMPLES[example]
        d.mkdir(parents=True)
        shutil.copyfile(src, d / "input.step")
        fname = src.name
    else:
        if file is None or not file.filename:
            raise HTTPException(422, "Choose a file first")
        fname = Path(file.filename.replace("\\", "/")).name[:120]
        ending = Path(fname).suffix.lower()
        step = ending in (".step", ".stp")
        if view and (why := viewer.refused(fname)):
            raise HTTPException(415, why)
        if not view and not step:
            raise HTTPException(415, "Only STEP files (.step, .stp) can be read. In your CAD program, use Save As or Export and choose STEP AP214 or AP242.")
        d.mkdir(parents=True)
        size = 0
        try:
            with open(d / ("input.step" if step else "input" + ending), "wb") as out:
                while chunk := await file.read(1 << 20):
                    if step and not size and b"ISO-10303-21" not in chunk[:4096]:
                        raise HTTPException(415, "This file has a STEP extension, but its content is not a STEP file.")
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(413, f"The file is larger than the {MAX_BYTES // (1024 * 1024)} MB limit")
                    out.write(chunk)
            if not size:
                raise HTTPException(422, "The file is empty")
        except HTTPException:
            shutil.rmtree(d, ignore_errors=True)
            raise
        name = re.sub(r"[_\s]+", " ", Path(fname).stem).strip()[:60] or "Assembly"
    save(d, True, id=jid, name=name, file=fname, view=view, created=time.time(), state="queued", progress=0, message="Waiting for a free slot", error="")
    start(jid, "read")
    return status(jid)


@app.get("/api/jobs", dependencies=[Depends(local)])
def jobs():
    """What has been drawn on this computer, the last change first. Whoever knows the id of a job can open it, so other computers get no list."""
    out = []
    for d in DATA.iterdir():
        try:
            if JOB_ID.fullmatch(d.name) and (d / "job.json").is_file():
                j, n = read(d), sorted(p.name for p in (d / "out" / "png").glob("*.png"))
                out.append({k: j.get(k) for k in ("id", "name", "file", "state", "view")} | dict(changed=when(d), sheets=len(n), picture=f"png/{n[0]}" if n else None))
        except (OSError, ValueError):                    # just being deleted
            continue
    return sorted(out, key=lambda j: -j["changed"])


@app.get("/api/jobs/{jid}")
def status(jid: str):
    d = folder(jid)
    j = read(d)
    for key, f in (("model", d / "parts.json"), ("result", d / "out" / "manifest.json"), ("options", d / "options.json")):
        if f.exists() and not (key == "result" and j["state"] != "done"):
            j[key] = json.loads(f.read_text(encoding="utf-8"))
    j["editable"] = "result" in j and edit.editable(d / "out")
    j["outdated"] = "result" in j and approval.outdated(j["result"])
    if "result" in j and (d / "out" / approval.FILE).is_file():
        j["review"] = shown(approval.load(d / "out"), j["result"])
    if "result" in j:
        j["testable"] = all("words" in s for s in j["result"]["sheets"])
        for s in j["result"]["sheets"]:
            s.pop("words", None)                         # only for the test, and much to send
        j["rebuild"] = {p: {k: v for k, v in r.items() if k != "steps"} for p, r in rebuild.load(d / "out").items()}
        if j["testable"] and readers_of(jid).is_dir():
            j["readers"] = rebuild.waiting(d / "out", readers_of(jid))
    return j


def shown(review, man):
    return review | dict(pending=approval.pending(review, man))


@app.get("/api/jobs/{jid}/model")
def model(jid: str):
    f = folder(jid) / "model.json.gz"
    if not f.exists():
        raise HTTPException(404, "The 3D preview is not ready")
    return FileResponse(f, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "private, max-age=86400"})


@app.get("/api/jobs/{jid}/apart")
async def apart(jid: str):
    """How far each instance of the model moves when it is taken apart, for the CAD Viewer: {"offsets": [[x, y, z]]}, or null when it has too many parts.
    The first time this takes a moment, because the real order of taking it apart is worked out."""
    d = folder(jid)
    if not (d / "model.json.gz").is_file() or not (d / "parts.json").is_file():
        raise HTTPException(404, "The 3D preview is not ready")
    f = d / "explode.json"
    if not f.is_file():
        if jid not in APART:
            APART[jid] = t = asyncio.create_task(take_apart(d))
            t.add_done_callback(lambda _: APART.pop(jid, None))
        await asyncio.shield(APART[jid])                 # a page that is closed does not stop it: the next one gets the result
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except OSError:                                      # it did not work, or the job was deleted
        return dict(offsets=None)


async def take_apart(d):
    """Runs next to the drawings, which have a queue of their own. Whatever goes wrong, the page has another way to pull a model apart."""
    p = children.hold(await asyncio.create_subprocess_exec(sys.executable, "-m", "mechdraw.web.worker", str(d), "apart", cwd=ROOT, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                                                           stderr=asyncio.subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"}, **children.apart()))
    try:
        await asyncio.wait_for(p.wait(), APART_LIMIT)
    except asyncio.TimeoutError:
        with contextlib.suppress(OSError):               # so that nobody waits for it again
            (d / "explode.json").write_text('{"offsets": null}', encoding="utf-8")
    finally:
        kill(p)


def wished(request: Request, rebuild_by: str = Query("", max_length=40), rebuild_model: str = Query("", max_length=200), rebuild_url: str = Query("", max_length=300)):
    """What shall follow as soon as a set is drawn. ?rebuild_by=codex: that program, or a service with a key, builds the parts again from the new sheets."""
    if not rebuild_by:
        return None
    local(request)
    if rebuild_by not in PROVIDERS:
        raise HTTPException(422, "Choose a provider")
    return dict(provider=rebuild_by, model=rebuild_model.strip(), base_url=rebuild_url.strip())


@app.post("/api/jobs/{jid}/draw", status_code=202)
async def draw(jid: str, request: Request, wish: dict | None = Depends(wished)):
    d = folder(jid)
    if jid in RUNNING:
        raise HTTPException(409, "This job is still running")
    if not (d / "parts.json").exists():
        raise HTTPException(409, "The STEP file has not been read yet")
    if not json.loads((d / "parts.json").read_text(encoding="utf-8")).get("drawable", True):
        raise HTTPException(409, "Drawings need the solid bodies of a STEP file. This file can only be looked at")
    raw = await request.body()
    if len(raw) > 1 << 20:
        raise HTTPException(413, "The options are too large")
    try:
        opts = Options.from_dict(json.loads(raw or b"{}"))
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    return redraw(jid, d, opts.to_dict(), wish)


def redraw(jid, d, options, wish=None, card=""):
    (d / "options.json").write_text(json.dumps(options, indent=2), encoding="utf-8")
    save(d, state="queued", task="draw", progress=0, message="Waiting for a free slot", error="")
    start(jid, "draw", dict(card=card, wish=wish))
    return JSONResponse(status(jid), 202)


@app.post("/api/jobs/{jid}/cancel")
def cancel(jid: str):
    d = folder(jid)
    if jid in RUNNING:
        j = read(d)
        if j.get("task") in ("sheet", "edit") and j.get("progress", 0) > 0.8:
            raise HTTPException(409, "The files are being written. This takes a moment only")
        CANCELLED.add(jid)
        kill(RUNNING.get(jid))
        save(d, message="", state="done" if read(d).get("task") in ON_A_SET else "ready" if (d / "parts.json").exists() else "failed", progress=0, error="Cancelled")
    return status(jid)


@app.delete("/api/jobs/{jid}", status_code=204)
def delete(jid: str):
    d = folder(jid)
    GONE.add(jid)
    if jid in RUNNING:
        CANCELLED.add(jid)
        kill(RUNNING.get(jid))
    assistant.drop(jid)
    with LOCK:                                           # nobody changes it from now on, see save
        take_away(d / "job.json")
    remove(d)


# ------------------------------------------------------------ changes by hand
def set_of(jid):
    """The folder of a finished set that nothing is working on."""
    d = folder(jid)
    if jid in RUNNING:
        raise HTTPException(409, "This job is still running")
    if not (d / "out" / "manifest.json").is_file():
        raise HTTPException(409, "Draw the set first")
    return d


async def changes_of(request, *keys):
    raw = await request.body()
    try:
        b = json.loads(raw or b"{}") if len(raw) <= 1 << 21 else None
    except ValueError:
        b = None
    if not isinstance(b, dict) or set(b) - set(keys) or any(not isinstance(v, dict) for v in b.values()):
        raise HTTPException(422, "The request cannot be read")
    return b


def told(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/jobs/{jid}/sheets/{page}")
def open_sheet(jid: str, page: int):
    """One sheet in pieces that can be picked up."""
    from . import editor
    return told(editor.opened, set_of(jid) / "out", page)


@app.post("/api/jobs/{jid}/sheets/{page}/try")
async def try_sheet(jid: str, page: int, request: Request):
    """The same pieces with these changes: {"change": {"changes": {}, "added": []}, "options": {}}. Nothing is saved."""
    from . import editor
    d, b = set_of(jid), await changes_of(request, "change", "options")
    return await run_in_threadpool(told, editor.tried, d / "out", page, b.get("change") or {}, b.get("options"))


@app.post("/api/jobs/{jid}/edits")
async def save_edits(jid: str, request: Request):
    """Writes the set with these changes: {"sheets": {key: change}, "options": {}}. Sheets that are not named keep the changes that they have."""
    from . import editor
    d, b = set_of(jid), await changes_of(request, "sheets", "options")
    edits, options = await run_in_threadpool(told, editor.draft, d / "out", b.get("sheets") or {}, b.get("options"))
    if jid in RUNNING:
        raise HTTPException(409, "This job is still running")
    RUNNING[jid] = None
    try:
        (d / NEXT).write_text(json.dumps(options, indent=2), encoding="utf-8")
        (d / "edits.next.json").write_text(json.dumps(edits, ensure_ascii=False), encoding="utf-8")
        before = (d / "out" / "manifest.json").stat().st_mtime_ns
        code, err = await child(jid, ["mechdraw", "edit", str(d / "out"), "--changes", str(d / "edits.next.json"), "-c", str(d / NEXT)], DRAW_LIMIT)
        if code not in (0, 1) or (d / "out" / "manifest.json").stat().st_mtime_ns == before:
            raise HTTPException(500, err or "The changes could not be written. See log.txt in the job folder.")
        (d / NEXT).replace(d / "options.json")
        (d / "edits.next.json").unlink(missing_ok=True)
        save(d, state="done", task="edit", progress=1, message="", error="")
    finally:
        RUNNING.pop(jid, None)
    return await run_in_threadpool(status, jid)


PLANNED = ("views", "section", "scale", "auxiliary", "front", "up")


@app.post("/api/jobs/{jid}/sheets/{page}/plan", status_code=202)
async def plan_sheet(jid: str, page: int, request: Request):
    """Draws one detail sheet again with other views, another scale or section: {"plan": {"views": ["top"], "scale": null}}. null: automatic again."""
    d, b = set_of(jid), await changes_of(request, "plan")
    man = json.loads((d / "out" / "manifest.json").read_text(encoding="utf-8"))
    row = next((s for s in man["sheets"] if s["page"] == page and s.get("part")), None)
    if not row or not edit.editable(d / "out"):
        raise HTTPException(422, "Only a detail sheet has a plan of its own")
    plan = b.get("plan") or {}
    if set(plan) - set(PLANNED):
        raise HTTPException(422, f"This can be planned here: {', '.join(PLANNED)}")
    options = man["options"]
    own = options["parts"].setdefault(row["part"], {})
    own["plan"] = {k: v for k, v in ((own.get("plan") or {}) | plan).items() if v is not None}
    told(Options.from_dict, options)
    return redraw_sheet(jid, d, options, row["part"])


def redraw_sheet(jid, d, options, part, card=""):
    (d / NEXT).write_text(json.dumps(options, indent=2), encoding="utf-8")
    save(d, state="queued", task="sheet", progress=0, message="Waiting for a free slot", error="")
    start(jid, "sheet", dict(part=part, card=card))
    return JSONResponse(status(jid), 202)


# ------------------------------------------------- AI: rebuild and review
async def body_of(request, **fields):
    """The JSON object of a request with these text fields. The value here is the longest text that is allowed."""
    raw = await request.body()
    try:
        b = json.loads(raw or b"{}") if len(raw) <= 1 << 16 else None
    except ValueError:
        b = None
    if not isinstance(b, dict) or any(not isinstance(b.get(k, ""), str) or len(b.get(k, "")) > n for k, n in fields.items()):
        raise HTTPException(422, "The request cannot be read")
    if b.get("provider") not in PROVIDERS:
        raise HTTPException(422, "Choose a provider")
    return {k: b.get(k, "").strip() for k in fields} | dict(provider=b["provider"], remember=b.get("remember") is True)


def drawn(d):
    """The manifest of a set that can be reviewed."""
    if not (d / "out" / "manifest.json").is_file():
        raise HTTPException(409, "Draw the set first")
    try:
        return approval.manifest(d / "out")
    except ValueError as e:
        raise HTTPException(409, str(e))


def finished(jid):
    d = folder(jid)
    if jid in RUNNING:
        raise HTTPException(409, "This job is still running")
    drawn(d)
    return d


@app.get("/api/ai", dependencies=[Depends(local)])
def ai_here(check: bool = False):
    """Who can do AI work on this computer: a program that is signed in with a plan of the person, or a service with a key.
    rebuild: the fewest and most questions for one sheet. check: look again whether the programs are installed and signed in."""
    from ..ai import rebuilder
    have = keys.known()
    return dict(programs=programs.known(check), providers=[dict(id=k, name=p["name"], keys=p["keys"], model=p["model"], base_url=p["base_url"], own_address=k in OWN_ADDRESS, key=have.get(k, ""))
                                                           for k, p in PROVIDERS.items() if k not in PROGRAMS], rebuild=dict(requests=rebuilder.QUESTIONS))


@app.get("/api/jobs/{jid}/ai", dependencies=[Depends(local)])
def ai_ways(jid: str, check: bool = False):
    """The same for a set that is drawn, with what a review of it takes: the number of questions, or the text for a tool of their own in a terminal."""
    from ..ai import agents
    d = folder(jid)
    man = drawn(d)
    at = lambda name: (d / name).relative_to(WORK).as_posix() if d.is_relative_to(WORK) else (d / name).as_posix()
    task = (f"Review a set of drawings with the skill in .claude/skills/cad-drawings/SKILL.md, section Review for approval. The drawings are in {at('out')}, the model is "
            f"{at('input.step')} and the options are {at('options.json')}. Work out which views, which tolerances and which decisions of a person each part needs, and file "
            f"everything with mechdraw suggest {at('out')} FILE. Do not draw into {at('out')} and do not approve anything. I decide on the web page.")
    return ai_here(check) | dict(review=dict(requests=agents.requests_needed(man), one=agents.requests_needed(man, 1), **typed(WORK, task)))


def typed(where, task):
    """What the person pastes into a terminal."""
    quote = (lambda t: f'"{t}"') if sys.platform == "win32" else shlex.quote
    return dict(task=task, commands=[dict(name=n, text=f"cd {quote(str(where))}\n{c} {quote(task)}") for n, c in (("Claude Code", "claude"), ("Codex", "codex"))])


@app.post("/api/ai/models", dependencies=[Depends(local)])
async def ai_models(request: Request):
    """Tries a key by asking for the list of models. A key that works is kept in memory."""
    b = await body_of(request, key=400, base_url=300)
    try:
        ai = connect(b["provider"], "", b["key"] or keys.find(b["provider"], b["base_url"])[0], b["base_url"])
        names = await run_in_threadpool(ai.models)
    except AIError as e:
        raise HTTPException(422, str(e))
    if b["key"]:
        keys.keep(b["provider"], b["base_url"], b["key"], b["remember"])
    return dict(models=names, default=ai.model if ai.model in names else "", key=keys.find(b["provider"], b["base_url"])[1])


@app.post("/api/ai/forget", status_code=204, dependencies=[Depends(local)])
async def ai_forget(request: Request):
    b = await body_of(request, base_url=300)
    keys.forget(b["provider"], b["base_url"])


@app.post("/api/jobs/{jid}/review", status_code=202, dependencies=[Depends(local)])
async def review(jid: str, request: Request):
    """A model looks at the set and suggests views and tolerances. parts: ids with commas between them, or nothing for all."""
    b = await body_of(request, model=200, base_url=300, note=1500, parts=4000)
    d = finished(jid)
    return await ask(jid, d, "review", b, [s["part"] for s in drawn(d)["sheets"] if s.get("part")])


@app.post("/api/jobs/{jid}/rebuild", status_code=202, dependencies=[Depends(local)])
async def rebuild_(jid: str, request: Request):
    """A model builds the parts again from their sheets. parts: ids with commas between them, or nothing for all."""
    b = await body_of(request, model=200, base_url=300, parts=4000)
    d = finished(jid)
    return await ask(jid, d, "rebuild", b, testable(d))


def testable(d):
    """The parts with a detail sheet, in a set that can be tested."""
    try:
        have = [s["part"] for s in rebuild.manifest(d / "out")["sheets"] if s.get("part")]
    except ValueError as e:
        raise HTTPException(409, str(e))
    if not have:
        raise HTTPException(409, "There is no detail sheet to rebuild. Draw the parts first")
    return have


def unproven(d):
    """The parts whose sheet has not given the same part yet. A sheet that has not changed since keeps its result."""
    got = rebuild.load(d / "out")
    return [s["part"] for s in rebuild.manifest(d / "out")["sheets"] if s.get("part") and not (got.get(s["part"], {}).get("valid") and got[s["part"]]["state"] == "passed")]


@app.post("/api/jobs/{jid}/readers", dependencies=[Depends(local)])
async def readers(jid: str, again: bool = False, parts: str = ""):
    """Puts the sheets where an AI tool of the person's own can read them, and nothing else. What it has written stays, unless the sheet has changed.
    again: throw it away. parts: ids with commas between them, or nothing for all."""
    d, box = finished(jid), readers_of(jid)
    have = testable(d)
    if set(filter(None, parts.split(","))) - set(have):
        raise HTTPException(422, "There is no such detail sheet")
    have, got = [p for p in have if not parts or p in parts.split(",")], rebuild.waiting(d / "out", box)
    ask_for = have if again else [p for p in have if got.get(p, "old") == "old"]
    if ask_for:
        box.mkdir(parents=True, exist_ok=True, mode=0o700)
        p = await asyncio.create_subprocess_exec(sys.executable, "-m", "mechdraw", "rebuild", str(d / "input.step"), "-o", str(d / "out"), "--hand-out", str(box), *(f"--part={q}" for q in ask_for),
                                                 cwd=ROOT, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE, env={**os.environ, "PYTHONUTF8": "1"}, **children.unseen())
        try:
            err = (await asyncio.wait_for(p.communicate(), 300))[1].decode("utf-8", "replace").strip()
        finally:
            if p.returncode is None:
                p.kill()
        if p.returncode:
            raise HTTPException(500, (err.splitlines() or ["The sheets could not be prepared"])[-1].removeprefix("error: "))
    task = ("Each folder here holds the drawing of one part and a TASK.md. Do these tasks one after the other, each part from nothing, with only the files in its folder. "
            "Do not look for the CAD model or for anything else about these parts: the point is to find out whether the drawings alone say enough. Skip folders that have a recipe.json already.")
    return dict(folder=str(box), parts=rebuild.waiting(d / "out", box), **typed(box, task))


@app.post("/api/jobs/{jid}/compare", status_code=202, dependencies=[Depends(local)])
async def compare(jid: str):
    """Compares with the model what that tool has built."""
    d = finished(jid)
    testable(d)
    if "done" not in rebuild.waiting(d / "out", readers_of(jid)).values():
        raise HTTPException(409, "Your AI tool has not built anything yet")
    save(d, state="queued", task="compare", progress=0, message="Waiting for a free slot", error="")
    start(jid, "compare")
    return JSONResponse(status(jid), 202)


async def asked(b, have):
    """Checks who shall do it and which parts, out of those that have a detail sheet. Returns that with the key."""
    if set(b["parts"]) - set(have):
        raise HTTPException(422, "There is no such detail sheet")
    if not b["model"] and b["provider"] not in PROGRAMS:
        raise HTTPException(422, "Choose a model")
    key = "" if b["provider"] in PROGRAMS else keys.find(b["provider"], b["base_url"])[0]
    try:
        await run_in_threadpool(connect, b["provider"], b["model"], key, b["base_url"])
    except AIError as e:
        raise HTTPException(409 if b["provider"] in PROGRAMS else 422, str(e))
    return b | dict(key=key)


async def granted(d, wish):
    """What a wish comes to when the set is drawn: who builds which parts again, or why nobody can. The drawings are there all the same.
    Nothing is left to do when each sheet has given the same part before."""
    try:
        left = unproven(d) if wish else []
        return (await asked(wish | dict(parts=left), left) if left else None), ""
    except Exception as e:                               # whatever it is, the drawings are good
        why = e.detail if isinstance(e, HTTPException) else f"{type(e).__name__}: {e}"
        return None, f"The set is drawn, but nobody has rebuilt the parts from it. {why}"


async def ask(jid, d, kind, b, have):
    """Starts a review or a rebuild of the parts that are named."""
    b = await asked(b | dict(parts=[p for p in b["parts"].split(",") if p]), have)
    if jid in RUNNING:
        raise HTTPException(409, "This job is still running")
    if jid in assistant.WORKING:                         # both would file suggestions into this set
        raise HTTPException(409, "The last answer in the chat is still being written")
    save(d, state="queued", task=kind, progress=0, message="Waiting for a free slot", error="")
    start(jid, kind, b)
    return JSONResponse(status(jid), 202)


@app.post("/api/jobs/{jid}/decide")
async def decide(jid: str, request: Request):
    """What the person says about suggestions: {"T3": {"state": "accepted"}}. Nothing is drawn by that."""
    d = finished(jid)
    raw = await request.body()
    try:
        if len(raw) > 1 << 18:
            raise ValueError("too much at once")
        r = approval.decide(d / "out", json.loads(raw))
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(422, str(e))
    return shown(r, approval.manifest(d / "out"))


@app.post("/api/jobs/{jid}/apply", status_code=202)
async def apply(jid: str, wish: dict | None = Depends(wished)):
    """Draws the set again with everything that has been accepted."""
    d = finished(jid)
    f = d / "options.json"
    try:
        options = approval.apply(approval.load(d / "out"), json.loads(f.read_text(encoding="utf-8")))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return redraw(jid, d, options, wish)


# ------------------------------------------------ the chat with Claude or Codex
@app.get("/api/jobs/{jid}/chat", dependencies=[Depends(local)])
def chat(jid: str, check: bool = False, quiet: bool = False):
    """The conversation about this set, and which programs can be used. check: look again whether they are installed and signed in.
    quiet: only the conversation, while the panel is closed or an answer is on its way. Then nothing is started."""
    d = folder(jid)
    return dict(programs=None if quiet else programs.known(check), **assistant.shown(jid, d, jid in RUNNING))


@app.post("/api/jobs/{jid}/chat", status_code=202, dependencies=[Depends(local)])
async def say(jid: str, request: Request):
    """A message: {"text": "Why is there a warning?", "page": 5, "who": "codex", "model": ""}. The answer is written into the conversation while it comes."""
    raw = await request.body()
    try:
        b = json.loads(raw) if len(raw) <= 1 << 16 else None
        text, page, who, model = b["text"].strip(), b.get("page"), str(b.get("who") or "claude-code"), str(b.get("model") or "").strip()
    except (ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, "The request cannot be read")
    if who not in PROGRAMS:
        raise HTTPException(422, "Choose who shall answer")
    if not text or len(text) > assistant.LONGEST:
        raise HTTPException(422, f"Write a message of at most {assistant.LONGEST} characters")
    folder(jid)
    try:
        await run_in_threadpool(programs.usable, who, model)
    except programs.Trouble as e:
        raise HTTPException(409, str(e))
    d = finished(jid)
    if jid in assistant.WORKING:
        raise HTTPException(409, "The last answer is still being written")
    row = next((s for s in drawn(d)["sheets"] if s["page"] == page), None)
    about = f"Open on the page: sheet {page}, {row['number']}, {row['title']}" + (f", part {row['part']}" if row.get("part") else "") if row else "No sheet is open"
    turn = assistant.WORKING[jid] = assistant.Turn(jid, d, text, about, who, model)
    t = asyncio.create_task(turn.run())
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)
    return chat(jid)


@app.post("/api/jobs/{jid}/chat/stop", dependencies=[Depends(local)])
async def hush(jid: str):
    folder(jid)
    await assistant.stop(jid)
    return await run_in_threadpool(chat, jid)


@app.delete("/api/jobs/{jid}/chat", dependencies=[Depends(local)])
def forget_chat(jid: str):
    """A new conversation. Proposed changes that are still open go with the old one."""
    d = folder(jid)
    if jid in assistant.WORKING or jid in RUNNING:
        raise HTTPException(409, "Wait until this is finished")
    take_away(d / tools.CHAT)
    return chat(jid)


@app.post("/api/jobs/{jid}/chat/{cid}", status_code=202, dependencies=[Depends(local)])
async def decide_change(jid: str, cid: str, request: Request, wish: dict | None = Depends(wished)):
    """What the person says about a proposed change: {"accept": true}. Accepted, it is drawn at once."""
    try:
        yes = json.loads((await request.body())[:100])["accept"]
    except (ValueError, TypeError, KeyError):
        yes = None
    if not isinstance(yes, bool):
        raise HTTPException(422, "The request cannot be read")
    d = finished(jid)
    c = assistant.card(d, cid)
    if not c or c["state"] not in ("open", "drawing"):   # drawing: this was stopped, since nothing is running
        raise HTTPException(409, "This change is not open any more")
    if jid in assistant.WORKING:
        raise HTTPException(409, "The last answer is still being written")
    if not yes:
        assistant.mark(d, cid, "rejected")
        return status(jid)
    man = drawn(d)
    options = told(tools.merged, man["options"], c["change"], man)
    assistant.mark(d, cid, "drawing")
    if c["part"] and edit.editable(d / "out"):
        return redraw_sheet(jid, d, options, c["part"], cid)
    return redraw(jid, d, options, wish, cid)


@app.get("/api/jobs/{jid}/chat/{cid}.png")
def tried_picture(jid: str, cid: str):
    """What was tried in the chat, as it would look."""
    d = folder(jid)
    if not assistant.card(d, cid) or not (d / tools.CHAT / f"{cid}.png").is_file():
        raise HTTPException(404, "File not found")
    # A new conversation counts from C1 again, so a browser may not keep this picture.
    return FileResponse(d / tools.CHAT / f"{cid}.png", media_type="image/png", headers={"Cache-Control": "no-store"})


TYPES = {".pdf": "application/pdf", ".svg": "image/svg+xml", ".png": "image/png", ".dxf": "image/vnd.dxf", ".zip": "application/zip",
         ".md": "text/markdown; charset=utf-8", ".json": "application/json"}


def drawn_file(jid, path):
    base = (folder(jid) / "out").resolve()
    f = (base / path).resolve()
    if not f.is_relative_to(base) or not f.is_file() or f.suffix not in TYPES:
        raise HTTPException(404, "File not found")
    return f


@app.get("/api/jobs/{jid}/files/{path:path}")
def files(jid: str, path: str, download: bool = False):
    f = drawn_file(jid, path)
    # The stamp in the URL changes with every run, so previews can be cached.
    return FileResponse(f, media_type=TYPES[f.suffix], filename=f.name if download else None, headers={"Cache-Control": "private, max-age=3600"})


# ------------------------------------------------------------ in the window of the application
@app.post("/api/jobs/{jid}/files/{path:path}", dependencies=[Depends(local)])
def save_copy(jid: str, path: str):
    """Asks where the file shall go and puts a copy there. A browser does this by itself."""
    f = drawn_file(jid, path)
    if not WINDOW:
        raise HTTPException(409, "Mechdraw is not running in a window of its own")
    try:
        return dict(saved=WINDOW.save(f))
    except OSError as e:
        raise HTTPException(500, f"The file could not be saved: {e.strerror}")


@app.put("/api/window", dependencies=[Depends(local)])
async def window_state(request: Request):
    """The page says whether it has changes that are not saved, so that the window can ask before it closes."""
    b = await changes_of(request, "state")
    if WINDOW:
        WINDOW.unsaved = bool((b.get("state") or {}).get("unsaved"))
    return dict(app=bool(WINDOW))


app.mount("/", StaticFiles(directory=HERE / "static", html=True), name="static")
