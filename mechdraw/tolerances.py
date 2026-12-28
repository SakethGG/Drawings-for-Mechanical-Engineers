"""Tolerances that a person has approved: how they are written down, checked and turned into text on a sheet.

`options.parts[id].tolerances` is a list of entries. Each one names a feature of the part and says what is wanted there:

    {"feature": "hole:z:62", "type": "size", "value": "H7"}
    {"feature": "length:x:0:40", "type": "size", "value": "+0.1/-0.05"}
    {"feature": "shaft:x:25", "type": "geometric", "symbol": "runout", "value": 0.02, "datums": ["A"]}
    {"feature": "face:y:-20:-", "type": "roughness", "value": 1.6}

Names of features use the drawing frame and are listed for every sheet in `manifest.json` (`features`). Sizes come from the
model and limits from the tables in limits.py. An entry that does not fit the part is an error on the sheet, never dropped.
"""
from __future__ import annotations

import re

from . import limits
from .canvas import text_width

AX = "xyz"
KEYS = ("feature", "type", "value", "symbol", "datums")
NEAR = 6e-3                                              # mm: two sizes closer than this are the same

# name: (sign, features it may stand on, fewest and most datums, does it hold for the axis rather than the surface)
GEOMETRIC = {
    "position": ("⌖", ("hole", "shaft"), 1, 3, True),
    "coaxiality": ("◎", ("hole", "shaft"), 1, 1, True),
    "perpendicularity": ("⟂", ("hole", "shaft", "face"), 1, 2, True),
    "parallelism": ("∥", ("hole", "shaft", "face"), 1, 1, True),
    "flatness": ("⏥", ("face",), 0, 0, False),
    "cylindricity": ("⌭", ("hole", "shaft"), 0, 0, False),
    "roundness": ("○", ("hole", "shaft"), 0, 0, False),
    "runout": ("↗", ("hole", "shaft", "face"), 1, 1, False),
    "total_runout": ("⌰", ("hole", "shaft", "face"), 1, 1, False),
}
ZONES = (0.005, 0.01, 0.02, 0.03, 0.05, 0.08, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 1.0)      # widths to choose from, mm
ROUGHNESS = (0.2, 0.4, 0.8, 1.6, 3.2, 6.3, 12.5, 25)                                         # Ra in micrometres
TYPED = re.compile(r"\s*(?:±\s*(\d*\.?\d+)|([+-]?\d*\.?\d+)\s*/\s*([+-]?\d*\.?\d+))\s*")
# How a tolerance looks in a text on a sheet
TOLERANCE = re.compile(r"±|[│√]|[+-]\.?\d[\d.]*/|/[+-]\.?\d|\b(?:[A-HK-Pa-hk-p]|JS|js)\d{1,2} \(")


# ------------------------------------------------------------ names of features
def num(v):
    return f"{round(v, 3) + 0.0:g}"


def feature_id(kind, ax, *values, at=None):
    """hole:z:62, shaft:x:25, slot:z:6, face:y:-20:-, length:x:0:40. at: a centre, when equal holes differ in depth or form."""
    return ":".join([kind, AX[ax], *(v if isinstance(v, str) else num(v) for v in values)]) + (f"@{num(at[0])},{num(at[1])}" if at else "")


def parse_id(fid):
    """(kind, axis, numbers, extra). extra: the centre of a hole, or the side of a face."""
    try:
        text, _, at = str(fid).partition("@")
        kind, ax, *v = text.split(":")
        extra = tuple(float(q) for q in at.split(",")) if at else None
        if kind == "face":
            extra = v.pop()
            assert extra in ("+", "-")
        v = tuple(float(q) for q in v)
        assert ax in tuple(AX) and len(v) == {"hole": 1, "shaft": 1, "slot": 1, "face": 1, "length": 2}[kind]
        assert not at or kind == "hole" and len(extra) == 2
        return kind, AX.index(ax), v, extra
    except (AssertionError, KeyError, ValueError, IndexError):
        raise ValueError(f"{fid!r} is not the name of a feature. Names look like hole:z:62, shaft:x:25, slot:z:6, face:y:-20:- or "
                         "length:x:0:40, and `features` in manifest.json lists those of a part") from None


