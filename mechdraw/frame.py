"""Sheet furniture: border, zones, title block, BOM, notes, projection symbol."""
from __future__ import annotations

import datetime as dt

from .canvas import Arc, Line, Poly, Sheet, Text, text_width
from .standards import SHEETS, scale_text


def text_height(size):
    """ISO 3098 lettering: 2.5 mm on A4-class sheets, 3.5 mm above."""
    return 2.5 if size in ("A4", "ANSI A") else 3.5 if size not in ("A3", "ANSI B") else 3.0


def fit(s, h, w):
    """Shrink, then trim, so that text always stays inside its cell. Returns (text, height)."""
    s = s or ""
    while h > 1.8 and text_width(s, h) > w:
        h -= 0.1
    if text_width(s, h) > w:
        while s and text_width(s + "...", h) > w:
            s = s[:-1]
        s += "..."
    return s, h


def wrap(s, h, w):
    out, cur = [], ""
    for word in s.split():
        t = f"{cur} {word}".strip()
        if cur and text_width(t, h) > w:
            out.append(cur)
            cur = word
        else:
            cur = t
    return out + [cur] if cur else out


def border(size):
    """The drawing area (x0, y0, x1, y1). ISO 5457: 20 mm filing margin on the left, 10 mm elsewhere."""
    W, H = SHEETS[size]
    L, M = (15, 7) if size == "A4" else (20, 10) if size in ("A3", "A2", "A1", "A0") else (12.7, 9.5)
    return L, M, W - M, H - M


def zones(size, standard):
    """({number: (x0, x1)}, {letter: (y0, y1)}): the grid that lets people say "look at C4"."""
    x0, y0, x1, y1 = border(size)
    nx, ny = max(2, 2 * round((x1 - x0) / 100)), max(2, 2 * round((y1 - y0) / 100))
    cut = lambda a, b, n: [(a + (b - a) * i / n, a + (b - a) * (i + 1) / n) for i in range(n)]
    # ASME counts from the bottom right corner, ISO from the top left.
    asme = standard == "ASME"
    return ({str(nx - i if asme else i + 1): q for i, q in enumerate(cut(x0, x1, nx))},
            {"ABCDEFGHJKLMNPQR"[i if asme else ny - 1 - i]: q for i, q in enumerate(cut(y0, y1, ny))})


def new_sheet(size, number, title, scale, opts):
    W, H = SHEETS[size]
    sh = Sheet(number, title, (W, H), scale=scale, size_name=size)
    sh.wide = 0.7 if size in ("A1", "A0", "ANSI D", "ANSI E") else 0.5
    x0, y0, x1, y1 = sh.frame = border(size)
    sh.add(Poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "BORDER", True))
    g = 4.5
    cols, rows = zones(size, opts.standard)
    for t, (a, b) in cols.items():
        for y, o in ((y1, 1), (y0, -1)):
            if a > x0:
                sh.add(Line(a, y, a, y + o * g, "TABLE"))
            sh.add(Text((a + b) / 2, y + (1.0 if o > 0 else -3.5), t, 2.5, "middle", role="zone"))
    for t, (a, b) in rows.items():
        for x, o in ((x0, -1), (x1, 1)):
            if a > y0:
                sh.add(Line(x, a, x + o * g, a, "TABLE"))
            sh.add(Text(x + o * 2.6, (a + b) / 2 - 1.25, t, 2.5, "middle", role="zone"))
    for p, q in (((W / 2, y1), (W / 2, y1 + g)), ((W / 2, y0), (W / 2, y0 - g)), ((x0, H / 2), (x0 - g, H / 2)), ((x1, H / 2), (x1 + g, H / 2))):
        sh.add(Line(*p, *q, "VISIBLE"))                 # centring marks
    return sh


