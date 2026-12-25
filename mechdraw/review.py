"""Pictures for whoever reviews a finished set: a whole sheet, or a zoomed part of it by its zone, such as C4 or B2-D5."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

from .backends import pdf_to_png
from .frame import zones
from .standards import SHEETS


def look(out, sheet, zone="", target="", width=1800):
    """Write one PNG, about `width` pixels wide, and return its path. sheet: page number or drawing number."""
    from PIL import Image
    out = Path(out)
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    row = next((s for s in man["sheets"] if str(sheet) in (str(s["page"]), s["number"], s.get("part"))), None)
    if row is None:
        raise ValueError(f"No sheet {sheet!r}. There are {len(man['sheets'])} pages; page numbers, drawing numbers and part ids all work.")
    W, H = SHEETS[row["size"]]
    box = (0, 0, W, H)
    if zone:
        cols, rows = zones(row["size"], man["options"]["standard"])
        got = re.fullmatch(r"([A-Z])(\d+)(?:-([A-Z])(\d+))?", zone.upper())
        cells = [(got[1], got[2]), (got[3] or got[1], got[4] or got[2])] if got else []
        if not cells or any(r not in rows or c not in cols for r, c in cells):
            raise ValueError(f"No zone {zone!r} on this sheet. Rows are {', '.join(sorted(rows))} and columns {', '.join(cols)}, as in B2 or B2-C4.")
        xs, ys = [v for _, c in cells for v in cols[c]], [v for r, _ in cells for v in rows[r]]
        box = (min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5)
    dpi = min(600, 25.4 * width / (box[2] - box[0]))
    png = next(iter(pdf_to_png(out / man["set_pdf"], dpi, [row["page"] - 1])))
    k = dpi / 25.4
    im = Image.open(io.BytesIO(png)).crop(tuple(int(round(v)) for v in (box[0] * k, (H - box[3]) * k, box[2] * k, (H - box[1]) * k)))
    target = Path(target) if target else out / "look" / f"{row['page']:02d}{'_' + zone.upper() if zone else ''}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    im.save(target)
    return target