# --------------------------------------------------------------- texts
def _same(numbers, step):
    """Both limits with the same number of decimals, as many as the finer one needs. Zero has none and no sign."""
    n = max((len(f"{abs(v):.4f}".rstrip("0").split(".")[1]) for v in numbers), default=0)
    n = max(n, step)
    return ["0" if abs(v) < 5e-6 else f"{v:+.{n}f}" for v in numbers]


def deviations(upper, lower, units="mm", places=0):
    """"±0.1", "+0.030/0". places: fewest decimals. In inches there are four, or as many as asked for."""
    if units == "in":
        places = places or 4
        upper, lower = round(upper / 25.4, max(places, 4)), round(lower / 25.4, max(places, 4))
    u, l = _same((upper, lower), places)
    text = f"±{u[1:]}" if abs(upper + lower) < 5e-6 and upper > 0 else f"{u}/{l}"
    return re.sub(r"(?<![\d.])0\.", ".", text) if units == "in" else text


def size_limits(kind, nominal, value):
    """(upper, lower, class or "") in mm for a class (H7), a class of ISO 2768 (m) or limits that a person typed (+0.1/-0.05)."""
    value = str(value).strip()
    m = TYPED.fullmatch(value)
    if m:
        up, lo = (float(m[1]), -float(m[1])) if m[1] else (float(m[2]), float(m[3]))
        if up < lo:
            up, lo = lo, up
        if up - lo < 1e-9:
            raise ValueError(f"{value!r}: the upper and the lower limit are equal")
        if up - lo > max(2.0, 0.2 * nominal):
            raise ValueError(f"{value!r} is wider than the size {nominal:g} allows")
        return up, lo, ""
    if value in limits.GENERAL:
        if kind != "length":
            raise ValueError(f"{value!r} is a class for lengths. A {kind} takes a class such as {'k6' if kind == 'shaft' else 'H7'}")
        t = limits.general(nominal, value)
        if t is None:
            raise ValueError(f"ISO 2768 has no value for {nominal:g} mm in class {value}")
        return t, -t, ""
    letter, _ = limits.iso_class(value)
    if kind in ("hole", "slot") and letter.islower() or kind == "shaft" and letter.isupper():
        raise ValueError(f"{value}: holes and slots take capital letters (H7), shafts take small ones (k6)")
    return *limits.iso_limits(nominal, value), value


def size_text(kind, nominal, value, units="mm"):
    """What follows the number of a size: " H7 (+0.030/0)", " ±0.1"."""
    up, lo, cls = size_limits(kind, nominal, value)
    limits_ = deviations(up, lo, units, 4 if units == "in" else 3) if cls else deviations(up, lo, units)
    return f" {cls} ({limits_})" if cls else f" {limits_}"


def frame_text(symbol, value, datums, units="mm", round_zone=False):
    v = f"{value / 25.4:.4f}".lstrip("0") if units == "in" else f"{value:g}"
    return "│" + "│".join([GEOMETRIC[symbol][0], ("Ø" if round_zone else "") + v, *datums]) + "│"


def entry_text(e, units="mm"):
    """The text of one entry as it stands on the sheet, without the size that it belongs to."""
    kind, _, v, _ = parse_id(e["feature"])
    if e["type"] == "size":
        return size_text(kind, v[1] - v[0] if kind == "length" else v[0], e["value"], units).strip()
    if e["type"] == "roughness":
        return f"√Ra {e['value']:g}"
    zone = GEOMETRIC[e["symbol"]][4] and kind in ("hole", "shaft") and e["symbol"] != "parallelism"
    return frame_text(e["symbol"], e["value"], e.get("datums") or [], units, zone)