def projection_symbol(x, y, first, k=1.0):
    """Truncated cone, side view and end view, in the arrangement of the chosen projection method."""
    cone = [Poly([(-4, -1.5), (4, -3), (4, 3), (-4, 1.5)], "TABLE", True), Line(-5.5, 0, 5.5, 0, "CENTER")]
    circ = [Arc(0, 0, 3, layer="TABLE"), Arc(0, 0, 1.5, layer="TABLE"), Line(-4.2, 0, 4.2, 0, "CENTER"), Line(0, -4.2, 0, 4.2, "CENTER")]
    from .canvas import shift
    # Third angle: the end view (small end facing) sits on the side it is seen from, the left.
    a, b = (x + 12, x) if not first else (x, x + 11.5)
    return [shift(p, a if not first else a, y) for p in cone] + [shift(p, b, y) for p in circ]


TB_W, TB_H = 180, 44


def title_block(sh: Sheet, opts, info):
    """info: title, number, material, finish, mass, sheet_no, sheets, kind. Returns the block's rectangle."""
    with sh.item("title", "title", info=info | dict(date=opts.date or dt.date.today().isoformat())):
        return _title_block(sh, opts, info)


def _title_block(sh, opts, info):
    x1, y0 = sh.frame[2], sh.frame[1]
    x0, y1 = x1 - TB_W, y0 + TB_H
    L = lambda a, b, c, d, k="TABLE": sh.add(Line(x0 + a, y0 + b, x0 + c, y0 + d, k))

    def cell(a, b, w, label, value, h=2.5, up=5.5):
        if label:
            sh.add(Text(x0 + a + 1, y0 + b + up - 2.1, label, 1.5, role="tb-label"))
        s, hh = fit(value, h, w - 2)
        sh.add(Text(x0 + a + 1, y0 + b + 1.4, s, hh, role="tb"))
    sh.add(Poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "BORDER", True))
    # left column: general requirements and projection symbol
    L(56, 0, 56, 44), L(106, 0, 106, 44)
    unit = "MILLIMETRES" if opts.units == "mm" and opts.standard == "ISO" else "MILLIMETERS" if opts.units == "mm" else "INCHES"
    std = "ISO 128 / ISO 129-1" if opts.standard == "ISO" else "ASME Y14.5 / Y14.3"
    # What has been approved is said here. Without a general tolerance the sheet says that it is still missing.
    tol = f"TOLERANCES: {opts.general_text()}" if opts.general_text() else \
        "GENERAL TOLERANCES: NOT YET ASSIGNED" if info.get("toleranced") else "TOLERANCES: NOT YET ASSIGNED"
    for i, t in enumerate(("UNLESS OTHERWISE SPECIFIED:", f"DIMENSIONS ARE IN {unit}", f"DRAWING PRACTICE: {std}",
                           tol, "BREAK SHARP EDGES, REMOVE BURRS",
                           f"SURFACE TEXTURE: {opts.surface_finish}" if opts.surface_finish else "DO NOT SCALE DRAWING")):
        s, hh = fit(t, 2.0, 54)
        sh.add(Text(x0 + 1.2, y0 + 40.5 - i * 4, s, hh, role="tb"))
    L(0, 17.5, 56, 17.5)
    first = opts.projection == "first"
    sh.add(*projection_symbol(x0 + 8, y0 + 9.5, first))
    sh.add(Text(x0 + 29, y0 + 10, "FIRST ANGLE" if first else "THIRD ANGLE", 2.0, role="tb"))
    sh.add(Text(x0 + 29, y0 + 6.5, "PROJECTION", 2.0, role="tb"))
    # middle column: people, then material
    date = opts.date or dt.date.today().isoformat()
    for i, (lab, who) in enumerate((("DRAWN", opts.drawn_by), ("CHECKED", opts.checked_by), ("APPROVED", opts.approved_by))):
        y = 38 - i * 6
        L(56, y, 106, y)
        sh.add(Text(x0 + 57, y0 + y + 2, lab, 1.6, role="tb-label"))
        s, hh = fit(who, 2.3, 18)
        sh.add(Text(x0 + 69, y0 + y + 1.8, s, hh, role="tb"))
        if who:
            sh.add(Text(x0 + 88, y0 + y + 1.8, *fit(date, 2.2, 17), role="tb"))
    L(68, 26, 68, 44), L(87.2, 26, 87.2, 44)
    for i, (lab, v) in enumerate((("MATERIAL", info.get("material")), ("FINISH", info.get("finish")), ("MASS (CALCULATED)", info.get("mass")))):
        b = (17.3, 8.6, 0)[i]
        if i < 2:
            L(56, b, 106, b)
        cell(56, b, 50, lab, v or ("SEE PARTS LIST" if info.get("kind") == "assembly" and i == 0 else "-"), 2.8, 8)
    # right column: identity
    L(106, 34, 180, 34), L(106, 20, 180, 20), L(106, 9.5, 180, 9.5)
    split = 146 if opts.project else 180                 # company and project share the top row
    s, hh = fit(opts.company or "-", 3.5, split - 109)
    sh.add(Text(x0 + 107, y0 + 41, "COMPANY", 1.5, role="tb-label"), Text(x0 + 107, y0 + 35.6, s, hh, role="tb"))
    if opts.project:
        L(split, 34, split, 44)
        s, hh = fit(opts.project, 3.5, 32)
        sh.add(Text(x0 + split + 1, y0 + 41, "PROJECT", 1.5, role="tb-label"), Text(x0 + split + 1, y0 + 35.6, s, hh, role="tb"))
    sh.add(Text(x0 + 107, y0 + 31.2, "TITLE", 1.5, role="tb-label"))
    lines = wrap(info["title"], 4.0, 71)
    if len(lines) <= 1:
        sh.add(Text(x0 + 107, y0 + 23.5, *fit(info["title"], 5.0, 71), role="title"))
    else:
        for i, t in enumerate((lines[0], " ".join(lines[1:]))):
            sh.add(Text(x0 + 107, y0 + 26.4 - i * 5, *fit(t, 3.5, 71), role="title"))
    L(164, 9.5, 164, 20)
    sh.add(Text(x0 + 107, y0 + 17.2, "DRAWING NUMBER", 1.5, role="tb-label"), Text(x0 + 107, y0 + 11, *fit(info["number"], 5.0, 55), role="number"))
    sh.add(Text(x0 + 165, y0 + 17.2, "REV", 1.5, role="tb-label"), Text(x0 + 172, y0 + 11, *fit(opts.revision, 5.0, 12), role="tb"))
    sh.prims[-1].anchor = "middle"
    for a, w, lab, v in ((106, 18, "SIZE", sh.size_name.replace("ANSI ", "")), (124, 22, "SCALE", scale_text(sh.scale)),
                         (146, 34, "SHEET", f"{info['sheet_no']} OF {info['sheets']}")):
        if a > 106:
            L(a, 0, a, 9.5)
        cell(a, 0, w, lab, v, 3.5, 9)
    r = (x0, y0, x1, y1)
    sh.blocks.append(("title block", r))
    sh.meta.update(info)
    return r


