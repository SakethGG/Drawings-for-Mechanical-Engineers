"""Web interface: upload a STEP file, choose options, watch the progress, browse and download the set.

Every job is a folder (input.step, parts.json, model.json.gz, options.json, out/, job.json), so results survive
a restart. Geometry work runs in child processes: a bad file can crash a child but not the server.

There is no login. The server listens on 127.0.0.1 unless told otherwise; put it behind your own
authentication before you expose it.
"""
from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..standards import ANSI_SERIES, DENSITY, ISO_SERIES, SCALES, SHEETS, Options, scale_text

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                                   # the folder that holds the mechdraw package
DATA = Path(os.environ.get("MECHDRAW_DATA", ROOT / "data")).resolve()
MAX_BYTES = int(float(os.environ.get("MECHDRAW_MAX_MB", "300")) * 1024 * 1024)
KEEP_HOURS = float(os.environ.get("MECHDRAW_KEEP_HOURS", "168"))
READ_LIMIT = float(os.environ.get("MECHDRAW_READ_SECONDS", "600"))
DRAW_LIMIT = float(os.environ.get("MECHDRAW_DRAW_SECONDS", "3600"))
EXAMPLES = {"bearing_unit": ("Bearing unit", ROOT / "examples" / "bearing_unit.step"),
            "bracket_vise": ("Bracket and clamp jaw", ROOT / "examples" / "bracket_vise.step")}
JOB_ID = re.compile(r"[A-Za-z0-9_-]{16}")
PROGRESS = re.compile(r"\s*(\d+)%\s+(.*)")
SLOTS = asyncio.Semaphore(int(os.environ.get("MECHDRAW_JOBS", "1")))
RUNNING: dict[str, asyncio.subprocess.Process | None] = {}
CANCELLED: set[str] = set()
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
        for wait in (0.02, 0.05, 0.1, 0.2, 0.4, 0):
            try:
                t.replace(f)
                break
            except PermissionError:                      # Windows: a virus scanner or a backup program is reading the file
                if not wait:
                    raise
                time.sleep(wait)
    return j


async def child(jid, args, limit):
    """Run one module in its own process group, feeding its progress lines into job.json. Returns (exit code, last error)."""
    d = DATA / jid
    p = await asyncio.create_subprocess_exec(
        sys.executable, "-m", *args, cwd=ROOT, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE, env={**os.environ, "PYTHONUTF8": "1"}, start_new_session=True, limit=1 << 20)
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
        try:
            if sys.platform == "win32":
                p.kill()                                 # what it started ends with it, see jobs.end_children_with_me
            else:
                os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


async def run(jid, kind):
    d = DATA / jid
    try:
        async with SLOTS:
            if not d.exists() or jid in CANCELLED:
                return
            name = read(d)["name"]
            if kind == "read":
                save(d, state="reading", progress=0.05, message="Reading the STEP file")
                code, err = await child(jid, ["mechdraw.web.worker", str(d), name], READ_LIMIT)
                good = code == 0 and (d / "parts.json").exists()
                after = "ready"
            else:
                save(d, state="drawing", progress=0.01, message="Starting")
                shutil.rmtree(d / "out", ignore_errors=True)
                code, err = await child(jid, ["mechdraw", "draw", str(d / "input.step"), "-o", str(d / "out"), "-c",
                                              str(d / "options.json"), "--name", name], DRAW_LIMIT)
                good = code in (0, 1) and (d / "out" / "manifest.json").exists()       # 1: drawn, with findings
                after = "done"
            if not d.exists() or jid in CANCELLED:
                return
            if good:
                save(d, state=after, progress=1, message="", error="")
            else:
                save(d, state="failed", error=err or "The geometry kernel could not process this file. See log.txt in the job folder.")
    except Exception as e:                               # never leave a job spinning
        if (d / "job.json").exists():
            save(d, state="failed", error=f"{type(e).__name__}: {e}")
    finally:
        RUNNING.pop(jid, None)
        CANCELLED.discard(jid)
        if not (d / "job.json").exists():                # deleted while it ran: Windows keeps files that are in use
            shutil.rmtree(d, ignore_errors=True)


def start(jid, kind):
    RUNNING[jid] = None
    t = asyncio.create_task(run(jid, kind))
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)


async def housekeeping():
    while True:
        for d in DATA.iterdir():
            f = d / "job.json"
            f, hours = (f, KEEP_HOURS) if f.exists() else (d, 24)        # without job.json: what is left of a deleted job
            if JOB_ID.fullmatch(d.name) and d.name not in RUNNING and time.time() - f.stat().st_mtime > hours * 3600:
                shutil.rmtree(d, ignore_errors=True)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    DATA.mkdir(parents=True, exist_ok=True)
    for d in DATA.iterdir():                             # jobs cut off by a restart
        if JOB_ID.fullmatch(d.name) and (d / "job.json").exists() and read(d).get("state") in ("queued", "reading", "drawing"):
            save(d, state="failed", error="The server was restarted while this job was running. Start it again.")
    t = asyncio.create_task(housekeeping())
    yield
    t.cancel()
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
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    return r