def check_entry(e):
    """Is this entry well formed? ValueError says what is wrong. Whether the part has the feature is seen when it is drawn."""
    if not isinstance(e, dict):
        raise ValueError("each tolerance must be an object")
    odd = set(e) - set(KEYS)
    if odd:
        raise ValueError(f"unknown key {', '.join(sorted(odd))}. Known keys: {', '.join(KEYS)}")
    kind, _, v, _ = parse_id(e.get("feature"))
    t, value, symbol, datums = e.get("type"), e.get("value"), e.get("symbol"), e.get("datums") or []
    if t == "size":
        if kind == "face":
            raise ValueError("a face has no size. Give it flatness, perpendicularity, parallelism, run-out or a roughness")
        size_limits(kind, v[1] - v[0] if kind == "length" else v[0], value)
    elif t == "roughness":
        if kind == "length":
            raise ValueError("a roughness belongs to a surface, not to a length")
        if value not in ROUGHNESS:
            raise ValueError(f"roughness Ra must be one of {', '.join(f'{q:g}' for q in ROUGHNESS)}")
    elif t == "geometric":
        if symbol not in GEOMETRIC:
            raise ValueError(f"symbol must be one of {', '.join(GEOMETRIC)}")
        _, on, least, most, _ = GEOMETRIC[symbol]
        if kind not in on:
            raise ValueError(f"{symbol} cannot stand on a {kind}, only on: {', '.join(on)}")
        if type(value) not in (int, float) or not 0 < value <= 5:
            raise ValueError(f"{symbol}: value is the width of the zone in mm, such as {', '.join(f'{z:g}' for z in ZONES[1:7])}")
        if not isinstance(datums, list) or not all(isinstance(q, str) and re.fullmatch("[A-Z]", q) for q in datums) or len(set(datums)) < len(datums):
            raise ValueError(f"{symbol}: datums is a list of letters, such as [\"A\"]")
        if not least <= len(datums) <= most:
            raise ValueError(f"{symbol} takes {least if least == most else f'{least} to {most}'} datum(s)")
    else:
        raise ValueError("type must be size, geometric or roughness")
    return e


# ------------------------------------------------------- printing them on one sheet
def exact_size(span, places, held):
    """Does this size run between toleranced places, or from a datum of theirs to one? From any other edge it needs a tolerance."""
    near = lambda v, qs: any(abs(v - q) < NEAR for q in qs)
    return any(near(v, places) for v in span) and all(near(v, places) or near(v, held) for v in span)