def revision_block(sh, opts, rows=None):
    """Top-right revision history. The first row is always the initial release. rows: [revision, description, date, by], when a person has written them."""
    x1, y1 = sh.frame[2], sh.frame[3]
    cols = [("REV", 9, "middle"), ("DESCRIPTION", 46, "start"), ("DATE", 20, "middle"), ("BY", 15, "middle")]
    w = sum(c[1] for c in cols)
    by = "".join(p[0] for p in opts.drawn_by.split())[:4].upper()
    rows = rows or [[opts.revision, "INITIAL RELEASE" if opts.revision in ("A", "0", "1", "01", "00", "-") else "SEE CHANGE RECORD",
                     opts.date or dt.date.today().isoformat(), by]]
    with sh.item("revisions", "revisions", rows=rows):
        return table(sh, x1 - w, y1, cols, rows, 2.2, 4.6, name="revision block")


def table(sh, x, y, cols, rows, h=2.5, row_h=None, up=False, name="table", head=True):
    """Ruled table. (x, y) is the top-left corner, or the bottom-left when up=True (header at the bottom)."""
    row_h = row_h or h * 2
    n = len(rows) + (1 if head else 0)
    W, H = sum(c[1] for c in cols), n * row_h
    y0 = y if up else y - H
    order = ([[c[0] for c in cols]] if head else []) + rows
    for i in range(n + 1):
        sh.add(Line(x, y0 + i * row_h, x + W, y0 + i * row_h, "TABLE"))
    cx = x
    for c in cols:
        sh.add(Line(cx, y0, cx, y0 + H, "TABLE"))
        cx += c[1]
    sh.add(Line(cx, y0, cx, y0 + H, "TABLE"))
    for i, row in enumerate(order):
        yy = y0 + (i if up else n - 1 - i) * row_h
        cx = x
        for (lab, w, al), v in zip(cols, row):
            s, hh = fit(str(v), h if (i or not head) else min(h, 2.2), w - 2)
            px = {"start": cx + 1, "middle": cx + w / 2, "end": cx + w - 1}[al]
            sh.add(Text(px, yy + (row_h - hh) / 2, s, hh, al, role="table"))
            cx += w
    r = (x, y0, x + W, y0 + H)
    sh.blocks.append((name, r))
    return r


