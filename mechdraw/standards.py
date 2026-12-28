"""Drafting constants. Change drawing conventions here, not in the layout code."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

from .limits import GENERAL_NAMES
from .tolerances import check_entry

# name: (width, height) landscape, mm
SHEETS = {
    "A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841),
    "ANSI A": (279.4, 215.9), "ANSI B": (431.8, 279.4), "ANSI C": (558.8, 431.8),
    "ANSI D": (863.6, 558.8), "ANSI E": (1117.6, 863.6),
}
ISO_SERIES = ["A4", "A3", "A2", "A1", "A0"]
ANSI_SERIES = ["ANSI A", "ANSI B", "ANSI C", "ANSI D", "ANSI E"]

# ISO 5455 preferred scales plus the commonly accepted intermediate ones, large to small.
SCALES = [50, 20, 10, 5, 4, 3, 2, 1, 1 / 2, 1 / 2.5, 1 / 3, 1 / 4, 1 / 5, 1 / 8, 1 / 10, 1 / 15, 1 / 20, 1 / 25,
          1 / 50, 1 / 100, 1 / 200, 1 / 500]


# The scales that ISO 5455 and SP 46 recommend. The others in SCALES are for the exceptional case only.
PREFERRED = [s for s in SCALES if round(max(s, 1 / s), 6) in (1, 2, 5, 10, 20, 50, 100, 200, 500)]


def usable_scales(standard="ISO"):
    """Scales to try, large to small. An intermediate one stays only when the next recommended one is much smaller."""
    if standard != "ISO":
        return list(SCALES)
    return [s for s in SCALES if s in PREFERRED or max(p for p in PREFERRED if p < s) < 0.59 * s]


# Dimension lines, mm on paper: at least 8 from the outline and from each other. Narrower only when a side is crowded.
DIM_FIRST, DIM_STEP, DIM_STEP_TIGHT, DIM_LANES = 10.0, 8.0, 7.0, 5
DIM_CLEAR = 3.0                                  # least distance of a dimension line from an outline that it runs along
EXT_GAP, EXT_PAST = 0.8, 2.0                        # extension line: gap to the part, and how far it passes the dimension line
SPECK = 0.25                                        # an outline shorter than half its own width shows nothing: a slip of the kernel
LINE_GAP = 0.7                                      # ISO 128: smallest distance between parallel lines, so that they stay apart in a copy
THREAD_GAP = 0.7                                    # ISO 6410: smallest distance between the crest and the root line of a thread


def scale_text(s):
    return f"{s:g}:1" if s >= 1 else f"1:{round(1 / s, 2):g}"


# ISO 128 line group 0.5: wide 0.5, narrow 0.25 (ratio 2:1). Large sheets step up one group.
# name: (width factor of the wide line, dash pattern mm, colour, DXF colour index, DXF linetype)
LAYERS = {
    "VISIBLE": (1.0, None, "#000000", 7, "CONTINUOUS"),
    "SMOOTH": (0.36, None, "#4a4a4a", 8, "CONTINUOUS"),
    "HIDDEN": (0.5, (2.4, 1.2), "#333333", 3, "DASHED"),
    "CENTER": (0.36, (7, 1.2, 1.2, 1.2), "#000000", 1, "CENTER"),
    "PHANTOM": (0.36, (7, 1.2, 1.2, 1.2, 1.2, 1.2), "#555555", 6, "PHANTOM"),
    "CUTTING": (0.36, (7, 1.2, 1.2, 1.2), "#000000", 1, "CENTER"),      # narrow; its ends are drawn wide (ISO 128)
    "DIM": (0.36, None, "#000000", 4, "CONTINUOUS"),
    "HATCH": (0.36, None, "#000000", 9, "CONTINUOUS"),
    "THREAD": (0.5, None, "#000000", 2, "CONTINUOUS"),
    "BORDER": (1.4, None, "#000000", 7, "CONTINUOUS"),
    "TABLE": (0.5, None, "#000000", 7, "CONTINUOUS"),
    "TEXT": (0.5, None, "#000000", 7, "CONTINUOUS"),
}


PART_KEYS = ("name", "material", "finish", "kind", "plan", "tolerances")
VIEWS = ("front", "top", "bottom", "right", "left", "back")
SIDES = ("+x", "-x", "+y", "-y", "+z", "-z")
PLAN_KEYS = ("front", "up", "views", "section", "origin", "datums", "scale", "details", "notes", "dims", "skip_dims", "auxiliary")   # docs/PLAN_OVERRIDES.md
TYPES = {str: "text", bool: "true or false", int: "a whole number", list: "a list", dict: "an object"}


@dataclass
class Options:
    """Everything the user can choose. The web form and the CLI both fill this in."""
    sheet: str = "A3"                 # a SHEETS key, or "auto"
    standard: str = "ISO"             # ISO | ASME: text placement, title block, notes position
    projection: str = "first"         # first | third
    units: str = "mm"                 # mm | in
    decimals: int = 2                 # trailing zeros are dropped on metric sheets
    assembly_sheet: bool = True
    exploded_sheet: bool = True
    part_sheets: bool = True
    hidden_lines: str = "auto"        # auto | show | none
    tangent_edges: bool = False
    sections: bool = True
    datums: bool = True
    isometric: bool = True
    shaded_iso: bool = True
    dimension_style: str = "auto"     # auto | baseline | ordinate
    scale: str = "auto"               # auto | "1:2"
    up_axis: str = "auto"             # auto | y | z: which model axis points up on the sheet
    surface_finish: str = ""          # general roughness, e.g. "Ra 3.2"
    general_tolerance: str = ""       # for sizes without one of their own: f | m | c | v (classes of ISO 2768), or the text of a house rule
    revision_block: bool = True
    hole_tables: bool = True          # tabulate holes when a face carries many
    company: str = ""
    project: str = ""
    drawn_by: str = ""
    checked_by: str = ""
    approved_by: str = ""
    revision: str = "A"
    date: str = ""
    number_prefix: str = ""
    default_finish: str = ""
    coating: str = ""                 # "" | before | after: sizes hold before or after coating (a note on parts with a finish)
    notes: list = field(default_factory=list)
    parts: dict = field(default_factory=dict)   # part id -> {material, finish, kind, name, plan, tolerances}
    formats: list = field(default_factory=lambda: ["pdf", "dxf", "svg"])

    @classmethod
    def from_dict(cls, d):
        """Refuses unknown names and wrong types with a message that says what is allowed, so a typing error cannot pass unseen."""
        if not isinstance(d or {}, dict):
            raise ValueError("options must be an object")
        o, given = cls(), {k: v for k, v in (d or {}).items() if v is not None}
        for k, v in given.items():
            if k not in cls.__dataclass_fields__:
                raise ValueError(f"Unknown option {k!r}. Known options: {', '.join(cls.__dataclass_fields__)}")
            want = type(getattr(o, k))
            if want is str and type(v) in (int, float):
                v = str(v)                               # a revision or number typed without quotes
            if type(v) is not want:
                raise ValueError(f"{k} must be {TYPES[want]}")
            setattr(o, k, v)
        o.validate()
        return o

    def general_text(self):
        """"ISO 2768-m", the text of the person, or nothing."""
        t = self.general_tolerance.strip()
        return f"ISO 2768-{t}" if t in GENERAL_NAMES else t.upper()

    def validate(self):
        def need(ok, msg):
            if not ok:
                raise ValueError(msg)
        need(self.sheet == "auto" or self.sheet in SHEETS, f"Unknown sheet size {self.sheet!r}")
        need(self.standard in ("ISO", "ASME"), "standard must be ISO or ASME")
        need(self.projection in ("first", "third"), "projection must be first or third")
        need(self.units in ("mm", "in"), "units must be mm or in")
        need(self.hidden_lines in ("auto", "show", "none"), "hidden_lines must be auto, show or none")
        need(self.dimension_style in ("auto", "baseline", "ordinate"), "dimension_style must be auto, baseline or ordinate")
        need(self.up_axis in ("auto", "y", "z"), "up_axis must be auto, y or z")
        need(self.coating in ("", "before", "after"), "coating must be before, after or empty")
        need(0 <= self.decimals <= 4, "decimals must be 0 to 4")
        need(self.scale == "auto" or parse_scale(self.scale), "scale must be auto or a ratio such as 1:2")
        need(len(self.general_tolerance) <= 40, "general_tolerance must be f, m, c, v or a text of at most 40 characters")
        need(all(isinstance(t, str) for t in self.notes + self.formats), "notes and formats must be lists of text")
        need(set(self.formats) <= {"pdf", "dxf", "svg", "png"}, "formats may hold pdf, dxf, svg and png")
        for pid, p in self.parts.items():
            need(isinstance(p, dict), f"parts.{pid} must be an object")
            odd = set(p) - set(PART_KEYS)
            need(not odd, f"parts.{pid}: unknown key {', '.join(sorted(odd))}. Known keys: {', '.join(PART_KEYS)}")
            need(p.get("kind") in (None, "make", "buy"), f"parts.{pid}: kind must be make or buy")
            plan = p.get("plan") or {}
            need(isinstance(plan, dict), f"parts.{pid}: plan must be an object")
            odd = set(plan) - set(PLAN_KEYS)
            need(not odd, f"parts.{pid}.plan: unknown key {', '.join(sorted(odd))}. Known keys: {', '.join(PLAN_KEYS)}")
            see, cut, scale = plan.get("views") or [], plan.get("section"), plan.get("scale")
            need(isinstance(see, list) and all(isinstance(v, str) for v in see) and set(see) <= set(VIEWS), f"parts.{pid}.plan.views may hold {', '.join(VIEWS)}")
            need(not scale or parse_scale(scale), f"parts.{pid}.plan.scale must be a ratio such as 1:2")
            for k in ("front", "up"):
                need(not plan.get(k) or plan[k] in SIDES, f"parts.{pid}.plan.{k} must be one of {', '.join(SIDES)}")
            need(not (plan.get("front") and plan.get("up")) or plan["front"][1] != plan["up"][1], f"parts.{pid}.plan: front and up must be two different axes")
            need(cut in (None, False) or isinstance(cut, dict) and set(cut) <= {"view", "axis", "at"} and (cut.get("view") in VIEWS or not cut.get("view") and cut.get("axis") in ("x", "y", "z"))
                 and type(cut.get("at", 0)) in (int, float), f'parts.{pid}.plan.section must look like {{"view": "right", "at": 12.5}}, {{"axis": "y", "at": 0}} or false')
            num = lambda v: isinstance(v, list) and all(type(n) in (int, float) for n in v)
            for k in ("dims", "skip_dims"):
                q = plan.get(k) or {}
                need(isinstance(q, dict) and set(q) <= set("xyz") and all(map(num, q.values())),
                     f'parts.{pid}.plan.{k} must look like {{"x": [12.5, 40]}}')
            need(isinstance(plan.get("notes") or [], list) and all(
                isinstance(q, str) or isinstance(q, dict) and set(q) == {"text", "view", "at"} and num(q["at"]) and len(q["at"]) == 2
                for q in plan.get("notes") or []),
                f'parts.{pid}.plan.notes: each note is text, or {{"text": "KEEP FREE OF SCRATCHES", "view": "front", "at": [10, 5]}}')
            need(isinstance(p.get("tolerances") or [], list), f"parts.{pid}.tolerances must be a list")
            for q in p.get("tolerances") or []:
                try:
                    check_entry(q)
                except ValueError as e:
                    raise ValueError(f"parts.{pid}.tolerances: {e}") from None

    def to_dict(self):
        return asdict(self)


def parse_scale(t):
    try:
        a, b = str(t).split(":")
        a, b = float(a), float(b)
        return a / b if a > 0 and b > 0 else None
    except Exception:
        return None


# Density in g/cm3, for the mass field. Longest key wins.
DENSITY = {
    "ALUMINIUM": 2.70, "ALUMINUM": 2.70, "6061": 2.70, "6082": 2.70, "7075": 2.81, "5052": 2.68, "2024": 2.78,
    "STAINLESS": 7.95, "304": 7.95, "316": 7.98, "STEEL": 7.85, "S235": 7.85, "S355": 7.85, "C45": 7.85, "1045": 7.85,
    "4140": 7.85, "42CRMO4": 7.85, "EN8": 7.85, "CAST IRON": 7.2, "GREY IRON": 7.2, "EN-GJL": 7.2, "BRASS": 8.5,
    "BRONZE": 8.8, "COPPER": 8.96, "TITANIUM": 4.43, "TI-6AL-4V": 4.43, "ABS": 1.04, "PLA": 1.24, "PETG": 1.27,
    "NYLON": 1.14, "PA6": 1.14, "PA12": 1.01, "POM": 1.41, "DELRIN": 1.41, "ACETAL": 1.41, "PEEK": 1.32, "PTFE": 2.2,
    "ACRYLIC": 1.18, "POLYCARBONATE": 1.2, "RUBBER": 1.2,
}


def density(material):
    m = (material or "").upper()
    hit = max((k for k in DENSITY if k in m), key=len, default=None)
    return DENSITY[hit] if hit else None


def mass_text(volume_mm3, material, units="mm"):
    return mass_sum([(volume_mm3, material, 1)], units)


def mass_sum(parts, units="mm"):
    """parts: [(volume in mm3, material, quantity)]. Nothing when one density is not known: a partial sum would mislead."""
    if not all(density(m) for _, m, _ in parts):
        return ""
    g = sum(v / 1000 * density(m) * n for v, m, n in parts)
    if units == "in":
        return f"{g / 453.592:.3g} lb"
    return f"{g / 1000:.2f} kg" if g >= 1000 else f"{g:.3g} g"
