"""STEP file in, checked drawing set out. The CLI, the web app and agents all call `generate`."""
from __future__ import annotations

import json
import os
import re
import traceback
import zipfile
from pathlib import Path
from types import SimpleNamespace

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
    return asm, facts(asm)


def facts(asm):
    return dict(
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


def generate(path, out_dir, opts=None, name="", progress=None, workers=None, only=None, keep=False):
    """Create the drawing set in `out_dir`. Returns the manifest (also written to manifest.json).

    only: optional list of part ids; draws just those detail sheets, for quick iteration.
    keep: `out_dir` holds a finished set. The sheets of `only` take the place of the old ones in it, all others stay as they are.
    """
    from . import edit
    from .qa import same_place
    say = progress or (lambda f, m: None)
    opts = opts if isinstance(opts, Options) else Options.from_dict(opts or {})
    out = Path(out_dir)
    old = edit.base(out) if keep else None
    out.mkdir(parents=True, exist_ok=True)
    say(0.02, "Reading the STEP file")
    asm = load_step(path, name or (old.name if old else ""))
    cad = {p.id: dict(name=p.name, material=p.material, finish=p.finish) for p in asm.parts}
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
        if old and failures:                             # the set is still whole, so leave it alone
            m = failures[0]["message"]
            raise ValueError(m.removeprefix("ValueError: ")) if m.startswith("ValueError: ") else RuntimeError(m)
        sheets = [part_sheets.get(s.meta.get("part"), s) for s in old.sheets] if old else asm_sheets + [part_sheets[p.id] for p in make if p.id in part_sheets]
        if not sheets:
            raise RuntimeError("No sheet could be generated: " + "; ".join(f["message"] for f in failures))
        renumber(sheets)
        parts = [dict(id=p.id, item=p.item, number=p.number, name=p.name, qty=p.qty, kind=p.kind, category=p.category, material=p.material, finish=p.finish,
                      size=[round(x, 2) for x in p.size], volume=p.volume, cad=cad[p.id]) for p in asm.parts]
        say(0.82, "Checking the sheets")
        (out / UNFINISHED).touch()
        edit.store(out, sheets, asm.name, parts, failures + same_place(asm))
        return publish(out, SimpleNamespace(name=asm.name, sheets=sheets, parts=parts, found=failures + same_place(asm)), opts, edit.load(out), say, pool, None if old else only)


UNFINISHED = "unfinished"                                # this file is there while a set is written. If it stays, somebody stopped it half way


def publish(out, base, opts, edits, say=lambda f, m: None, pool=None, only=None, changed=None):
    """Lay the changes made by hand over the sheets, check them and write all files. Returns the manifest.

    base: SimpleNamespace(name, sheets, parts, found), as edit.base gives it. changed: numbers of the sheets whose files are not right
    any more. All others keep the files that they have."""
    from . import edit
    from .backends import pdf_to_png, write_pdf
    from .qa import agreement, check_sheet
    from .rebuild import words
    from .standards import scale_text
    out, before = Path(out), {}
    (out / UNFINISHED).touch()
    if changed is not None:
        before = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    sheets = [edit.apply(s, edits["sheets"].get(k) or {}, opts) for k, s in edit.keyed(base.sheets).items()]
    say(0.82, "Checking the sheets")
    failed = [f["title"] for f in base.found if f["rule"] == "generation-failed"]
    report = base.found + [f for s in sheets for f in check_sheet(s, opts)]
    report += [f for f in agreement(sheets, [SimpleNamespace(**p) for p in base.parts], opts) if f["rule"] != "detail-missing" or not only and not any(t in f["message"] for t in failed)]
    lost = [k for k in edits["sheets"] if k not in edit.keyed(base.sheets)]
    if lost and not only:
        report.append(dict(sheet="SET", title="", page=None, level="warning", rule="edit-lost", message=f"changes made by hand wait for sheets that this set does not have: {', '.join(lost)}"))
    say(0.86, "Writing files")
    fm = sorted({f for f in opts.formats if f != "png"} | {"svg"})
    todo = [i for i in range(len(sheets)) if changed is None or i in changed]
    if pool:
        written = dict(pool.run({i: (_export, sheets[i], str(out), fm) for i in todo}))
    else:
        written = {i: _export(sheets[i], str(out), fm) for i in todo}
    for r in written.values():
        if isinstance(r, Exception):
            raise r
    files = [written[i] if i in written else before["sheets"][i]["files"] for i in range(len(sheets))]
    for i in written if before else ():                  # a part with a new name has new file names
        for f in set(before["sheets"][i]["files"].values()) - set(files[i].values()):
            if Path(f).stem != Path(files[i]["svg"]).stem:
                (out / f).unlink(missing_ok=True)
    rows, stem = [], safe_name(f"{base.name}_drawings")
    write_pdf(sheets, out / f"{stem}.pdf", f"{base.name} drawing set")
    (out / "png").mkdir(exist_ok=True)
    for i, png in zip(todo, pdf_to_png(out / f"{stem}.pdf", 110, todo)):
        (out / "png" / f"{Path(files[i]['svg']).stem}.png").write_bytes(png)
    for i, (sh, fl) in enumerate(zip(sheets, files)):
        hand = sh.meta.get("hand") or {}
        rows.append(dict(page=i + 1, number=sh.number, title=sh.title, kind=sh.meta.get("kind"), part=sh.meta.get("part"),
                         size=sh.size_name, scale=scale_text(sh.scale), files={**fl, "png": f"png/{Path(fl['svg']).stem}.png"}, plan=sh.meta.get("plan"),
                         views=[v["name"] for v in sh.views], dimensions=len(sh.dims), datums=sh.datums, no_size=sh.meta.get("no_size", []),
                         features=sh.meta.get("features", []), tolerances=sh.meta.get("tolerances", []), words=words(sh) if sh.meta.get("part") else [],
                         by_hand={say: n for say, k in (("moved", "moved"), ("reworded", "worded"), ("added", "added"), ("taken off", "removed"), ("lost", "lost"))
                                  if (n := hand.get(k) if isinstance(hand.get(k), int) else len(hand.get(k) or ()))}))
    errs = sum(f["level"] == "error" for f in report)
    man = dict(version=__version__, name=base.name, set_pdf=f"{stem}.pdf", sheets=rows, qa=report,
               summary=dict(sheets=len(rows), errors=errs, warnings=len(report) - errs, parts=len(base.parts), instances=sum(p["qty"] for p in base.parts)),
               parts=[{k: v for k, v in p.items() if k not in ("volume", "cad")} for p in base.parts], options=opts.to_dict(), zip=f"{stem}.zip")
    (out / "qa_report.md").write_text(qa_markdown(man), encoding="utf-8")
    with zipfile.ZipFile(out / f"{stem}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(out / f"{stem}.pdf", f"{stem}.pdf")
        z.write(out / "qa_report.md", "qa_report.md")
        for r in rows:
            for k, f in r["files"].items():
                if k in opts.formats:
                    z.write(out / f, f)
    t = out / "manifest.tmp"
    t.write_text(json.dumps(man, indent=2), encoding="utf-8")
    t.replace(out / "manifest.json")
    (out / UNFINISHED).unlink()
    say(1.0, "Done")
    return man


def _retitled(out, b, opts):
    from . import edit
    sheets, parts = edit.retitle(b, opts)
    (out / UNFINISHED).touch()
    edit.store(out, sheets, b.name, parts, b.found)
    return SimpleNamespace(name=b.name, sheets=sheets, parts=parts, found=b.found)


def rewrite(out, opts, edits=None, progress=None):
    """Write a finished set again after changes by hand, without the model. opts: with new texts for the title block, or as they were.
    edits: the list of changes, or nothing for the one that is saved. Only sheets that differ get new files."""
    from . import edit
    out, opts = Path(out), opts if isinstance(opts, Options) else Options.from_dict(opts or {})
    was, b = edit.load(out), edit.base(out)
    edits = edits or was
    for c in edits["sheets"].values():
        edit.check(c)
    old = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["options"]
    odd = [k for k, v in opts.to_dict().items() if v != old.get(k) and k not in edit.TITLE + ("parts",)]
    odd += [f"parts.{p}.{k}" for p in {*opts.parts, *old["parts"]} for k in {*(opts.parts.get(p) or {}), *(old["parts"].get(p) or {})} - {*edit.OF_PART}
            if (opts.parts.get(p) or {}).get(k) != (old["parts"].get(p) or {}).get(k)]
    if odd:
        raise ValueError(f"The set has to be drawn again to change {', '.join(sorted(odd))}")
    edits = edits | dict(sheets=edits["sheets"] | {k: edit.anchored(s, edits["sheets"][k]) for k, s in edit.keyed(b.sheets).items() if k in edits["sheets"]})
    keys, changed = list(edit.keyed(b.sheets)), None
    if (out / UNFINISHED).exists():                      # nobody knows which files are right, so all are written
        b, changed = b if opts.to_dict() == old else _retitled(out, b, opts), list(range(len(keys)))
    elif opts.to_dict() == old:
        changed = [i for i, k in enumerate(keys) if (edits["sheets"].get(k) or {}) != (was["sheets"].get(k) or {})]
    else:
        b, changed = _retitled(out, b, opts), list(range(len(keys)))
    man = publish(out, b, opts, edits, progress or (lambda f, m: None), changed=changed)
    edit.save(out, edits)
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
    o, hand = man["options"], [s for s in man["sheets"] if s.get("by_hand")]
    if hand:
        L.append("Changed by hand: " + "; ".join(f"{s['number']} ({', '.join(f'{n} {k}' for k, n in s['by_hand'].items())})" for s in hand) + ".")
    L.append(f"{given} tolerance(s) and marks on the sheets, each one approved by a person." if given else "No tolerances are assigned to single sizes.")
    if not o.get("general_tolerance"):
        L.append("The general tolerance is not assigned yet.")
    L += ["", "A competent person must review every sheet before it is used for manufacture."]
    return "\n".join(L) + "\n"