# ---------------------------------------------------------------------- API
@app.get("/api/meta")
def meta():
    """Everything the form needs, so the choices live in standards.py only."""
    return dict(version=__version__, sheets={k: SHEETS[k] for k in ISO_SERIES + ANSI_SERIES}, iso=ISO_SERIES, ansi=ANSI_SERIES,
                scales=[scale_text(s) for s in SCALES], defaults=Options().to_dict(), max_mb=MAX_BYTES // (1024 * 1024),
                materials=["ALUMINIUM 6061-T6", "ALUMINIUM 7075-T6", "STEEL S235", "STEEL S355", "STEEL C45 (1045)", "STEEL 42CRMO4 (4140)",
                           "STAINLESS STEEL 304", "STAINLESS STEEL 316", "CAST IRON EN-GJL-250", "BRASS", "BRONZE", "COPPER",
                           "TITANIUM TI-6AL-4V", "ABS", "PLA", "PETG", "NYLON PA12", "POM (DELRIN)", "PEEK", "POLYCARBONATE", "RUBBER"],
                weighed=sorted(DENSITY), examples=[dict(id=k, name=n) for k, (n, p) in EXAMPLES.items() if p.exists()])


@app.post("/api/jobs", status_code=201)
async def create(file: UploadFile | None = File(None), example: str = Form("")):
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
            raise HTTPException(422, "Choose a STEP file first")
        fname = Path(file.filename.replace("\\", "/")).name[:120]
        if Path(fname).suffix.lower() not in (".step", ".stp"):
            raise HTTPException(415, "Only STEP files (.step, .stp) can be read. In your CAD program, use Save As or Export and choose STEP AP214 or AP242.")
        d.mkdir(parents=True)
        size = 0
        try:
            with open(d / "input.step", "wb") as out:
                while chunk := await file.read(1 << 20):
                    if not size and b"ISO-10303-21" not in chunk[:4096]:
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
    save(d, True, id=jid, name=name, file=fname, created=time.time(), state="queued", progress=0, message="Waiting for a free slot", error="")
    start(jid, "read")
    return status(jid)


@app.get("/api/jobs/{jid}")
def status(jid: str):
    d = folder(jid)
    j = read(d)
    for key, f in (("model", d / "parts.json"), ("result", d / "out" / "manifest.json"), ("options", d / "options.json")):
        if f.exists() and not (key == "result" and j["state"] != "done"):
            j[key] = json.loads(f.read_text(encoding="utf-8"))
    return j


@app.get("/api/jobs/{jid}/model")
def model(jid: str):
    f = folder(jid) / "model.json.gz"
    if not f.exists():
        raise HTTPException(404, "The 3D preview is not ready")
    return FileResponse(f, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "private, max-age=86400"})


@app.post("/api/jobs/{jid}/draw", status_code=202)
async def draw(jid: str, request: Request):
    d = folder(jid)
    if jid in RUNNING:
        raise HTTPException(409, "This job is still running")
    if not (d / "parts.json").exists():
        raise HTTPException(409, "The STEP file has not been read yet")
    raw = await request.body()
    if len(raw) > 1 << 20:
        raise HTTPException(413, "The options are too large")
    try:
        opts = Options.from_dict(json.loads(raw or b"{}"))
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    (d / "options.json").write_text(json.dumps(opts.to_dict(), indent=2), encoding="utf-8")
    save(d, state="queued", progress=0, message="Waiting for a free slot", error="")
    start(jid, "draw")
    return JSONResponse(status(jid), 202)


@app.post("/api/jobs/{jid}/cancel")
def cancel(jid: str):
    d = folder(jid)
    if jid in RUNNING:
        CANCELLED.add(jid)
        kill(RUNNING.get(jid))
        save(d, message="", state="ready" if (d / "parts.json").exists() else "failed", progress=0, error="Cancelled")
    return status(jid)


@app.delete("/api/jobs/{jid}", status_code=204)
def delete(jid: str):
    d = folder(jid)
    if jid in RUNNING:
        CANCELLED.add(jid)
        kill(RUNNING.get(jid))
    (d / "job.json").unlink(missing_ok=True)
    shutil.rmtree(d, ignore_errors=True)


TYPES = {".pdf": "application/pdf", ".svg": "image/svg+xml", ".png": "image/png", ".dxf": "image/vnd.dxf", ".zip": "application/zip",
         ".md": "text/markdown; charset=utf-8", ".json": "application/json"}


@app.get("/api/jobs/{jid}/files/{path:path}")
def files(jid: str, path: str, download: bool = False):
    base = (folder(jid) / "out").resolve()
    f = (base / path).resolve()
    if not f.is_relative_to(base) or not f.is_file() or f.suffix not in TYPES:
        raise HTTPException(404, "File not found")
    # The stamp in the URL changes with every run, so previews can be cached.
    return FileResponse(f, media_type=TYPES[f.suffix], filename=f.name if download else None, headers={"Cache-Control": "private, max-age=3600"})


app.mount("/", StaticFiles(directory=HERE / "static", html=True), name="static")
