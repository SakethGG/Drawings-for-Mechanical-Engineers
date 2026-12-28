"""What the page needs to change a sheet by hand: the sheet in pieces that can be picked up, and the same pieces after a change.

Nothing is written here. The page keeps the changes until the person saves them, and `python -m mechdraw edit` writes them."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

from .. import edit, marks
from ..backends import svg_shapes, svg_style
from ..canvas import Arc, Line, Text, bounds
from ..qa import check_sheet
from ..standards import Options


MOST = 8000                                              # outlines of a view that are sent to the page


def _set(out, page, options=None):
    """(stored set, stored sheet with the new title block, its key, options)"""
    b, man = edit.base(out), json.loads((Path(out) / "manifest.json").read_text(encoding="utf-8"))
    if not 1 <= page <= len(b.sheets):
        raise ValueError(f"There is no page {page}")
    keys, sheet = list(edit.keyed(b.sheets)), b.sheets[page - 1]
    opts = Options.from_dict(merged(man["options"], options))
    if options:
        (sheet,), parts = edit.retitle(SimpleNamespace(sheets=[sheet], parts=b.parts), opts)
        b = SimpleNamespace(name=b.name, sheets=b.sheets, parts=parts, found=b.found)
    return b, sheet, keys[page - 1], opts


def merged(have, new):
    """Options with what a person has written into title blocks. Only what stands there can be changed this way."""
    new = new or {}
    parts = new.get("parts") or {}
    texts = [v for k, v in new.items() if k != "parts"]
    if not isinstance(parts, dict) or not all(isinstance(p, dict) for p in parts.values()) or not all(isinstance(t, str) and len(t) <= 60 for t in texts + [t for p in parts.values() for t in p.values()]):
        raise ValueError("The texts of a title block have at most 60 characters")
    odd = set(new) - {*edit.TITLE, "parts"} | {k for p in parts.values() for k in p if k not in edit.OF_PART}
    if odd:
        raise ValueError(f"{', '.join(sorted(odd))} is not part of a title block")
    out = have | {k: v for k, v in new.items() if k != "parts"}
    out["parts"] = {k: dict(v) for k, v in have["parts"].items()}
    for p, v in parts.items():
        own = out["parts"].setdefault(p, {})
        for k, t in v.items():
            own[k] = t
            if not t:
                del own[k]
    return out


def _went(q, was, kind):
    """How far a mark has really moved that cannot go everywhere: a datum symbol keeps to its edge, and an ordinate to its side."""
    if kind == "ordinate":
        away, along = q["k"][0] - was["k"][0], q["s"] - was["s"]
        return [along, away] if q["hor"] else [away, along]
    if kind == "datum":
        d, (nx, ny) = q["stem"] - was["stem"], q["d"]
        slid = [q["p"][k] - was["p"][k] for k in (0, 1)] if q.get("edge") else [0, 0]
        return [slid[0] + nx * d, slid[1] + ny * d]
    return None


def _pieces(sh, H, stored, changes):
    """Every mark and block of a sheet: how it looks, where it can be picked up, and what may be changed on it."""
    by = {}
    for p in sh.prims:
        by.setdefault(p.of, []).append(p)
    first, out, at = {i["id"]: i for i in stored.items}, [], {v["name"]: v["origin"] for v in sh.views}
    for i in sh.items:
        prims, q, kind = by.get(i["id"], []), i["q"], i["kind"]
        may = [k for k in edit.MAY[kind] if not (kind == "note" and q["lead"] in ("detail", "flag") and k in ("gone", "lines"))]
        row = dict(id=i["id"], kind=kind, view=i["view"], name=edit.name(i), may=may, new=bool(i.get("new")), svg="".join(svg_shapes(prims, H)),
                   box=[round(v, 2) for v in bounds(prims)])
        if kind in marks.DRAW:                           # blocks are picked up anywhere inside their frame, marks at their lines and words
            row["boxes"] = [[round(v, 2) for v in bounds([p])] for p in prims if isinstance(p, Text) or isinstance(p, Arc) and p.layer == "TABLE"]
            row["lines"] = [[round(v, 2) for v in (p.x1, p.y1, p.x2, p.y2)] for p in prims if isinstance(p, Line)]
        was = first.get(i["id"], i)["q"]
        if kind == "linear":                             # the place of its line, so that others can be lined up with it
            row["lane"] = [q["hor"], round(q["y"] + at[i["view"]][1 if q["hor"] else 0], 3)]
        elif kind in ("ordinate", "datum") and not i.get("new"):
            went, had = _went(q, was, kind), (changes.get(i["id"]) or {}).get("from")
            now = marks.stand(kind, was)
            row["went"] = [round(went[k] + (now[k] - had[k] if had else 0), 3) for k in (0, 1)]
        if kind in edit.SIZES:
            row["text"], row["words"] = was["t"], was["t"]
        elif "lines" in may:
            row["text"], row["words"] = q["lines"], was["lines"]
        elif kind == "revisions":
            row["text"] = q["rows"]
        out.append(row)
    return out


def _state(sheet, change, opts):
    new = edit.apply(sheet, change, opts)
    H, shifts = sheet.size[1], {v["name"]: v["origin"] for v in new.views}
    changes = change.get("changes") or {}
    return dict(items=_pieces(new, H, sheet, changes), lost=[dict(id=i, text=t) for i, t in new.meta["hand"]["lost"]],
                gone=[dict(id=i["id"], name=edit.name(i)) for i in sheet.items if (changes.get(i["id"]) or {}).get("gone")]
                + [dict(id=v["name"], name="the picture of the part") for v in sheet.views if v["name"] not in shifts],
                views=[dict(id=v["name"], shift=[shifts[v["name"]][k] - v["origin"][k] for k in (0, 1)], body=[round(q, 2) for q in w["body"]])
                       for v in sheet.views for w in new.views if w["name"] == v["name"]],
                findings=[dict(level=f["level"], rule=f["rule"], message=f["message"]) for f in check_sheet(new, opts)])


def tried(out, page, change, options=None):
    """The sheet as it looks with these changes."""
    _, sheet, _, opts = _set(out, page, options)
    return _state(sheet, edit.check(change), opts)


def opened(out, page):
    """All that the page needs to begin with one sheet."""
    b, sheet, key, opts = _set(out, page)
    H, change = sheet.size[1], edit.load(out)["sheets"].get(key) or {}
    names, own = {v["name"] for v in sheet.views}, {}
    for p in sheet.prims:
        own.setdefault(p.of, []).append(p)
    views = []
    for v in sheet.views:
        n = v["name"]
        said = (v["label"] or "").split("\n")[0]
        row = dict(id=n, title="Picture of the part" if n == "iso" else said.title() or f"{n.capitalize()} view", svg="".join(svg_shapes(own.get(n, []), H)),
                   origin=v["origin"], scale=v["scale"], gone=n == "iso", way="y" if n in ("top", "bottom") and "front" in names else "x" if n in ("left", "right") and "front" in names else "xy")
        row["sizes"] = edit.measurable(sheet, n)
        if n not in ("iso", "exploded"):                 # what the pointer can catch. A crowded assembly has too much of it to send
            pts, circles, lines = edit.places(sheet, n)
            if row["sizes"] or len(circles) + len(lines) < MOST:
                row["places"] = dict(points=pts, circles=circles, lines=lines)
        views.append(row)
    part = next((p for p in b.parts if p["id"] == sheet.meta.get("part")), None)
    title = {k: getattr(opts, k) for k in edit.TITLE}
    return dict(key=key, page=page, size=sheet.size, style="".join(svg_style(sheet.wide, "#ink ")), fixed="".join(svg_shapes(own.get("", []), H)), views=views, change=change,
                title=dict(set=title, part=part and dict(id=part["id"], cad=part["cad"], **{k: part[k] for k in edit.OF_PART})), plan=sheet.meta.get("plan"),
                parts=[{k: p[k] for k in ("id", "item", "kind", *edit.OF_PART)} for p in b.parts] if any(i["kind"] == "parts" for i in sheet.items) else [],
                overrides=(opts.parts.get(sheet.meta.get("part")) or {}).get("plan") or {}, scale=opts.scale, state=_state(sheet, change, opts))


def draft(out, sheets, options):
    """Is this list of changes, with these title blocks, one that can be written? ValueError says what is wrong. Returns (changes, options)."""
    b, man = edit.base(out), json.loads((Path(out) / "manifest.json").read_text(encoding="utf-8"))
    opts, by = Options.from_dict(merged(man["options"], options)), edit.keyed(b.sheets)
    if not isinstance(sheets, dict):
        raise ValueError("sheets has to be an object")
    kept = {k: v for k, v in edit.load(out)["sheets"].items() if k not in sheets}
    for k, c in sheets.items():
        if k not in by:
            raise ValueError(f"This set has no sheet {k}")
        edit.apply(by[k], edit.check(c), opts)
    return dict(version=1, sheets=kept | sheets), dataclasses.asdict(opts)
