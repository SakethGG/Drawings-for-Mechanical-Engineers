"""STEP file in, checked drawing set out. The CLI, the web app and agents all call `generate`."""
from __future__ import annotations

import json
import os
import re
import traceback
import zipfile
from pathlib import Path

from . import __version__, jobs
from .loader import load_step, number
from .mates import find_fits, find_screws, find_seats
from .standards import ANSI_SERIES, ISO_SERIES, Options


def apply_overrides(asm, opts):
    """Names, material, finish and make/buy choices from the user, then the final numbering."""
    for p in asm.parts:
        o = opts.parts.get(p.id) or {}
        if o.get("name"):
            p.name = str(o["name"]).upper()
        if o.get("kind") in ("make", "buy"):
            p.kind = o["kind"]
        p.material = str(o.get("material") or p.material).upper()
        p.finish = str(o.get("finish") or p.finish).upper()
    number(asm, re.sub(r"[^A-Za-z0-9.\-]+", "", opts.number_prefix).upper())


def inspect(path, name=""):
    """What is in the file: for the web form and for agents planning a job."""
    asm = load_step(path, name)
    return asm, dict(
        name=asm.name, instances=len(asm.instances), unique=len(asm.parts),
        parts=[dict(id=p.id, item=p.item, number=p.number, name=p.name, qty=p.qty, kind=p.kind, category=p.category,
                    size=[round(x, 2) for x in p.size], volume=round(p.volume, 2), faces=p.faces,
                    color="#%02x%02x%02x" % tuple(int(c * 255) for c in p.color)) for p in asm.parts])


# ------------------------------------------------------------------ workers
def _part_job(part, up, opts, threads, fits, near):
    from .part_sheet import PartSheet
    return PartSheet(part, opts, threads, opts.up_axis if opts.up_axis != "auto" else up, fits, near).build(0, 0)


def _asm_job(asm, survey, opts):
    from .assembly_sheet import AsmSheets
    A = AsmSheets(asm, opts, survey)
    series = ANSI_SERIES if opts.standard == "ASME" else ISO_SERIES
    size = opts.sheet
    if size == "auto":
        big = max(A.dims())
        n = len(asm.parts)
        size = series[min(4, max(1, (big > 350) + (big > 900) + (n > 25) + 1))]
    out = []
    if opts.assembly_sheet:
        out.append(A.ga_sheet(size, 1, 0, with_bom=not opts.exploded_sheet))
    if opts.exploded_sheet:
        out += A.exploded_sheets(size, len(out) + 1, 0)
    return out


def _export(sheet, folder, formats):
    from .backends import to_svg, write_dxf, write_pdf
    stem = safe_name(f"{sheet.meta['sheet_no']:02d}_{sheet.number}_{sheet.title}")
    files = {}
    for f in formats:
        d = Path(folder) / f
        d.mkdir(parents=True, exist_ok=True)
        t = d / f"{stem}.{f}"
        if f == "svg":
            t.write_text(to_svg(sheet), encoding="utf-8", newline="\n")
        elif f == "pdf":
            write_pdf([sheet], t, f"{sheet.number} {sheet.title}")
        elif f == "dxf":
            write_dxf(sheet, t)
        files[f] = f"{f}/{t.name}"
    return files


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")[:90]