class Tolerances:
    """The approved entries of one part, handed out to whatever writes the matching size. Every one has to be handed out once."""

    def __init__(self, entries, opts):
        self.opts, self.rows = opts, []
        for e in entries or []:
            kind, ax, v, extra = parse_id(e["feature"])
            self.rows.append(dict(e=e, kind=kind, ax=ax, v=v, extra=extra, text=entry_text(e, opts.units), printed=False))
        self.exact, self.held = {}, {}                   # "x": places that a position tolerance refers to, "pcd": pitch circles. held: its datums

    def _find(self, types, kind, ax, values, centres=()):
        for r in self.rows:
            if r["e"]["type"] in types and r["kind"] == kind and r["ax"] == ax and len(values) == len(r["v"]) and \
                    all(abs(a - b) < NEAR for a, b in zip(values, r["v"])) and \
                    (kind != "hole" or not r["extra"] or any(abs(c[0] - r["extra"][0]) < 0.02 and abs(c[1] - r["extra"][1]) < 0.02 for c in centres)):
                yield r

    def size(self, kind, ax, d, centres=()):
        """Text after the number of a diameter or a width, or nothing."""
        r = next(self._find(("size",), kind, ax, (d,), centres), None)
        if not r:
            return ""
        r["printed"] = True
        return " " + r["text"]

    def length(self, ax, lo, hi):
        r = next(self._find(("size",), "length", ax, (lo, hi)), None)
        if not r:
            return ""
        r["printed"] = True
        return " " + r["text"]

    def position(self, kind, ax, sizes, centres=()):
        """Datums of the position tolerance on one of these diameters, or None."""
        return next((r["e"].get("datums") or [] for d in sizes for r in self._find(("geometric",), kind, ax, (d,), centres) if r["e"]["symbol"] == "position"), None)

    def fix(self, what, *values):
        """The sizes that lead to these places are theoretically exact (ISO 1101): the zone stands there, so they have no tolerance of their own."""
        self.exact.setdefault(what, set()).update(round(v, 3) for v in values)

    def hold(self, what, *values):
        """A datum of a position tolerance lies here."""
        self.held.setdefault(what, set()).update(round(v, 3) for v in values)

    def is_exact(self, ax, span):
        return exact_size(span, self.exact.get(AX[ax], ()), self.held.get(AX[ax], ()))

    def marks(self, kind, ax, d, centres=()):
        """Tolerance frames and roughness for the note on this feature, one line each."""
        out = []
        for r in self._find(("geometric", "roughness"), kind, ax, (d,), centres):
            if not r["printed"]:
                r["printed"] = True
                out.append(r["text"])
        return out

    def on_axis(self, r):
        return r["e"]["type"] == "geometric" and r["kind"] in ("hole", "shaft") and GEOMETRIC[r["e"]["symbol"]][4]

    def needs_note(self, kind, ax, d, centres=(), room=1e9):
        """Should this size stand at a leader and not in a dimension line? When something holds for its axis, the frame has to
        stand with the size (ISO 1101). And when size and limits are wider than `room` (in text heights), they would stick out."""
        size = next(self._find(("size",), kind, ax, (d,), centres), None)
        return bool(size) and text_width("2X Ø00.0 " + size["text"], 1) > room or \
            any(self.on_axis(r) for r in self._find(("geometric",), kind, ax, (d,), centres))

    def left(self):
        """{feature: its rows} for frames and roughness that no note has taken yet."""
        out = {}
        for r in self.rows:
            if not r["printed"] and r["e"]["type"] != "size":
                out.setdefault(r["e"]["feature"], []).append(r)
        return out

    def report(self):
        """For the checker: what had to be printed."""
        return [dict(feature=r["e"]["feature"], type=r["e"]["type"], text=r["text"], datums=r["e"].get("datums") or [], printed=r["printed"]) for r in self.rows]