def bom_columns(width):
    base = [("ITEM", 11, "middle"), ("QTY", 10, "middle"), ("PART NUMBER", 32, "start"), ("DESCRIPTION", 77, "start"), ("MATERIAL / SPEC", 50, "start")]
    k = width / 180
    return [(a, w * k, c) for a, w, c in base]


PARTS_ROW = 5.6                                          # height of a row of the parts list


def parts_list(sh, x, y, rows, up=False):
    """rows: [item, quantity, part number, name, material]. (x, y) as for `table`."""
    with sh.item("parts", "parts", x=x, y=y, rows=rows, up=up):
        return table(sh, x, y, bom_columns(TB_W), rows, 2.5, PARTS_ROW, up=up, name="parts list")


FLAG = (2.8, 2.45)               # width and height of the triangle around the number of a flag note, in text heights


def flag_symbol(x, y, n, h):
    """Triangle with the number of a note. (x, y): bottom left corner."""
    w, t = FLAG[0] * h, FLAG[1] * h
    return Poly([(x, y), (x + w, y), (x + w / 2, y + t)], "DIM", True), Text(x + w / 2, y + 0.32 * h, str(n), 0.9 * h, "middle", role="flag")


def notes_block(sh, x, ytop, lines, h, width, flags=0):
    """Numbered notes, top-down from (x, ytop). Returns the rectangle used."""
    with sh.item("notes", "notes", x=x, ytop=ytop, lines=list(lines), h=h, width=width, flags=flags):
        return _notes_block(sh, x, ytop, lines, h, width, flags)


def _notes_block(sh, x, ytop, lines, h, width, flags):
    items, w, H = measure_notes(lines, h, width, flags)
    y = ytop - h * 1.15
    sh.add(Text(x, y, "NOTES", h * 1.15, role="note"))
    for t, indent, step, n in items:
        y -= step
        if n:
            sh.add(*flag_symbol(x, y - 0.45 * h, n, h))
        sh.add(Text(x + indent, y, t, h, role="note"))
    r = (x, ytop - H, x + w, ytop)
    sh.blocks.append(("notes", r))
    return r


def measure_notes(lines, h, width, flags=0):
    """([(text, indent, step down, number in a triangle or 0)], width, height). The first `flags` notes are flag notes."""
    out, gap = [], FLAG[0] * h + 0.6 * h
    for i, t in enumerate(lines, 1):
        for j, s in enumerate(wrap(t, h, width - (gap if i <= flags else h * 2.5))):
            if i <= flags:
                out.append((s, gap, h * (1.6 if j else 2.5), 0 if j else i))
            else:
                out.append((f"    {s}" if j else f"{i}. {s}", 0, h * 1.6, 0))
    return out, max([k + text_width(t, h) for t, k, *_ in out] + [20]), h * 1.15 + sum(q[2] for q in out) + 1 + 0.3 * h * bool(flags)