def generate(path, out_dir, opts=None, name="", progress=None, workers=None, only=None):
    """Create the drawing set in `out_dir`. Returns the manifest (also written to manifest.json).

    only: optional list of part ids; draws just those detail sheets, for quick iteration.
    """
    from .backends import pdf_to_png, write_pdf
    from .qa import check_set
    from .rebuild import words
    say = progress or (lambda f, m: None)
    opts = opts if isinstance(opts, Options) else Options.from_dict(opts or {})
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    say(0.02, "Reading the STEP file")
    asm = load_step(path, name)
    apply_overrides(asm, opts)
    say(0.10, f"Found {len(asm.parts)} unique parts, {len(asm.instances)} in total")
    survey, threads, fits, bolts, seats = None, {}, {}, {}, {}
    if asm.is_assembly:
        from .assembly_sheet import survey_all
        survey = survey_all(asm)
        (threads, bolts), fits, seats = find_screws(asm, survey), find_fits(asm, survey), find_seats(asm, survey)
        jobs.release()
    make = [p for p in asm.parts if p.kind == "make"] if opts.part_sheets else []
    if not asm.is_assembly and opts.part_sheets:
        make = asm.parts                             # a single part always gets its drawing
    if only:
        make = [p for p in make if p.id in only]
    do_asm = asm.is_assembly and (opts.assembly_sheet or opts.exploded_sheet) and not only
    if not make and not do_asm:
        raise ValueError("Nothing to draw: turn on at least one kind of sheet")
    asm_sheets, part_sheets, failures = [], {}, []
    todo = {"assembly": (_asm_job, asm, survey, opts)} if do_asm else {}
    todo |= {p.id: (_part_job, p, asm.up, opts, threads.get(p.id), fits.get(p.id),
                     dict(bolts=bolts.get(p.id), seats=seats.get(p.id))) for p in make}
    by_id = {p.id: p for p in make}
    with jobs.Workers(workers or min(os.cpu_count() or 2, 6 if jobs.FORK else 4, len(todo))) as pool:
        for done, (key, r) in enumerate(pool.run(todo), 1):
            p = by_id.get(key)
            label = p.name if p else "assembly"
            if isinstance(r, Exception):
                failures.append(dict(sheet=p.number if p else "ASSEMBLY", title=label, page=None, level="error",
                                     rule="generation-failed", message=f"{type(r).__name__}: {r}"))
                traceback.print_exception(r)
            elif p:
                part_sheets[p.id] = r
            else:
                asm_sheets = r
            say(0.12 + 0.68 * done / len(todo), f"Drew {label.lower()} ({done} of {len(todo)})")
        sheets = asm_sheets + [part_sheets[p.id] for p in make if p.id in part_sheets]
        if not sheets:
            raise RuntimeError("No sheet could be generated: " + "; ".join(f["message"] for f in failures))
        renumber(sheets)
        say(0.82, "Checking the sheets")
        report = failures + [f for f in check_set(sheets, asm, opts) if not (only and f["rule"] == "detail-missing")
                             and not (f["rule"] == "detail-missing" and any(x["title"] in f["message"] for x in failures))]
        say(0.86, "Writing files")
        fm = sorted({f for f in opts.formats if f != "png"} | {"svg"})
        written = dict(pool.run({i: (_export, sh, str(out), fm) for i, sh in enumerate(sheets)}))
    for r in written.values():
        if isinstance(r, Exception):
            raise r
    files = [written[i] for i in range(len(sheets))]
    rows = []
    base = safe_name(f"{asm.name}_drawings")
    write_pdf(sheets, out / f"{base}.pdf", f"{asm.name} drawing set")
    (out / "png").mkdir(exist_ok=True)
    for i, (sh, fl, png) in enumerate(zip(sheets, files, pdf_to_png(out / f"{base}.pdf", 110))):
        stem = Path(fl["svg"]).stem
        (out / "png" / f"{stem}.png").write_bytes(png)
        rows.append(dict(page=i + 1, number=sh.number, title=sh.title, kind=sh.meta.get("kind"), part=sh.meta.get("part"),
                         size=sh.size_name, scale=sh.scale, files={**fl, "png": f"png/{stem}.png"}, plan=sh.meta.get("plan"),
                         views=[v["name"] for v in sh.views], dimensions=len(sh.dims), datums=sh.datums, no_size=sh.meta.get("no_size", []),
                         features=sh.meta.get("features", []), tolerances=sh.meta.get("tolerances", []), words=words(sh) if sh.meta.get("part") else []))
    from .standards import scale_text
    for r in rows:
        r["scale"] = scale_text(r["scale"])
    errs = sum(f["level"] == "error" for f in report)
    man = dict(version=__version__, name=asm.name, set_pdf=f"{base}.pdf", sheets=rows, qa=report,
               summary=dict(sheets=len(rows), errors=errs, warnings=len(report) - errs, parts=len(asm.parts), instances=len(asm.instances)),
               parts=[dict(id=p.id, item=p.item, number=p.number, name=p.name, qty=p.qty, kind=p.kind, category=p.category, material=p.material, finish=p.finish,
                          size=[round(x, 2) for x in p.size]) for p in asm.parts],
               options=opts.to_dict())
    (out / "manifest.json").write_text(json.dumps(man, indent=2), encoding="utf-8")
    (out / "qa_report.md").write_text(qa_markdown(man), encoding="utf-8")
    with zipfile.ZipFile(out / f"{base}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(out / f"{base}.pdf", f"{base}.pdf")
        z.write(out / "qa_report.md", "qa_report.md")
        for r in rows:
            for k, f in r["files"].items():
                if k in opts.formats:
                    z.write(out / f, f)
    man["zip"] = f"{base}.zip"
    (out / "manifest.json").write_text(json.dumps(man, indent=2), encoding="utf-8")
    say(1.0, "Done")
    return man


def renumber(sheets):
    """Sheet x of n is only known once every sheet exists, so it is filled in last."""
    for i, s in enumerate(sheets, 1):
        s.meta["sheet_no"], s.meta["sheets"] = i, len(sheets)
        for p in s.prims:
            if getattr(p, "role", "") == "tb" and re.fullmatch(r"\d+ OF \d+", p.s):
                p.s = f"{i} OF {len(sheets)}"


def qa_markdown(man):
    s = man["summary"]
    L = [f"# Drawing check: {man['name']}", "", f"{s['sheets']} sheets, {s['errors']} errors, {s['warnings']} warnings.", ""]
    for lv in ("error", "warning"):
        fs = [f for f in man["qa"] if f["level"] == lv]
        if fs:
            L += [f"## {lv.capitalize()}s", "", "| Sheet | Rule | Finding |", "|---|---|---|"]
            L += [f"| {f['sheet']} {f['title']} | {f['rule']} | {f['message'].replace('|', '/')} |" for f in fs] + [""]
    given = sum(len(s.get("tolerances", [])) for s in man["sheets"])
    o = man["options"]
    L.append(f"{given} tolerance(s) and marks on the sheets, each one approved by a person." if given else "No tolerances are assigned to single sizes.")
    if not o.get("general_tolerance"):
        L.append("The general tolerance is not assigned yet.")
    L += ["", "A competent person must review every sheet before it is used for manufacture."]
    return "\n".join(L) + "\n"