# ---------------------------------------------------- what a sheet offers for tolerancing
def feature_list(F, dims, plan, neighbours, hole_groups):
    """Every feature that can carry a tolerance, with what an engineer would want to know about it.

    F: features in the drawing frame. dims: the linear dimensions on the sheet. plan: PartPlan.describe().
    neighbours: SimpleNamespace(fits, bolts, seats) in the drawing frame."""
    near = lambda table, d: next((v for k, v in table.items() if abs(k - d) < NEAR), None)
    letters = [("face", "xyz".index(q["axis"]), q["at"], L) for L, q in plan["datums"].items()]
    letters += [("round", "xyz".index(q["axis"]), q["diameter"], L) for L, q in plan["round_datums"].items()]
    letters += [("round", 0, plan["axis_datum"], "A")] if plan["axis_datum"] else []
    letter = lambda what, ax, v: next((L for w, a, q, L in letters if w == what and a == ax and abs(q - v) < 0.02), None)
    out, round_ = [], {}

    def mate(row, d):
        fit, bolt = near(neighbours.fits, d), near(neighbours.bolts, d)
        if fit:
            row["fits"] = dict(part=fit[3], name=fit[2], diameter=round(fit[4], 3), bearing=fit[0] == 2)
        if bolt and row["kind"] == "hole":
            row["screw"] = dict(diameter=round(bolt[0], 3), name=bolt[1])
        if letter("round", row["axis_no"], d):
            row["datum"] = letter("round", row["axis_no"], d)
        del row["axis_no"]
        return row
    threads = {}
    for g in hole_groups:
        h, sizes = g[0], {}
        for d, lo, hi in h.steps or [(h.d, h.lo, h.hi)]:
            sizes.setdefault(round(d, 3), []).append(round(hi - lo, 3))
        for d, deep in sizes.items():
            if h.thread and abs(h.d - d) < NEAR:         # its limits come with the thread
                threads.setdefault((h.ax, h.thread), []).extend(g)
            else:
                round_.setdefault((h.ax, d), []).append((g, deep, h))
    for (ax, d), sets in sorted(round_.items(), key=lambda kv: -kv[0][1]):
        for g, deep, h in sets:
            at = min(q.c for q in g)
            out.append(mate(dict(id=feature_id("hole", ax, d, at=at if len(sets) > 1 else None), kind="hole", axis_no=ax, axis="xyz"[ax], diameter=d,
                                 count=len(g), lengths=deep, through=bool(h.thru), centres=[[round(v, 3) for v in q.c] for q in g[:8]]), d))
    for (ax, t), g in threads.items():
        out.append(dict(kind="thread", axis="xyz"[ax], thread=t, count=len(g), centres=[list(q) for q in sorted({(round(h.c[0], 3), round(h.c[1], 3)) for h in g})[:8]],
                        note="no tolerance here: the class of a thread is a question for the person"))
    bosses = {}
    for m in F.bosses:
        bosses.setdefault((m.ax, round(2 * m.r, 3)), []).append(m)
    for (ax, d), ms in sorted(bosses.items(), key=lambda kv: -kv[0][1]):
        out.append(mate(dict(id=feature_id("shaft", ax, d), kind="shaft", axis_no=ax, axis="xyz"[ax], diameter=d, count=len(ms),
                             length=round(max(m.hi - m.lo for m in ms), 3), along=[[round(m.lo, 3), round(m.hi, 3)] for m in ms[:4]]), d))
    slots = {}
    for s in F.slots:
        slots.setdefault((s.ax, round(s.w, 3)), []).append(s)
    for (ax, w), ss in slots.items():
        out.append(dict(id=feature_id("slot", ax, w), kind="slot", axis="xyz"[ax], width=w, length=round(ss[0].cc + ss[0].w, 3),
                        depth=round(ss[0].hi - ss[0].lo, 3), through=bool(ss[0].thru), count=len(ss)))
    faces = {}
    for f in F.faces:
        if f.kind == "plane" and f.ax >= 0 and id(f) not in F.taken:
            faces.setdefault((f.ax, round(f.off, 3), "+" if f.n[f.ax] > 0 else "-"), []).append(f)
    total = sum(f.area for f in F.faces) or 1
    rows = []
    for (ax, at, side), fs in faces.items():
        area, L = sum(f.area for f in fs), letter("face", ax, at)
        touch = sorted({p for a, off, s, p in neighbours.seats if a == ax and abs(off - at) < 0.02 and s == side})
        rows.append((bool(L), bool(touch), area, dict(id=feature_id("face", ax, at, side), kind="face", axis="xyz"[ax], at=at, faces=side + "xyz"[ax],
                                                      area_percent=round(100 * area / total, 1), **({"datum": L} if L else {}), **({"touches": touch} if touch else {}))))
    out += [r for *_, r in sorted(rows, key=lambda q: q[:3], reverse=True)[:12]]
    seen = set()
    for q in dims:
        span = q.get("span")
        if span and q["axis"] in AX and span[1] - span[0] > 0.4:
            i = feature_id("length", AX.index(q["axis"]), *span)
            if i not in seen:
                seen.add(i)
                out.append(dict(id=i, kind="length", axis=q["axis"], size=round(span[1] - span[0], 3), view=q["view"]))
    return out
