"""Detail drawing of one part: plan the views, plan the dimensions, fit the sheet."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from itertools import combinations, groupby
from types import SimpleNamespace

import numpy as np

from . import raster, tilt
from .canvas import Arc, Text
from .features import AX, _vertices, bolt_circle, fillet_runs, flank_angle, group_holes, others, r3, recesses, turned_axis
from .frame import measure_notes, new_sheet, notes_block, revision_block, table, text_height, title_block
from .layout import GAP, arrange, centre, commit, free_spot, translate
from .orient import frame_map, orient
from .projection import DIRS as ALONG, FRAMES as AXES, clip_circle, hlr_task, project, section, sections
from .jobs import run_many
from .standards import ANSI_SERIES, ISO_SERIES, LINE_GAP, SHEETS, mass_text, parse_scale, scale_text, usable_scales
from .tolerances import Tolerances, feature_list
from .view import View, fmt

base = lambda v: v.split("#")[0]              # "right#0" is a cut that stands free on the sheet, seen like the right view


class Seen(dict):
    """Directions by the name of the view. A free cut looks the same way as the view it is named after."""

    def __missing__(self, v):
        if "#" not in v:
            raise KeyError(v)
        return self[base(v)]


DIRS, FRAMES = Seen(ALONG), Seen(AXES)
AXN = {"x": 0, "y": 1, "z": 2}
CENTRES = ("hole", "slot", "boss", "pattern centre")
ASKED = 80                                       # weight of a dimension that the options ask for: more than any feature, less than the overall size
LETTERS = "ABCDEFGHJKLMNPRTUVWY"         # I, O, Q, S, X and Z are not used: they read as numbers
AXIS = 0.15                                      # a bore or boss of this share of the part size shows its axis in every view
BORE = 12.0                                      # mm on paper: from here on the diameter of a bore fits as a dimension on its section


class PartPlan:
    """What to draw. Built automatically; every field can be overridden through options.parts[id].plan."""

    def __init__(self, part, opts, threads=None, up="z", fits=None, near=None):
        self.part, self.opts, self.fits = part, opts, fits or {}
        own = opts.parts.get(part.id) or {}
        self.over, self.tolerances = dict(own.get("plan") or {}), own.get("tolerances") or []
        self.shape, self.F = orient(part.shape, self.over, up)
        self.near = SimpleNamespace(fits=self.fits, bolts=(near or {}).get("bolts") or {}, seats=self._seats((near or {}).get("seats") or []))
        self.threads_inferred = 0
        for h in self.F.holes:
            for d, t in (threads or {}).items():
                if abs(h.d - d) < 5e-3:
                    h.thread = t
                    self.threads_inferred += 1
        self.turned = turned_axis(self.F)
        self.views, self.sections, self.filler, self.removed, self._cl = [], {}, False, [], None
        self.seen = {}, {}                               # caches for Dims: round edges per view, points on an edge
        self._views()
        # The picture shows the end that carries the detail, like the views do.
        self.picture = "iso_left" if self.best_end < 0 and "left" in self.views and "right" not in self.views else "iso"
        self.tilts = tilt.find(self.shape, self.F, opts) if self.over.get("auxiliary", True) and not self.turned else []
        self.tilts = [t for t in self.tilts if any(DIRS[v][0] == t.p for v in self.views)]
        self._datums()
        for t in self.tilts:
            t.set_origin(self.origin)

    def _seats(self, seats):
        """Faces that touch another part, in the drawing frame: [(axis, position, "+" or "-", partner)]."""
        move, out = frame_map(self.part.shape, self.shape) if seats else None, []
        for point, normal, partner in seats if move else ():
            n, q = move[0] @ np.array(normal, float), move[0] @ np.array(point, float) + move[1]
            ax = int(np.argmax(np.abs(n)))
            if abs(n[ax]) > 0.999:
                out.append((ax, float(q[ax]), "+" if n[ax] > 0 else "-", partner))
        return out

    # ------------------------------------------------------------- views
    def _views(self):
        F, o = self.F, self.over
        third = self.opts.projection == "third"
        self.best_end = -1                               # of a turned part: +1 right, -1 left, 0 both ends are alike
        blind = [h for h in F.holes if not h.thru or h.cbore or h.csk or len(h.steps) > 2]
        if self.turned:
            bore = [h for h in F.holes if h.ax == 0 and math.hypot(*h.c) < 1e-2]
            off = [h for h in F.holes if not (h.ax == 0 and math.hypot(*h.c) < 1e-2)]
            flats = [f for f in F.faces if f.kind == "plane" and f.ax in (1, 2) and not F.in_slot(f) and id(f) not in F.taken]
            axial = [h for h in off if h.ax == 0]
            self.views = ["front"]
            cut = self.opts.sections and "section" not in o
            sees = {1: 0, -1: 0}                         # what each end view would show of flats, pockets and teeth
            hidden = []
            for kind, f in [("flat", f) for f in flats] + [("cyclic", c) for c in F.cyclic if c.ax == 0]:
                ends = [e for e in (1, -1) if self._open_to(kind, f, e)]
                for e in ends:
                    sees[e] += 3
                if not ends:
                    hidden.append((kind, f))
            if cut:
                self._cross_sections(hidden, third)
            end = [h for h in axial if not h.thru or h.cbore] + [h for h in bore if h.cbore or not h.thru]
            cutbore = any(h.d > 0.1 * F.size[1] or not h.thru for h in bore)
            # The section along the axis says all there is to say about a round bore. An end view would repeat it.
            if axial or (bore and not (cut and cutbore)) or sees[1] or sees[-1] or (hidden and not self.removed) or any(s.ax == 0 for s in F.slots):
                # Show the end that carries the detail.
                self.best_end = e = sees[1] - sees[-1] + sum(h.entry for h in end if h in axial) + 0.5 * sum(h.entry for h in end if h in bore)
                self.views.append("right" if e > 0 else "left" if e < 0 else ("right" if third else "left"))
            if any(h.ax == 1 for h in off) or any(s.ax == 1 for s in F.slots):
                self.views.append("top")
            if cutbore or axial:
                self.sections["front"] = (2, 0.0)
        else:
            thin = F.size[2] < 0.2 * max(F.size[0], F.size[1])
            need = {"front"}
            along = lambda ax: [h for h in F.holes if h.ax == ax] + [s for s in F.slots if s.ax == ax]
            for ax, nm in ((2, ("front", "back")), (1, ("top", "bottom")), (0, ("right", "left"))):
                blind_ = [h for h in along(ax) if not h.thru]
                at = {(h.entry, r3(h.c[0]), r3(h.c[1])) for h in blind_}
                one = [h.entry for h in along(ax) if getattr(h, "cbore", 0) or getattr(h, "csk", 0)]
                if any(h.entry > 0 for h in blind_) or sum(one) > 0:
                    need.add(nm[0])
                # A blind feature on the far side needs its own view, unless the near side has the same one ("EACH END").
                if any(h.entry < 0 and (1, r3(h.c[0]), r3(h.c[1])) not in at for h in blind_) or (sum(one) < 0 and ax != 2):
                    need.add(nm[1])
                if not need & set(nm) and along(ax) + [m for m in F.bosses if m.ax == ax] + [c for c in F.cyclic if c.ax == ax]:
                    need.add(nm[0])
            prof = {ax: sum(1 for r in F.rounds if r.ax == ax) + sum(2 for a, _ in F.angled if a == ax)
                    + sum(1 for c in F.chamfers if c[0] == ax and c[1] > 0.04 * max(F.size)) for ax in (0, 1)}
            inner = lambda ax: any(abs(f.off - F.box[ax]) > 1e-2 and abs(f.off - F.box[ax + 3]) > 1e-2 for f in F.planes(ax))
            if (prof[1] or (not thin and inner(1) and inner(2))) and not need & {"top", "bottom"}:
                need.add("top")
            if prof[0] and not need & {"right", "left"}:
                need.add("right")
            self.filler = need == {"front"}
            if self.filler:
                need.add("top" if F.size[0] > 1.6 * F.size[1] else "right")
            self.views = [v for v in ("front", "top", "bottom", "right", "left", "back") if v in need]
        if o.get("views"):
            self.views = ["front"] + [v for v in o["views"] if v in DIRS and v != "front"]
        if not self.turned and (blind or [h for h in F.holes if h.ax == 2 and h.d > 0.25 * F.size[1]]):
            self._pick_section(blind)
        if "section" in o:
            self.sections = {}
            s = o["section"]
            if s:
                v = s.get("view")
                ax = DIRS[v][0] if v else AXN[s["axis"]]
                v = v or next((k for k in self.views if DIRS[k][0] == ax and k != "front"),
                              {2: "front", 1: "top", 0: "right"}[ax])
                if v not in self.views:
                    self.views.append(v)
                at = float(s.get("at", (F.box[ax] + F.box[ax + 3]) / 2))
                if not F.box[ax] < at < F.box[ax + 3]:
                    raise ValueError(f"plan.section: {AX[ax]} = {at:g} does not cut the part, which goes from {F.box[ax]:g} to {F.box[ax + 3]:g}")
                self.sections[v] = (ax, at)
        if not self.opts.sections:
            self.sections = {}

    def radius_at(self, x):
        """Outside radius of a turned part at position x along its axis."""
        r = [m.r for m in self.F.bosses if m.ax == 0 and math.hypot(m.loc[1], m.loc[2]) < 1e-2 and m.lo - 1e-3 <= x <= m.hi + 1e-3]
        return max(r) if r else None

    def _open_to(self, kind, f, sign):
        """Can this flat, pocket wall or tooth form be seen from the +x or -x end of a turned part?"""
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN
        if self._cl is None:
            self._cl = BRepClass3d_SolidClassifier(self.shape)
        if kind == "flat":                               # a point just clear of the face
            lo, hi = f.box[0], f.box[3]
            y, z = ((f.box[k] + f.box[k + 3]) / 2 + 0.02 * f.n[k] for k in (1, 2))
        else:                                            # a point in the gap between two teeth
            lo, hi = f.lo, f.hi
            t, r = math.radians(f.a_tip + (0 if f.internal else 180 / f.n)), (f.tip + f.root) / 4
            y, z = f.c[0] + r * math.cos(t), f.c[1] + r * math.sin(t)
        a, b = (hi, self.F.box[3]) if sign > 0 else (lo, self.F.box[0])
        for i in range(25):
            self._cl.Perform(gp_Pnt(a + (b - a) * (i + 0.5) / 25, y, z), 1e-6)
            if self._cl.State() == TopAbs_IN:
                return False
        return True

    def _cross_sections(self, hidden, third):
        """Flats, keyways and teeth that no end view shows get a cut across the shaft."""
        cuts = [(f.lo, f.hi, k, f) if k == "cyclic" else (f.box[0], f.box[3], k, f) for k, f in hidden]
        for q in self.F.slots:
            if q.ax != 0 and not q.thru and abs(q.c[1]) < 1e-3:       # c = (x, off-axis position)
                half = (q.cc / 2 if q.dir == 0 else 0)
                cuts.append((q.c[0] - half, q.c[0] + half, "slot", q))
        for lo, hi, kind, f in sorted(cuts, key=lambda c: (c[0], c[1])):
            hit = next((r for r in self.removed if r["lo"] < hi - 1e-3 and r["hi"] > lo + 1e-3), None)
            if hit:                                      # one cut can show everything it passes through
                hit["lo"], hit["hi"] = max(hit["lo"], lo), min(hit["hi"], hi)
            else:
                hit = dict(lo=lo, hi=hi, items=[])
                self.removed.append(hit)
            hit["items"].append((kind, f))
        self.removed = self.removed[:3]
        for i, r in enumerate(self.removed):
            r["at"], r["view"] = r3((r["lo"] + r["hi"]) / 2 + 0.07 * (r["hi"] - r["lo"])), f"{'right' if third else 'left'}#{i}"

    def _pick_section(self, blind):
        """One full section through the plane that explains the most internal detail. The main bore counts more than a screw hole."""
        F, D = self.F, max(self.F.size)
        best = None
        for h in F.holes:
            for ax in others(h.ax):
                at = h.c[others(h.ax).index(ax)]
                middle = abs(at - (F.box[ax] + F.box[ax + 3]) / 2) < 1e-2
                busy = any(g.ax == ax for g in F.holes + F.slots + F.bosses + F.cyclic)
                if ax == 2 and (busy or not middle or not self._mirrored(ax, at)):       # the front view itself is cut only when
                    continue                                                             # that hides nothing: a symmetrical part
                hit = [g for g in F.holes if g.ax != ax and abs(g.c[others(g.ax).index(ax)] - at) < 1e-2]
                kinds = {(max([g.d] + [s[0] for s in g.steps]), bool(g.cbore), bool(g.csk), g.thru) for g in hit}
                score = 3 * sum((2 if (k[1] or k[2] or not k[3]) else 1) * (0.2 + 4 * k[0] / D) for k in kinds) + 0.15 * min(4, len(hit))
                nm = [v for v in self.views if DIRS[v][0] == ax]
                score += (1.0 if nm else 0) + (1.0 if middle else 0) - (1.5 if busy else 0) + 0.8 * F.size[1 if ax == 0 else 0] / D
                if best is None or score > best[0] + 1e-9:
                    best = (score, ax, r3(at), busy, nm)
        if not best:
            return
        _, ax, at, busy, nm = best
        free = [n for n in {2: (), 1: ("top", "bottom"), 0: ("right", "left")}[ax] if n not in self.views]
        if nm and (not busy or not free):
            self.sections[nm[0]] = (ax, at)
        elif free:
            if self.filler and not self.over.get("views"):   # the filler view adds nothing next to a section
                self.views = ["front"]
            self.views.append(free[0])
            self.sections[free[0]] = (ax, at)

    def _mirrored(self, ax, at):
        """Is the part the same on both sides of this plane? Compared by its faces."""
        def key(f, flip):
            lo, hi = f.box[ax] - at, f.box[ax + 3] - at
            u, v = others(ax)
            return (f.kind, *(round(q, 1) + 0.0 for q in ((-hi, -lo) if flip else (lo, hi))), *(round(f.box[k], 1) + 0.0 for k in (u, v, u + 3, v + 3)))
        return Counter(key(f, False) for f in self.F.faces) == Counter(key(f, True) for f in self.F.faces)

    def _built_around_bore(self, ax, mid):
        """Is the part the same on both sides of a main bore? That is a bore in the middle which is large, or has a round
        outline of its own around it. A screw hole that happens to be in the middle does not count."""
        F = self.F
        for h in F.holes:
            if h.ax == ax or abs(h.c[others(h.ax).index(ax)] - mid) > 1e-2:
                continue
            d = max([h.d] + [q[0] for q in h.steps])
            hub = [m.r for m in F.bosses if m.ax == h.ax and math.dist([m.loc[k] for k in others(h.ax)], h.c) < 0.02] + \
                  [q.r for q in F.rounds if q.convex and q.ax == h.ax and math.dist(q.c, h.c) < 0.02]
            if d >= 0.3 * min(F.size[k] for k in others(h.ax)) or d >= AXIS * F.size[ax] and max(hub, default=0) > d / 2 + 1e-3:
                return self._mirrored(ax, mid)
        return False

    def _inner_pairs(self, ax, mid):
        """Distances from the middle of the faces and holes that come in pairs, the ends of the part included."""
        F = self.F
        at = [f.off for f in F.planes(ax) if id(f) not in F.taken] + [h.c[others(h.ax).index(ax)] for h in F.holes if h.ax != ax]
        return {round(abs(v - mid), 2) for v in at if abs(v - mid) > 0.02}

    # ------------------------------------------------------------ datums
    def fit(self, d):
        """(rank, contact area, partner) of a diameter that sits in or on another part of the assembly."""
        return next((v for k, v in self.fits.items() if abs(k - d) < 5e-3), (0, 0.0, ""))

    def _datums(self):
        """Origins for baseline dimensions. A, B, C follow the 3-2-1 idea: largest face, long edge, short edge."""
        F, b = self.F, self.F.box
        self.origin, self.datum_face, self.axis_datum, self.datum_round = [None] * 3, {}, None, {}
        area = defaultdict(float)
        for ax in range(3):
            for f in F.planes(ax):
                if id(f) not in F.taken:
                    area[(ax, r3(f.off), f.n[ax] > 0)] += f.area
        if self.turned:
            on = [m for m in F.bosses if m.ax == 0 and math.hypot(m.loc[1], m.loc[2]) < 1e-2]
            # First choice is the surface that locates the part in the assembly, bearings before other partners. Else two
            # equal diameters either side of a larger one: bearing seats. Else the longest cylinder: the part is held by it.
            seats = [m.r for m in on for q in on if abs(m.r - q.r) < 1e-3 and m.hi < q.lo and
                     any(t.r > m.r + 1e-3 and m.hi - 1e-3 <= t.lo and t.hi <= q.lo + 1e-3 for t in on)]
            hold = lambda d, area: area * min(1.0, area / (math.pi * d * d))          # a short collar holds an axis badly
            self.axis_datum = max(seats) if seats else max(on, key=lambda m: hold(2 * m.r, m.area)).r if on else None
            bores = [(d, h) for h in F.holes if h.ax == 0 and math.hypot(*h.c) < 1e-2 for d, *_ in h.steps]
            hub = [h for d, h in bores if h.thru and not seats and len(h.steps) == 1 and on]
            if hub and hold(hub[0].d, math.pi * hub[0].d * (hub[0].hi - hub[0].lo)) > max(hold(2 * m.r, m.area) for m in on):
                self.axis_datum = None                   # a hub sits on its bore
                self.datum_round["A"] = (hub[0].d, 0, hub[0].c)
            best = max([(self.fit(2 * m.r)[:2], m.r, None) for m in on] + [(self.fit(d)[:2], d, h) for d, h in bores],
                       default=((0, 0), 0, None), key=lambda t: t[:2])
            if best[0][0]:
                self.datum_round = {}
                self.axis_datum = best[1] if best[2] is None else None
                if best[2]:
                    self.datum_round["A"] = (best[1], 0, best[2].c)
            self.origin[1] = self.origin[2] = 0.0
            faces = [(a, off, pos) for (ax, off, pos), a in area.items() if ax == 0]
            ends = [t for t in faces if min(abs(t[1] - b[0]), abs(t[1] - b[3])) < 1e-3]
            if faces:
                a, off, pos = max(faces)
                if ends and max(ends)[0] > 0.45 * a:
                    a, off, pos = max(ends)
                self.origin[0] = off
                self.datum_face["B" if self.axis_datum or self.datum_round else "A"] = (0, off, pos)
            else:
                self.origin[0] = r3(b[0])
        else:
            base = max(area, key=area.get, default=(-1,))[0]        # the largest face is the seat of the part: heights start there
            rnd = []                                    # round features that stand in for a missing flat face
            for ax in range(3):
                sect = F.size[(ax + 1) % 3] * F.size[(ax + 2) % 3]
                opts = []
                for first, val in ((1, b[ax]), (0, b[ax + 3])):
                    a = sum(v for (k, off, pos), v in area.items() if k == ax and abs(off - val) < 2e-3)
                    opts.append((a > 0.05 * sect, a * (1.15 if first else 1), first, a, val))
                ok, _, first, a, val = max(opts)
                mid = (b[ax] + b[ax + 3]) / 2
                if self._built_around_bore(ax, mid):    # then sizes go across the middle, from the bore
                    ok = False
                elif ok and ax != base and any(self._built_around_bore(k, (b[k] + b[k + 3]) / 2) for k in others(ax)) and \
                        self._mirrored(ax, mid) and len(self._inner_pairs(ax, mid)) >= 2:
                    self.origin[ax] = r3(mid)           # such a part is given across the middle the other way too
                    continue
                if not ok and not a:                              # a large face just short of the end, which something else sticks out of
                    near = [(v, off, not pos) for (k, off, pos), v in area.items() if k == ax and v > 0.25 * sect and
                            (b[ax + 3] - off if pos else off - b[ax]) < 0.15 * F.size[ax]]
                    if near:
                        ok, (a, val, first) = True, max(near)
                if ok:
                    self.origin[ax] = r3(val)
                    self.datum_face[ax] = (a, val, not first)
                else:                                   # rounded outline: locate from the main bore or boss
                    big = [(d, h.ax, h.c) for h in F.holes if h.ax != ax for d in [h.d] + [q[0] for q in h.steps]] + \
                          [(2 * m.r, m.ax, tuple(m.loc[k] for k in others(m.ax))) for m in F.bosses if m.ax != ax]
                    big = [q for q in big if self.fit(q[0])[0] or q[0] >= 0.1 * max(F.size)]      # a screw hole locates nothing
                    if self._mirrored(ax, mid) and not any(abs(q[2][others(q[1]).index(ax)] - mid) < 2e-2 for q in big):
                        self.origin[ax] = r3(mid)       # both halves are alike: sizes go across the middle
                        continue
                    if not big:                         # then a small end face will do, or the end of the outline
                        self.origin[ax] = r3(val if a else b[ax])
                        if a:
                            self.datum_face[ax] = (a, val, not first)
                        continue
                    d, bx, c = max(big, key=lambda q: (self.fit(q[0])[:2], q))
                    self.origin[ax] = r3(c[others(bx).index(ax)])
                    # The bore inside a boss is the surface that works, so it carries the letter.
                    bores = [h for h in F.holes if h.ax == bx and math.dist(h.c, c) < 0.02]
                    if bores and not self.fit(d)[0]:
                        d = max(max([h.d] + [q[0] for q in h.steps]) for h in bores)
                    if not any(q[1] == bx and math.dist(q[2], c) < 0.02 for q in rnd):
                        rnd.append((d, bx, c))
            # The largest flat face comes first, then the main bore, then what is left.
            flat = sorted(self.datum_face, key=lambda k: -self.datum_face[k][0])
            order = [("face", ax) for ax in flat[:1]] + [("round", q) for q in rnd] + [("face", ax) for ax in flat[1:]]
            faces, self.datum_face = self.datum_face, {}
            for L, (kind, q) in zip("ABC", order):
                if kind == "face":
                    self.datum_face[L] = (q, faces[q][1], faces[q][2])
                else:
                    self.datum_round[L] = q
        if self.over.get("datums"):
            self._datums_given(self.over["datums"])
        for ax, v in (self.over.get("origin") or {}).items():
            self.origin[AXN[ax]] = float(v)

    def _datums_given(self, want):
        """Datum surfaces chosen in the options: flat faces by position, bores and bosses by diameter."""
        F, face, rnd = self.F, {}, {}
        if sorted(want) != list(LETTERS[:len(want)]):
            raise ValueError("plan.datums: use the letters A, B, C without a gap")
        for L, q in sorted(want.items()):
            ax = AXN.get(q.get("axis"))
            if "diameter" in q:
                d = float(q["diameter"])
                have = [(2 * m.r, m.ax, tuple(m.loc[k] for k in others(m.ax)), m) for m in F.bosses] + \
                       [(s[0], h.ax, h.c, h) for h in F.holes for s in h.steps]
                hit = [t for t in have if abs(t[0] - d) < 0.02 and ax in (None, t[1])]
                if not hit:
                    raise ValueError(f"plan.datums {L}: no bore or boss of diameter {d:g}. There are {', '.join(f'{v:g}' for v in sorted({r3(t[0]) for t in have}))}")
                rnd[L] = hit[0]
            else:
                at, on = float(q["at"]), F.planes(ax) if ax is not None else []
                hit = [f for f in on if abs(f.off - at) < 0.02]
                if not hit:
                    raise ValueError(f"plan.datums {L}: no flat face at {q.get('axis')} = {at:g}. There are {', '.join(f'{v:g}' for v in sorted({r3(f.off) for f in on}))}")
                f = max(hit, key=lambda f: f.area)
                face[L] = (ax, r3(f.off), f.n[ax] > 0)
                self.origin[ax] = r3(f.off)
        self.datum_face, self.axis_datum = face, None
        if self.turned and rnd.get("A") and rnd["A"][3] in F.bosses:
            self.axis_datum = rnd.pop("A")[3].r          # its letter goes on the diameter dimension
        self.datum_round = {L: q[:3] for L, q in rnd.items()}

    def letters(self):
        """View letters carry on after the datum letters, so no letter means two things on one sheet."""
        n = (len(self.datum_face) + len(self.datum_round) + (1 if self.axis_datum else 0)) if self.opts.datums else 0
        return iter(LETTERS[n:])

    def datum_places(self, letters):
        """(axis, coordinate) of what these datums hold: a flat face one place, the axis of a bore or boss two."""
        for L in letters or ():
            if L in self.datum_face:
                yield self.datum_face[L][:2]
            elif L in self.datum_round:
                _, ax, c = self.datum_round[L]
                yield from zip(others(ax), c)
            elif L == "A" and self.axis_datum:
                yield from ((k, 0.0) for k in others(0))

    def describe(self):
        return dict(views=self.views, sections={k: dict(axis=AX[a], at=r3(v)) for k, (a, v) in self.sections.items()},
                    turned=bool(self.turned), datums={k: dict(axis=AX[v[0]], at=r3(v[1])) for k, v in self.datum_face.items()},
                    round_datums={k: dict(diameter=r3(q[0]), axis=AX[q[1]]) for k, q in self.datum_round.items()},
                    axis_datum=self.axis_datum and r3(2 * self.axis_datum), origin=dict(zip("xyz", self.origin)),
                    mates={f"{d:g}": v[2] for d, v in sorted(self.fits.items())},
                    box=[r3(v) for v in self.F.box])


# ----------------------------------------------------------- dimension plan
def _grouped(items, key):
    out = defaultdict(list)
    for q in items:
        out[key(q)].append(q)
    return out.items()


def major(h):
    """Major diameter of a threaded hole, from its designation."""
    return float(h.thread.split(" ")[0][1:])


class Dims:
    """Turns features into dimension requests on the views. Each location is given once, from the datums.

    `density` (0..1) scales how many locations a side may carry. What does not fit is counted, not hidden:
    the sheet then says that it is a limited-dimension drawing.
    """

    def __init__(self, plan, views, cuts, density=1.0, max_rows=1000):
        self.p, self.F, self.opts, self.density = plan, plan.F, plan.opts, density
        self.max_rows, self.crowded = max_rows, set()    # longest hole table with room on the sheet, views with even more holes
        self.views, self.cuts = views, cuts              # cuts: "right#0" style names, for callouts only
        self.required, self.notes = {}, []
        self.unplaced, self.buried, self.missed = [], [], []         # notes without room, features that no view shows, unmet wishes
        self.hidden = []                                 # locations that no view shows: [(axis, value, sources)]
        self.model_defined, self.tables, self.rows, self.details, self._edges = [], [], {}, [], {}
        self._fixed, self._homes = {}, {}
        self.circles, self.unmarked = [], set()          # pitch circles, holes too many to mark
        self._round, self._shown = plan.seen             # what each view shows does not depend on the scale
        self.round_datums = dict(plan.datum_round) if plan.opts.datums else {}         # letters that still need a place
        self.leaders = defaultdict(int)
        self.tol = Tolerances(self.approved(), self.opts)
        for v, V in [*views.items(), *cuts.items()]:     # lengths get their tolerance where the dimension is written
            V.tol, V.signs = self.tol, {AX[k]: q[1] for k in range(3) for q in [self.in_plane(v, k)] if q}

    # -- helpers
    def approved(self):
        return self.p.tolerances

    def f(self, v):
        return fmt(v, self.opts)

    def dia(self, kind, ax, d, centres=()):
        """Ø62, with its tolerance when one has been approved."""
        return f"Ø{self.f(d)}{self.tol.size(kind, ax, d, centres)}"

    def in_plane(self, view, ax):
        """(0 horizontal or 1 vertical, sign) of model axis `ax` in this view, or None."""
        fr = FRAMES[base(view)]
        for i, v in ((0, fr[1]), (1, fr[2])):
            if abs(v[ax]) > 0.5:
                return i, (1 if v[ax] > 0 else -1)
        return None

    def view_along(self, ax, entry=0, sees=None):
        """The best view along this axis. With `sees`, only a view that really shows the feature."""
        c = [v for v in self.views if DIRS[v][0] == ax]
        # A section only shows features on or behind its plane, so prefer an uncut view.
        c.sort(key=lambda v: (v in self.p.sections and v != "front", DIRS[v][1] != entry if entry else 0))
        return next((v for v in c if not sees or sees(v)), None)

    def unseen(self):
        """Profiles that no view shows from the front: [(axis, low, high, points on the edge, length or radius)]. Sloping faces, and arcs that are more
        than a fillet, because they run around a hole or are large. Coordinates from two side views would not tell their shape."""
        F, out, least = self.F, [], self.least()
        if self.p.turned:
            return out
        for (ax, r), rs in _grouped(F.rounds, lambda r: (r.ax, r3(r.r))):
            if r > 0.1 * max(F.size) or any(math.dist(m, x.c) < 0.02 for x in rs for m in self._located(ax)[1]):
                out.append([(ax, x.lo, x.hi, [tuple(self.at(ax, q, x.at)) for q in (x.a_mid, x.a_alt)], x.r) for x in rs])
        for ax, f in F.angled:
            if not any(id(f) in t.planes for t in self.p.tilts):
                p, q = tilt.line_ends(ax, f)
                out.append([(ax, f.box[ax], f.box[ax + 3], [tuple(a + (b - a) * k for a, b in zip(p, q)) for k in (.5, .2, .8)], math.dist(p, q))])
        shown = lambda P: any(DIRS[v][0] == P[0] and self.profile(v, P) for v in self.views)
        out = [[P for P in g if min(P[2] - P[1], P[4]) > least] for g in out]
        return [g[0] for g in out if g and not any(shown(P) for P in g)]

    def least(self):
        """The smallest size that can be read on a sheet which suits this part. A view for less, such as engraved letters, would show nothing."""
        return LINE_GAP * max(self.F.size) / 150

    def lost(self):
        """The locations that no view shows and that are worth a view."""
        least, out, dark = self.least(), [], {(ax, val) for ax, val, _ in self.hidden}
        for ax, val, src in self.hidden:
            b = src[0].box
            sides = [b[k + 3] - b[k] for k in others(ax) if b[k + 3] - b[k] > 1e-3]
            known = [q for k, q in self.pos if k == ax and (k, q) not in dark] + [q for k, q, _ in out if k == ax] + [self.p.origin[ax]]
            if min(abs(val - q) for q in known) > least and min(sides, default=least * 2) > least:
                out.append((ax, val, src))
        return out

    def profile(self, v, P):
        """Does view v show this profile?"""
        return any(self.on_edge(v, self.pt(v, q)) for q in P[3])

    def rim(self, v, C, radii):
        """Largest of these radii that view v really shows as a circle, or part of one, around C. 0: hidden."""
        if v not in self._round:
            cs = [c for c in self.views[v].proj.visible if c.kind != "line"]
            self._round[v] = [(c.c, c.r) for c in cs if c.kind == "arc"], [c.pts for c in cs if c.kind == "poly"]
        arcs, polys = self._round[v]
        near = [r for c, r in arcs if math.dist(c, C) < 0.02]
        for pts in polys:
            d = [math.dist(q, C) for q in pts]
            if max(d) - min(d) < 0.03:
                near.append((min(d) + max(d)) / 2)
        return max((k for k in radii if any(abs(r - k) < 0.03 for r in near)), default=0)

    def on_edge(self, v, P, tol=0.03):
        """Is there a visible edge at this point of view v? Leaders must not point at hidden geometry."""
        k = (v, r3(P[0]), r3(P[1]))
        if k not in self._shown:
            self._shown[k] = self._on_edge(v, P, tol)
        return self._shown[k]

    def _on_edge(self, v, P, tol):
        for c in (self.cuts.get(v) or self.views[v]).proj.visible:
            if c.kind == "arc":
                if abs(math.dist(c.c, P) - c.r) < tol:
                    t = (math.degrees(math.atan2(P[1] - c.c[1], P[0] - c.c[0])) - c.a0) % 360
                    if t <= c.a1 - c.a0 + 1 or t > 359:
                        return True
                continue
            for a, b in zip(c.pts, c.pts[1:]):
                d = (b[0] - a[0], b[1] - a[1])
                t = max(0.0, min(1.0, ((P[0] - a[0]) * d[0] + (P[1] - a[1]) * d[1]) / ((d[0] ** 2 + d[1] ** 2) or 1)))
                if math.dist(P, (a[0] + t * d[0], a[1] + t * d[1])) < tol:
                    return True
        return False

    def snap(self, v, P):
        """(distance, point) of the place on a visible edge of view v that is nearest to P."""
        k = ("snap", v, r3(P[0]), r3(P[1]))
        if k in self._shown:
            return self._shown[k]
        best = (1e9, P)
        for c in (self.cuts.get(v) or self.views[v]).proj.visible:
            q = c.points()
            for a, b in zip(q, q[1:]):
                d = (b[0] - a[0], b[1] - a[1])
                t = max(0.0, min(1.0, ((P[0] - a[0]) * d[0] + (P[1] - a[1]) * d[1]) / ((d[0] ** 2 + d[1] ** 2) or 1)))
                m = (a[0] + t * d[0], a[1] + t * d[1])
                best = min(best, (math.dist(P, m), m))
        self._shown[k] = best
        return best

    def edge_view(self, ax, points):
        """(view, the points that lie on a visible edge there) for the view along `ax` that shows most of them."""
        found = [(v, [p for p in points if self.on_edge(v, self.pt(v, p))]) for v in self.views if DIRS[v][0] == ax]
        first = self.view_along(ax)
        return max(found, key=lambda t: (len(t[1]), t[0] == first), default=(None, []))

    def hole_rim(self, v, h):
        """Radius of the hole as this view shows it, 0 when hidden. A coaxial bore in front limits what is seen."""
        s, gap = DIRS[v][1], 1e9
        for g in self.F.holes:
            if g is not h and g.ax == h.ax and math.dist(g.c, h.c) < 0.02 and ((g.hi > h.hi + 1e-3) if s > 0 else (g.lo < h.lo - 1e-3)):
                gap = min(gap, g.d / 2 if g.thru or g.odd else 0)          # odd: its end is not a flat floor
        radii = {h.d / 2, *(q[0] / 2 for q in h.steps), *([h.csk[0] / 2] if h.csk else [])}
        return self.rim(v, self.pt(v, self.at(h.ax, h.c, h.hi)), {r for r in radii if r < gap - 0.01})

    @staticmethod
    def stepped(h):
        """[(diameter, depth from the open face)], largest first, for a bore that only narrows from its entry inwards."""
        st = sorted(h.steps, key=lambda s: s[1], reverse=h.entry > 0)
        if len(st) < 3 or any(a[0] <= b[0] + 1e-3 for a, b in zip(st, st[1:])):
            return []
        return [(d, h.hi - lo if h.entry > 0 else hi - h.lo) for d, lo, hi in st[:-1]]

    def faces_view(self, h):
        """+1 or -1 when the note on this hole only holds for one side of the part, else 0."""
        return h.entry if not h.thru or h.cbore or h.csk and not h.csk_both or self.stepped(h) else 0

    def hole_view(self, h):
        """The view in which this hole is seen as a circle, or None when it is buried in all of them."""
        return self.view_along(h.ax, self.faces_view(h), lambda v: self.hole_rim(v, h))

    def cut_view(self, h, step=None):
        """(section view, points on the bore wall) when a section shows the wall of this hole. step: (diameter, low, high)."""
        for v, (sax, at) in self.p.sections.items():
            if v not in self.views or h.ax == sax or abs(h.c[others(h.ax).index(sax)] - at) > 1e-2:
                continue
            k = others(h.ax).index(3 - h.ax - sax)
            d, lo, hi = step or min(h.steps, key=lambda s: s[0], default=(h.d, h.lo, h.hi))
            for t in (0.5, 0.25, 0.75):                  # another hole may cross the bore in the middle
                wall = []
                for sg in (1, -1):
                    c = list(h.c)
                    c[k] += sg * d / 2
                    wall.append((self.pt(v, self.at(h.ax, c, lo + t * (hi - lo))), 0.0))
                wall = [w for w in wall if self.on_edge(v, w[0])]
                if wall:
                    return v, wall
        return None

    def datum_on_wall(self, letter, dia, ax, c):
        """A datum bore that no view shows as a circle gets its letter on a size note at its wall in a section."""
        for h in self.F.holes:
            for s in h.steps if h.ax == ax and math.dist(h.c, c) < 0.02 else ():
                cut = abs(s[0] - dia) < 5e-3 and self.cut_view(h, s)
                if cut:
                    self.call(*cut, [f"Ø{self.f(dia)}"], [("Ø", r3(dia))], 9, letter)
                    return True
        return False

    def pt(self, view, xyz):
        return project(xyz, FRAMES[base(view)])

    def side(self, view, horizontal):
        third = self.opts.projection == "third"
        if horizontal:
            return "top" if view in ("top", "bottom") and (view == "top") == third else "bottom"
        return "right" if view == "back" or view in ("right", "left") and (view == "right") == third else "left"

    @staticmethod
    def at(ax, c, v):
        p = [0.0, 0.0, 0.0]
        a, b = others(ax)
        p[ax], p[a], p[b] = v, c[0], c[1]
        return p

    @staticmethod
    def span(ax, c, lo, hi, r=0.0):
        """Box of an axial feature: where its extension lines may start."""
        p, q = [0.0] * 3, [0.0] * 3
        u, v = others(ax)
        p[ax], q[ax] = lo, hi
        p[u], q[u], p[v], q[v] = c[0] - r, c[0] + r, c[1] - r, c[1] + r
        return tuple(p + q)

    def round_datum(self, ax, c, sizes):
        """Takes the datum letter of the round feature on this axis, if it has one that is not on the sheet yet."""
        L = next((L for L, (d, bx, q) in self.round_datums.items()
                  if bx == ax and math.dist(q, c) < 0.02 and any(abs(d - s) < 5e-3 for s in sizes)), None)
        if L:
            del self.round_datums[L]
        return L

    def call(self, v, targets, lines, covers=(), weight=5, datum=None):
        """Leader note, within a budget per view; low-value notes give way on crowded sheets."""
        cap = max(4, round(12 * self.density))
        if self.leaders[v] >= cap and weight < 8:
            self.model_defined.append((lines[0], None, "note"))
            return False
        self.leaders[v] += 1
        (self.cuts.get(v) or self.views[v]).callout(targets, lines, covers, datum=datum)
        for ax, val in covers:
            self.required[(ax, val)] = "feature"
        return True

    def seen(self, v, i, val, box):
        """2 when an edge, corner or arc centre is visible at this position, 1 when only a hidden line shows it."""
        if v not in self._edges:
            out = []
            for lst in (self.views[v].proj.visible, self.views[v].proj.hidden if self.views[v].show_hidden else []):
                rows = []
                for c in lst:
                    q = c.points()
                    e = [q[0], q[-1]]
                    if c.kind == "arc":
                        e.append(c.c)
                    if c.kind != "line":
                        e += [min(q), max(q), min(q, key=lambda p: p[1]), max(q, key=lambda p: p[1])]
                    for a in (0, 1):
                        if c.kind == "line" and abs(q[0][a] - q[-1][a]) < 5e-3:
                            rows.append((a, q[0][a], *sorted((q[0][1 - a], q[-1][1 - a]))))
                        else:
                            rows += [(a, p[a], p[1 - a], p[1 - a]) for p in e]
                out.append(np.array(rows, float).reshape(-1, 4))
            self._edges[v] = out
        p, q = self.pt(v, box[:3])[1 - i], self.pt(v, box[3:])[1 - i]
        lo, hi = min(p, q) - 0.02, max(p, q) + 0.02
        for lvl, E in zip((2, 1), self._edges[v]):
            if len(E) and ((E[:, 0] == i) & (np.abs(E[:, 1] - val) < 8e-3) & (E[:, 2] <= hi) & (E[:, 3] >= lo)).any():
                return lvl
        return 0

    def edge_part(self, v, ax, val, box):
        """How much of a wall, which view v sees edge-on, lies on visible lines: 0 to 1."""
        i, sg = self.in_plane(v, ax)
        see = self.seen(v, i, val * sg, box)
        lo, hi = sorted((self.pt(v, box[:3])[1 - i], self.pt(v, box[3:])[1 - i]))
        E, part, end = self._edges[v][0], 0.0, lo
        if hi - lo < 0.05 or see < 2:
            return float(see == 2)
        for a, b in sorted(E[(E[:, 0] == i) & (np.abs(E[:, 1] - val * sg) < 8e-3)][:, 2:4].tolist()):
            part += max(0.0, min(hi, b) - max(end, a))
            end = max(end, b)
        return part / (hi - lo)

    # -- collect
    def loc(self, ax, v, pref, box, what, weight, group=None, given=False, faces=0):
        v = r3(v)
        if abs(v - self.p.origin[ax]) < 5e-3:
            return
        k = next((k for k in self.pos if k[0] == ax and abs(k[1] - v) < 6e-3), (ax, v))
        self.pos[k].append(SimpleNamespace(pref=pref, box=box, what=what, w=weight, group=group, given=given, faces=faces))

    def build(self):
        self.pos = defaultdict(list)
        F, b, turned, tilts = self.F, self.F.box, self.p.turned, self.p.tilts
        self.model_defined += [("lettering", None, "engraved mark")] * F.tiny
        # A fillet has a radius, whichever way it runs. Everything else at a compound angle is left to the model.
        self.fillets = [f for f in F.skew if f.kind == "cyl" and f.sweep < 3.2 and f.r < 0.1 * max(F.size) and not any(id(f) in t.cyls for t in tilts)]
        self.model_defined += [("angle", None, "compound angle")] * (sum(not any(id(f) in t.cyls for t in tilts) for f in F.skew) - len(self.fillets)) + [("angle", None, "drafted corner")] * len(F.corners)
        if turned:
            self._turned()
        bores = [(h.ax, h.c, max([h.d] + [s[0] for s in h.steps]), h.lo, h.hi) for h in F.holes]

        def hole_floor(f):
            u, v = others(f.ax)
            c = ((f.box[u] + f.box[u + 3]) / 2, (f.box[v] + f.box[v + 3]) / 2)
            return any(ax == f.ax and math.hypot(c[0] - hc[0], c[1] - hc[1]) < 1e-2 and f.box[u + 3] - f.box[u] <= d + 1e-2
                       and lo - 1e-2 < f.off < hi + 1e-2 for ax, hc, d, lo, hi in bores)
        sect = [F.size[(k + 1) % 3] * F.size[(k + 2) % 3] or 1 for k in range(3)]
        for f in F.faces:
            if f.kind != "plane" or f.ax < 0 or id(f) in F.taken or (turned and f.ax != 0) or self.F.in_slot(f) or hole_floor(f):
                continue
            self.loc(f.ax, f.off, None, f.box, "face", 10 + 45 * min(1.0, 8 * f.area / sect[f.ax]), faces=1 if f.n[f.ax] > 0 else -1)
        for ax in range(3):
            if turned and ax != 0:
                continue
            inside = b[ax] + 1e-3 < self.p.origin[ax] < b[ax + 3] - 1e-3
            slope = lambda v: any(id(f) in (t.cyls if ax == t.p else t.cyls | t.planes) and min(abs(f.box[ax] - v), abs(f.box[ax + 3] - v)) < 5e-3
                                  for t in tilts for f in F.faces)
            for v in (b[ax], b[ax + 3]):                 # overall size, also for rounded ends
                if inside and (slope(b[ax]) or slope(b[ax + 3])):
                    continue                             # it follows from the slope: given once across, for reference
                tangent = any(m.ax != ax and abs(abs(v - m.loc[ax]) - m.r) < 5e-3 for m in F.bosses) or self._round_end(ax, v) or \
                    not turned and any(f.kind == "sphere" and abs(abs(v - f.loc[ax]) - f.r) < 5e-3 for f in F.faces) or slope(v)
                self.loc(ax, v, None, b, "tangent" if tangent else "extent", 100)
        for ax, f in F.angled:                           # sloping faces: both ends of the edge, at the real corner
            if any(id(f) in t.planes for t in tilts):
                continue                                 # given by its angle and in the auxiliary view
            u, v = others(ax)
            down = f.n[u] * f.n[v] > 0
            follows = self._follows(ax, f)
            for k, o, flip in ((u, v, down), (v, u, down)):
                for end in (0, 1):
                    if follows[1 - end if k == v and down else end]:
                        continue
                    bx = list(f.box)
                    bx[k] = bx[k + 3] = f.box[k + 3 * end]
                    oe = f.box[o + 3 * ((1 - end) if flip else end)]
                    bx[o] = bx[o + 3] = oe
                    self.loc(k, bx[k], ax, tuple(bx), "edge", 14 + 20 * min(1.0, 6 * f.area / max(sect)), given=self._into_fillet(ax, f, k, bx))
        self._holes()
        self._slots()
        self._bosses()
        self._axes()
        self._spheres()
        self._cyclic()
        self._cones()
        self._rounds()
        self._chamfers()
        for t in tilts:
            self._tilt(t)
        self._marks()
        self._centres()
        self._asked()
        self._emit()

    def _located(self, ax):
        """Circles around `ax` whose centre has a place of its own: [(centre, radius)] of bosses and of outlines around a hole or boss."""
        if ax not in self._fixed:
            F, (a, k) = self.F, others(ax)
            mids = [h.c for h in F.holes if h.ax == ax] + [(m.loc[a], m.loc[k]) for m in F.bosses if m.ax == ax]
            self._fixed[ax] = [((m.loc[a], m.loc[k]), m.r) for m in F.bosses if m.ax == ax] + \
                              [(r.c, r.r) for r in F.rounds if r.ax == ax and r.convex and any(math.dist(r.c, c) < 0.02 for c in mids)], mids
        return self._fixed[ax]

    def _round_end(self, ax, v):
        """Does the part end here in an arc around a hole or boss, without a flat? Then its place and radius say it all."""
        if any(abs(f.off - v) < 5e-3 for f in self.F.planes(ax)):
            return False
        return any(abs(abs(v - c[others(k).index(ax)]) - r) < 5e-3 for k in others(ax) for c, r in self._located(k)[0])

    def _follows(self, ax, f):
        """For the two ends of a sloping face: does the end follow from circles that have a size and a place? A line that touches
        such a circle needs no coordinates for the point of contact. Nor does the other end, when the line runs parallel to
        the axis of an ear, which points from its hole to another centre."""
        a, k = others(ax)
        P = [(e[a], e[k]) for e in tilt.line_ends(ax, f)]
        d = (P[1][0] - P[0][0], P[1][1] - P[0][1])
        n = math.hypot(*d) or 1
        circles, mids = self._located(ax)
        off = lambda c, p: abs((c[0] - p[0]) * d[1] - (c[1] - p[1]) * d[0]) / n             # distance from the line through p
        touch = [next((c for c, r in circles if abs(math.dist(p, c) - r) < 0.02 and abs(off(c, p) - r) < 0.02), None) for p in P]
        ear = any(c and any(math.dist(m, c) > 1 and off(m, c) < 0.02 for m in mids) for c in touch)
        return [bool(t) or ear for t in touch]

    def _into_fillet(self, ax, f, k, at):
        """Does a sloping face end here in a fillet that leads into a face across `k`? Then the slope, the radius and that face say where."""
        a, b = others(ax)
        across = lambda c: abs(f.n[a] * (c[0] - at[a]) + f.n[b] * (c[1] - at[b]))
        return any(r.ax == ax and abs(math.dist(r.c, (at[a], at[b])) - r.r) < 0.02 and abs(across(r.c) - r.r) < 0.02 and
                   any(abs(abs(r.c[k == b] - q.off) - r.r) < 0.02 for q in self.F.planes(k)) for r in self.F.rounds)

    def _tilt(self, T):
        """The parent view of an auxiliary view: angle, thickness, place and axes of the inclined portion, which is seen edge-on here."""
        F, p, v = self.F, T.p, self.parent(T)
        V, P = self.views[v], lambda q, z: self.pt(v, T.corner(q, z))
        q0, q1 = T.F.box[T.qi], T.F.box[T.qi + 3]
        faces = [(q0, q1, T.z)]
        if T.back is not None:                           # the back: as long as the plane there
            on = [tilt.line_ends(p, f) for ax, f in F.angled if id(f) in T.planes and abs(np.dot(f.n, T.n) + 1) < 1e-6]
            qs = [T.map(E)[T.qi] for e in on for E in e if abs(T.map(E)[2] - T.back) < 0.02]
            if qs:
                faces.append((min(qs), max(qs), T.back))
            a, b = P(T.free, T.z), P(T.free, T.back)
            V.aligned(a, b, T.z - T.back)
            self.required[("aligned", r3(T.z - T.back))] = "thickness"
        opt = []
        for a, b, z in faces:
            for s, e in ((a, b), (b, a)):
                A, B = P(s, z), P(e, z)
                deg = math.degrees(math.atan2(B[1] - A[1], B[0] - A[0]))
                opt.append((A, deg, 0.0 if abs(deg) <= 90 else 180.0 if deg > 0 else -180.0))
        value = abs(opt[0][1] - opt[0][2])
        V.angle(opt, value)
        self.required[("°", r3(value))] = "slope"
        others_ = [e for ax, f in F.angled if ax == p and id(f) in T.planes and abs(np.dot(f.n, T.n)) < 1e-6 for e in tilt.line_ends(p, f)]
        flat = lambda E, k: any(abs(f.off - E[k]) < 0.02 and all(f.box[j] - 0.02 <= E[j] <= f.box[j + 3] + 0.02 for j in others(k)) for f in F.planes(k))
        sharp = lambda E: any(math.dist([E[k] for k in others(p)], [e[k] for k in others(p)]) < 0.02 for e in others_) or any(flat(E, k) for k in others(p))
        for a, b, z in faces[1:]:                        # the length of the front is in the auxiliary view
            if abs(abs(b - a) - (q1 - q0)) > 0.02 and sharp(T.corner(a, z)) and sharp(T.corner(b, z)):
                V.aligned(P(a, z), P(b, z), abs(b - a))
                self.required[("aligned", r3(abs(b - a)))] = "length of the slope"
        joint = [(E, k) for q in (q0, q1) for E in [T.corner(q, T.z)] for k in others(p) if flat(E, k)]
        if joint:                                        # it grows out of a square face: where the slope begins
            E, k = joint[0]
            m = 3 - p - k
            self.loc(m, E[m], v, (*E, *E), "slope", 60)
        elif T.F.holes or T.F.bosses:                    # it stands free: where the axis of the main bore meets its face
            c = max(T.F.holes, key=lambda h: h.d).c if T.F.holes else T.F.bosses[0].loc[:2]
            E = T.world(*c, T.z)
            for k in others(p):
                self.loc(k, E[k], v, (*E, *E), "hole", 65)
        for c, lo, hi in {(tuple(map(r3, h.c)), h.lo, h.hi) for h in T.F.holes} | {(tuple(r3(q) for q in m.loc[:2]), m.lo, m.hi) for m in T.F.bosses}:
            V.center_line(self.pt(v, T.world(*c, lo)), self.pt(v, T.world(*c, hi)))

    def parent(self, T):
        """The view that shows an inclined portion edge-on."""
        return next(v for v in self.views if DIRS[v][0] == T.p)

    def _asked(self):
        """Single dimensions that the options add or drop. The numbers are positions in the drawing frame, as in `no_size` of the manifest."""
        F = self.F
        near = lambda ax, v: [k for k in self.pos if k[0] == ax and abs(k[1] - v) < 0.02]
        for a, vals in (self.p.over.get("dims") or {}).items():
            for v in vals:
                ax, got = AXN[a], near(AXN[a], v)
                if not F.box[ax] - 0.02 <= v <= F.box[ax + 3] + 0.02:
                    raise ValueError(f"plan.dims: {a} = {v:g} is outside the part, which goes from {F.box[ax]:g} to {F.box[ax + 3]:g}")
                for s in [s for k in got for s in self.pos[k]]:
                    s.w = max(s.w, ASKED)
                if not got:
                    q = next((q for q in F.holes + F.slots if ax in others(q.ax) and abs(q.c[others(q.ax).index(ax)] - v) < 0.02), None)
                    self.loc(ax, v, q and q.ax, self.span(q.ax, q.c, q.lo, q.hi, getattr(q, "d", 0) / 2) if q else tuple(F.box), "hole" if q else "wanted", ASKED)
        for a, vals in (self.p.over.get("skip_dims") or {}).items():
            for k in [k for v in vals for k in near(AXN[a], v)]:
                self.pos.pop(k, None)

    # -- holes
    def _hole_lines(self, g, twins, v=None, inside=None, marks=True):
        """The note on a group of equal holes. marks: with the tolerance frames and the roughness, each under its own diameter."""
        h, f = g[0], self.f
        n, cs = len(g) * (1 + len(twins)), [q.c for q in g]
        dia = lambda d: self.dia("hole", h.ax, d, cs)
        under = lambda text, d: [text] + (self.tol.marks("hole", h.ax, d, cs) if marks else [])
        size = f"GROOVE Ø{f(h.core)} TO Ø{f(h.d)}" if h.core else h.thread or dia(h.d)
        lines = under((f"{n}X " if n > 1 else "") + size + (" THRU" if h.thru else f" ↧{f(h.depth)}"), h.d)
        if self.stepped(h):
            return lines + [t for d, dep in self.stepped(h) for t in under(f"⌴ {dia(d)} ↧{f(dep)}", d)]
        face, closed = recesses(h)
        if len(face) == 2 and face[0][:2] == face[1][:2]:
            lines += under(f"⌴ {dia(face[0][0])} ↧{f(face[0][1])} BOTH ENDS", face[0][0])
        else:                                            # different bores from the two ends: say which is which
            side = {DIRS[v][1]: " NEAR SIDE", -DIRS[v][1]: " FAR SIDE"} if v and len({q[2] for q in face}) == 2 else {}
            lines += [t for d, dep, s in face for t in under(f"⌴ {dia(d)} ↧{f(dep)}{side.get(s, '')}", d)]
        if h.csk:
            lines.append(f"⌵ Ø{f(h.csk[0])} X {h.csk[1]:g}°" + " BOTH ENDS" * h.csk_both)
        return lines + [t for d, lo, hi in (closed if inside is None else inside) for t in under(f"INSIDE {dia(d)} X {f(hi - lo)} LONG", d)]

    def _recesses(self, g, twins):
        """A recess closed in inside a bore is sized and located where a section shows its wall. Returns those left for the note."""
        n, rest = len(g) * (1 + len(twins)), []
        for i, (d, lo, hi) in enumerate(recesses(g[0])[1]):
            for q in g:
                step = recesses(q)[1][i]
                cut = self.cut_view(q, step)
                if cut:
                    self.call(*cut, [(f"{n}X " if n > 1 else "") + f"{self.dia('hole', q.ax, d, [q.c])} X {self.f(hi - lo)} LONG",
                                     *self.tol.marks("hole", q.ax, d, [q.c])], [("Ø", r3(d))], 9,
                              self.round_datum(q.ax, q.c, [d]))
                    near = min(step[1:], key=lambda x: abs(x - self.p.origin[q.ax]))
                    self.loc(q.ax, near, cut[0], self.span(q.ax, q.c, near, near, d / 2), "recess", 60)
                    break
            else:
                rest.append((d, lo, hi))
        return rest

    def _holes(self):
        F, turned = self.F, self.p.turned
        central = lambda h: turned and h.ax == 0 and math.hypot(*h.c) < 1e-2
        merged = []
        for g in group_holes(F.holes):                   # the same pattern from both ends reads better as one note
            key = lambda q: (q.ax, r3(q.d), q.thru, r3(q.depth), q.core, q.cbore, q.csk, q.csk_both, q.thread)
            twin = next((m for m in merged if key(m[0][0]) == key(g[0]) and
                         {tuple(map(r3, h.c)) for h in m[0]} == {tuple(map(r3, h.c)) for h in g}), None)
            if twin:
                twin[1].append(g)
            else:
                merged.append((g, []))
        groups = []                                      # a hole that opens to one side only belongs to the view from there
        for g, twins in merged:
            by = defaultdict(list)
            for q in g:
                by[self.hole_view(q) or (twins and self.hole_view(twins[0][0])) or None].append(q)
            if twins:
                by = {next((v for v in by if v), None): g}
            for q in [q for q in by.get(None, []) if q.thru]:                    # in line with an equal one that is seen: one note for both
                w = next((v for v, qs in by.items() if v and any(math.dist(q.c, p.c) < 0.02 for p in qs)), None)
                if w:
                    by[None].remove(q)
                    by[w].append(q)
            by = {v: q for v, q in by.items() if q}
            groups += [(q, twins, v) for v, q in by.items()]
        tabled = self._hole_tables(groups, central) if self.opts.hole_tables else set()
        free, placed = 12, set()                         # among hundreds of holes only the largest few are located
        for k in sorted(range(len(groups)), key=lambda k: -groups[k][0][0].d):
            if groups[k][2] in self.crowded and len(groups[k][0]) <= free:
                free -= len(groups[k][0])
                placed.add(k)
        for k, (g, twins, v) in enumerate(groups):
            if k in tabled or central(g[0]) and len(g) == 1 and not twins and self._bore_dims(g[0]):
                continue
            h = g[0]
            entry = self.faces_view(h)
            lines = self._hole_lines(g, twins, v, self._recesses(g, twins))
            self.model_defined += [("Ø", r3(h.d), "hole floor")] * sum(q.odd for q in g)
            bc = bolt_circle(g, self.F)
            place = self.tol.position("hole", h.ax, [h.d, *(s[0] for s in h.steps)], [q.c for q in g])
            if place is not None and not (bc and set(place) - set(self.p.datum_face)):       # a pitch circle around a datum axis needs no other place
                for q in [bc[0]] if bc else [q.c for q in g]:
                    for k_, v_ in zip(others(h.ax), q):
                        self.tol.fix(AX[k_], v_)
                for k_, v_ in self.p.datum_places(place):
                    self.tol.hold(AX[k_], v_)
            covers = ([("Ø", r3(s[0])) for s in h.steps] or [("Ø", r3(h.d))]) + [("Ø", h.core)] * bool(h.core)
            if bc:
                places = len({(round(q.c[0], 2), round(q.c[1], 2)) for q in g})
                pcd = f"Ø{self.f(bc[1])}"
                if place is not None:
                    self.tol.fix("pcd", bc[1])
                    pcd = f"│{pcd}│"
                lines.append((f"{places} PLACES " if places < len(g) else "") + f"EQ SP ON {pcd} {'PCD' if self.opts.standard == 'ISO' else 'B.C.'}")
                covers.append(("Ø", bc[1]))
            if twins:
                lines.append(f"{len(g)} EACH END")
            elif entry and v and DIRS[v][1] != entry:
                lines.append("FAR SIDE")
            cuts = [] if v else [(q, c) for q in g for c in [self.cut_view(q)] if c]
            if v:
                view, tg, letter = self.views[v], [], None
                for q in g:
                    P = self.pt(v, self.at(q.ax, q.c, q.hi))
                    R = self.hole_rim(v, q) or q.d / 2
                    if not letter:                       # the leader has to point at the surface that is the datum
                        letter = self.round_datum(q.ax, q.c, [s for s in {q.d, *(s[0] for s in q.steps)} if self.rim(v, P, {s / 2})])
                        if letter:
                            tg, R = [], self.p.datum_round[letter][0] / 2
                    if not letter or not tg:
                        tg.append((P, R))
                    if v not in self.crowded or k in placed:
                        view.center_mark(P, R)
                    else:
                        self.unmarked |= {(q.ax, r3(q.c[0]), r3(q.c[1]))}
                    self._thread_end(v, q, P)
                self.call(v, tg, lines, covers, 9, letter)
            elif cuts:                                   # hidden from outside, but the section shows its wall
                cut, letter = next(((c, L) for q, c in cuts for L in [self.round_datum(q.ax, q.c, [q.d])] if L), (cuts[0][1], None))
                self.call(*cut, lines, covers, 9, letter)
            else:
                self.buried.append(" ".join(lines))
            a, k2 = others(h.ax)
            pref = v or (cuts and cuts[0][1][0]) or None
            if bc:
                c, d, _ = bc
                self.circles.append((h.ax, c, d, g + [q for t in twins for q in t], v))
                if v:
                    self.views[v].pitch_circle(self.pt(v, self.at(h.ax, c, h.lo)), d)
                if not (turned and h.ax == 0):
                    bx = self.span(h.ax, c, h.lo, h.hi)
                    self.loc(a, c[0], pref, bx, "pattern centre", 70)
                    self.loc(k2, c[1], pref, bx, "pattern centre", 70)
            elif v in self.crowded and k not in placed:
                self.model_defined += [("Ø", r3(h.d), "hole position")] * len(g)
            else:
                for q in g:
                    if not central(q):
                        bx = self.span(q.ax, q.c, q.lo, q.hi, q.d / 2)
                        self.loc(a, q.c[0], pref, bx, "hole", 65, ("hole", k))
                        self.loc(k2, q.c[1], pref, bx, "hole", 65, ("hole", k))
        # axis lines where holes are seen from the side in a section
        for v, (sax, at) in self.p.sections.items():
            for h in F.holes:
                if v in self.views and h.ax != sax and not central(h) and abs(h.c[others(h.ax).index(sax)] - at) < 1e-2:
                    self.views[v].center_line(self.pt(v, self.at(h.ax, h.c, h.lo)), self.pt(v, self.at(h.ax, h.c, h.hi)))
                    self._thread_side(v, h)

    def _thread_end(self, v, h, P):
        if h.thread:
            (self.cuts.get(v) or self.views[v]).thread_end(P, h.d, major(h))

    def _centres(self):
        """Centre marks, thread circles and pitch circles in every view that shows these features round, and not only where their note is."""
        F = self.F
        for v in self.views:
            ax, side = DIRS[v]
            round_ = []                                  # (radius seen, centre, how far the cross goes past it)
            for m in F.bosses:
                if m.ax == ax:
                    P = self.pt(v, self.at(ax, [m.loc[k] for k in others(ax)], m.hi))
                    round_.append((self.rim(v, P, {m.r}), P, 2.0))
            for h in F.holes:
                if h.ax == ax and (ax, r3(h.c[0]), r3(h.c[1])) not in self.unmarked:
                    P, R = self.pt(v, self.at(ax, h.c, h.hi)), self.hole_rim(v, h)
                    round_.append((R, P, 2.0))
                    if h.thread and R and (h.thru or h.entry == side) and self.rim(v, P, {h.d / 2}):
                        self._thread_end(v, h, P)
            for s in F.slots:
                if s.ax == ax:
                    for sg in (1, -1) if s.dir >= 0 else (0,):
                        q = list(s.c)
                        if sg:
                            q[others(ax).index(s.dir)] += sg * s.cc / 2
                        P = self.pt(v, self.at(ax, q, s.hi))
                        round_.append((self.rim(v, P, {s.w / 2}), P, 1.5))
            for C in F.cyclic:
                if C.ax == ax:
                    tips = [math.radians(C.a_tip + 360 * i / C.n) for i in range(C.n)]
                    if any(self.on_edge(v, self.pt(v, self.at(ax, (C.c[0] + C.tip / 2 * math.cos(t), C.c[1] + C.tip / 2 * math.sin(t)), C.hi))) for t in tips):
                        round_.append((C.tip / 2, self.pt(v, self.at(ax, C.c, C.hi)), 2.0))
            for R, P, extra in sorted(round_, key=lambda q: -q[0]):
                if R:
                    self.views[v].center_mark(P, R, extra)
            done = [(c, d) for k, c, d, _, w in self.circles if w == v]
            for k, c, d, holes, w in self.circles:
                places = {(r3(h.c[0]), r3(h.c[1])): 0 for h in holes}
                for h in holes if k == ax and not any(abs(d - e) < 0.02 and math.dist(c, q) < 0.02 for q, e in done) else ():
                    places[(r3(h.c[0]), r3(h.c[1]))] |= bool(self.hole_rim(v, h))
                if sum(places.values()) > len(places) / 2:
                    self.views[v].pitch_circle(self.pt(v, self.at(ax, c, 0.0)), d)
                    done.append((c, d))

    def _thread_side(self, v, h):
        if h.thread:
            _, lo, hi = next((s for s in h.steps if abs(s[0] - h.d) < 5e-3), (h.d, h.lo, h.hi))
            self.views[v].thread_side(self.pt(v, self.at(h.ax, h.c, lo)), self.pt(v, self.at(h.ax, h.c, hi)), h.d, major(h))

    def _bore_dims(self, h):
        """The through bore of a turned part, dimensioned like its outside: diameters across the section, and the depth of every step
        from the face it is bored from. False when a note says it better: small, blind, threaded or closed-in bores."""
        V = self.views["front"]
        st = sorted(h.steps or [(h.d, h.lo, h.hi)], key=lambda s: s[1])
        if "front" not in self.p.sections or not h.thru or h.thread or h.core or h.csk or h.odd or min(s[0] for s in st) * V.s < BORE:
            return False
        reach = [([s for s in ("left",) if all(q[0] >= d - 1e-3 for q in st[:i])] + [s for s in ("right",) if all(q[0] >= d - 1e-3 for q in st[i + 1:])])
                 for i, (d, lo, hi) in enumerate(st)]
        if not all(reach):
            return False
        if any(self.tol.needs_note("hole", 0, s[0], [h.c], self._room(V, s[0])) for s in st):
            return False
        letter = self.round_datum(0, h.c, [s[0] for s in st])
        for (d, lo, hi), sides in zip(st, reach):
            side = min(sides, key=lambda s: ((hi if s == "right" else lo) not in (h.lo, h.hi), len(V.linear[s])))
            x, L = hi if side == "right" else lo, letter if letter and abs(self.p.datum_round[letter][0] - d) < 5e-3 else None
            V.dim(side, -d / 2, d / 2, x, x, d, "Ø", self.tol.size("hole", 0, d, [h.c]), axis="Ø", datum=L)
            self.required[("Ø", r3(d))] = "bore"
            if len(sides) == 1 and len(st) > 1:          # bored from this end, down to a shoulder
                a, b = (lo, h.hi) if side == "right" else (h.lo, hi)
                if (AX[0], r3(b - a)) not in self.required:
                    V.dim("top", a, b, d / 2, d / 2, b - a, axis=AX[0])
                    self.required[(AX[0], r3(b - a))] = "bore depth"
        return True

    @staticmethod
    def _room(V, d):
        """Text heights between the arrows of a dimension of this size."""
        return (d * V.s - 7.5) / V.h

    def _axes(self):
        """The axis of every bore and boss of some size, in all views where it is seen from the side. Also where nothing else shows it."""
        F, D = self.F, max(self.F.size)
        round_ = [(h.ax, h.c, max([h.d] + [s[0] for s in h.steps]), h.lo, h.hi) for h in F.holes]
        round_ += [(m.ax, tuple(m.loc[k] for k in others(m.ax)), 2 * m.r, m.lo, m.hi) for m in F.bosses]
        for ax, c, d, lo, hi in round_:
            for v in self.views:
                if (d >= AXIS * D or self.views[v].show_hidden) and self.in_plane(v, ax) and not (self.p.turned and ax == 0 and math.hypot(*c) < 1e-2):
                    self.views[v].center_line(self.pt(v, self.at(ax, c, lo)), self.pt(v, self.at(ax, c, hi)))

    def _hole_tables(self, groups, central):
        """Faces with many holes get a table with X, Y from the datums instead of a thicket of dimensions."""
        done, letters = set(), 0
        for v in self.views:
            ks = [k for k, (g, tw, w) in enumerate(groups) if w == v and not tw and not central(g[0]) and not bolt_circle(g, self.F)]
            hs = [h for k in ks for h in groups[k][0]]
            if len(hs) < 9 or len({r3(h.c[0]) for h in hs}) + len({r3(h.c[1]) for h in hs}) < 11:
                continue
            if len(hs) > self.max_rows:
                self.crowded.add(v)
                continue
            ax = DIRS[v][0]
            a, b = others(ax)
            view, rows = self.views[v], []
            (ia, sa), (ib, sb) = self.in_plane(v, a), self.in_plane(v, b)
            o = [0.0, 0.0, 0.0]
            o[a], o[b] = self.p.origin[a], self.p.origin[b]
            O = self.pt(v, o)
            sx, sy = view.origin_mark(O)
            for k in ks:
                g = groups[k][0]
                L = LETTERS[letters % len(LETTERS)]
                letters += 1
                size = " ".join(self._hole_lines([g[0]], [], v, marks=False))
                if self.faces_view(g[0]) == -DIRS[v][1]:
                    size += " FAR SIDE"
                order = sorted(g, key=lambda h: (round(h.c[ib if ib == 0 else 1], 1), h.c[0]))
                for j, h in enumerate(order, 1):
                    P = self.pt(v, self.at(ax, h.c, h.hi))
                    R = self.hole_rim(v, h)
                    view.center_mark(P, R, 1.2)
                    self._thread_end(v, h, P)
                    view.tag(P, R, f"{L}{j}")
                    d = ((P[0] - O[0]) * sx, (P[1] - O[1]) * sy)            # negative when the hole lies behind the origin
                    rows.append([f"{L}{j}", self.f(d[0]), self.f(d[1]), size])
                    self.rows[(ax, r3(h.c[0]), r3(h.c[1]))] = rows[-1]
                    for q, w in ((a, d[ia]), (b, d[ib])):
                        view.dims_out.append(view._entry(AX[q], abs(w), f"{L}{j}", "table"))
                view.dims_out.append(view._entry("Ø", r3(g[0].d), size, "table"))
                self.required[("Ø", r3(g[0].d))] = "hole"
                done.add(k)
            self.tables.append(dict(title=f"HOLE TABLE, {v.upper()} VIEW. X AND Y FROM THE MARKED ORIGIN", rows=rows))
        return done

    # -- other features
    def _slots(self):
        g = defaultdict(list)
        for s in self.F.slots:
            g[(s.ax, r3(s.w), r3(s.cc), s.dir, s.thru, r3(s.hi - s.lo), 0 if s.thru else s.entry)].append(s)
        for (ax, w, cc, d, thru, dep, entry), ss in g.items():
            v = self.view_along(ax, entry)
            if self.p.turned and ax != 0 and not thru:   # keyway depth is measured from the shaft surface
                R = max((m.r for m in self.F.bosses if m.ax == 0 and m.lo - 1e-3 <= ss[0].c[others(ax).index(0)] <= m.hi + 1e-3), default=None)
                if R:
                    dep = R - min(abs(ss[0].lo), abs(ss[0].hi))
            shown = any(s is f for r in self.p.removed for _, f in r["items"] for s in ss)      # depth is on the cross-section
            t = (f"{len(ss)}X " if len(ss) > 1 else "") + f"SLOT {self.f(w)}{self.tol.size('slot', ax, w)} X {self.f(cc + w)} " + \
                ("THRU" if thru else "" if shown else f"↧{self.f(dep)}")
            t = t.strip()
            if not v:
                self.unplaced.append(t)
                continue
            view, tg = self.views[v], []
            a, k = others(ax)
            if self.p.turned and shown and d == 0 and entry == DIRS[v][1]:       # keyway: length here, width and depth on the cross-section
                (_, sg), up = self.in_plane(v, 0), {"bottom": "top", "top": "bottom"}[self.side(v, True)]
                for s in ss:
                    x0, x1, r = s.c[0] - cc / 2 - w / 2, s.c[0] + cc / 2 + w / 2, w / 2
                    for x in (x0 + r, x1 - r):
                        view.center_mark(self.pt(v, self.at(ax, (x, s.c[1]), s.hi)), r, 1.5)
                    near = min((x0, x1), key=lambda x: abs(x - self.p.origin[0]))
                    self.loc(0, near, ax, self.span(ax, (near, s.c[1]), s.lo, s.hi), "slot", 60)
                    view.dim(up, x0 * sg, x1 * sg, 0.0, 0.0, cc + w, axis=AX[0])
                    self.required[(AX[0], r3(cc + w))] = "slot length"
                    self.required[("slot", w)] = "slot width"
                continue
            for s in ss:
                P = self.pt(v, self.at(ax, s.c, s.hi))
                ends = [P]
                if s.dir >= 0:
                    e = (cc / 2, 0) if self.in_plane(v, s.dir)[0] == 0 else (0, cc / 2)
                    ends = [(P[0] - e[0], P[1] - e[1]), (P[0] + e[0], P[1] + e[1])]
                for q in ends:
                    view.center_mark(q, w / 2, 1.5)
                    tg.append((q, w / 2))
                bx = self.span(ax, s.c, s.lo, s.hi, w / 2)
                for i, c in ((a, s.c[0]), (k, s.c[1])):
                    if not (self.p.turned and i != 0 and abs(c) < 1e-3):
                        self.loc(i, c, ax, bx, "slot", 60, ("slot", ax, w, cc, d, entry))
            self.call(v, tg, [t, *self.tol.marks("slot", ax, w)], [("slot", w)], 9)

    def in_groove(self, m):
        return any(h.core and h.ax == m.ax and abs(h.core / 2 - m.r) < 5e-3 and math.dist(h.c, [m.loc[k] for k in others(m.ax)]) < 1e-2
                   and m.lo < h.hi and m.hi > h.lo for h in self.F.holes)

    def _bosses(self):
        g = defaultdict(dict)
        for m in self.F.bosses:
            a, k = others(m.ax)
            if self.p.turned and m.ax == 0 and math.hypot(m.loc[a], m.loc[k]) < 1e-2 or self.in_groove(m):
                continue                                 # given on the axis view, or in the note of the groove around it
            g[(m.ax, r3(2 * m.r))][(r3(m.loc[a]), r3(m.loc[k]))] = m
        for (ax, d), ms in g.items():
            by, (a, k) = defaultdict(list), others(ax)
            for c, m in ms.items():
                by[self.view_along(ax, 0, lambda v: self.rim(v, self.pt(v, self.at(ax, c, m.hi)), {m.r}))].append((c, m))
            for v, group in by.items():
                if not v and self._boss_side(ax, d, group):
                    continue
                if not v:                                # buried: say so instead of pointing at nothing
                    self.model_defined += [("Ø", d, "boss")] * len(group)
                    continue
                tg = []
                for c, m in group:
                    P = self.pt(v, self.at(ax, c, m.hi))
                    tg.append((P, m.r))
                    self.views[v].center_mark(P, m.r)
                    bx = self.span(ax, c, m.lo, m.hi, m.r)
                    self.loc(a, c[0], v, bx, "boss", 50, ("boss", ax, d))
                    self.loc(k, c[1], v, bx, "boss", 50, ("boss", ax, d))
                letter = next(filter(None, (self.round_datum(ax, c, [d]) for c, _ in group)), None)
                if letter:
                    q = self.p.datum_round[letter][2]
                    tg = [t_ for t_, (c, _) in zip(tg, group) if math.dist(c, q) < 0.02]
                t = (f"{len(group)}X " if len(group) > 1 else "") + self.dia("shaft", ax, d)
                self.call(v, tg, [t, *self.tol.marks("shaft", ax, d)], [("Ø", d)], 8, letter)

    def _marks(self):
        """Tolerance frames and roughness that no note on a size has taken: a leader of their own, to the surface they are for."""
        for fid, rows in self.tol.left().items():
            kind, ax, val, centres = rows[0]["kind"], rows[0]["ax"], rows[0]["v"][0], ()
            spots = {}                                   # view -> targets on a visible edge of this surface
            if kind == "face":
                for f in self.F.planes(ax):
                    if abs(f.off - val) < 0.02 and (f.n[ax] > 0) == (rows[0]["extra"] == "+"):
                        self._edge_on(ax, f, spots)
            elif kind in ("hole", "shaft"):
                if kind == "hole":
                    own = [(h.c, lo, hi) for h in self.F.holes if h.ax == ax for d, lo, hi in h.steps or [(h.d, h.lo, h.hi)] if abs(d - val) < 6e-3
                           and (not rows[0]["extra"] or math.dist(h.c, rows[0]["extra"]) < 0.02)]
                else:
                    own = [(tuple(m.loc[k] for k in others(ax)), m.lo, m.hi) for m in self.F.bosses if m.ax == ax and abs(2 * m.r - val) < 6e-3]
                centres = [c for c, *_ in own]
                for c, lo, hi in own:
                    self._walls_of(ax, c, val / 2, lo, hi, kind == "hole", spots)
            best = max(spots, key=lambda v: (len(spots[v]) > 1, v == "front", len(spots[v])), default=None)
            if best:
                self.call(best, spots[best][:8], [r["text"] for r in rows], (), 9)
                for r in rows:
                    r["printed"] = True

    def _edge_on(self, ax, f, spots):
        """Points where a flat face is seen as a line, with the direction of its open side."""
        for v in self.views:
            along = self.in_plane(v, ax)
            j = next((k for k in others(ax) if self.in_plane(v, k)), None) if along else None
            if j is None:
                continue
            out = [0.0, 0.0]
            out[along[0]] = along[1] * (1 if f.n[ax] > 0 else -1)
            k = 3 - ax - j
            cut = self.p.sections.get(v)                 # in a section, not at the mouth of a hole that goes into the face
            into = [(h.c, d / 2 + 1e-3) for h in self.F.holes if cut and h.ax == ax for d, lo, hi in h.steps or [(h.d, h.lo, h.hi)]
                    if abs((hi if f.n[ax] > 0 else lo) - f.off) < 0.02]

            def spot(t):
                q = [0.0, 0.0, 0.0]
                q[ax], q[j], q[k] = f.off, f.box[j] + t * (f.box[j + 3] - f.box[j]), f.box[k]
                P = self.pt(v, q)
                return P if self.on_edge(v, P) and not any(math.dist(c, [q[n] if n == j else cut[1] for n in others(ax)]) < r for c, r in into) else None
            found = [P for P in map(spot, (.5, .35, .65, .2, .8, .1, .9)) if P]
            if not found:                                # a narrow ring: the middle of each stretch that shows
                fine = [n / 100 for n in range(1, 100, 2)]
                runs = [list(g) for ok, g in groupby(fine, key=lambda t: spot(t) is not None) if ok]
                found = [spot(g[len(g) // 2]) for g in runs]
            if found:
                spots.setdefault(v, []).extend((P, 0, tuple(out)) for P in found)

    def _walls_of(self, ax, c, r, lo, hi, bore, spots):
        """Points on a cylinder: on its outline where it is seen from the side, on its circle where it is seen from the end."""
        for v in self.views:
            side = self.in_plane(v, ax)
            if side:
                a = next(k for k in others(ax) if self.in_plane(v, k))
                i, sg = self.in_plane(v, a)
                for t in (.5, .3, .7, .15, .85):
                    for w in (1, -1):
                        q = list(c)
                        q[others(ax).index(a)] += w * r
                        P, out = self.pt(v, self.at(ax, q, lo + t * (hi - lo))), [0.0, 0.0]
                        out[i] = w * sg * (-1 if bore else 1)
                        if self.on_edge(v, P):
                            spots.setdefault(v, []).append((P, 0, tuple(out)))
            else:
                P = self.pt(v, self.at(ax, c, hi))
                if self.rim(v, P, {r}):
                    spots.setdefault(v, []).append((P, r))

    def _boss_side(self, ax, d, group):
        """A boss that no view shows round, such as one on the far side, gets its diameter where it is seen from the side."""
        (c, m), F = group[0], self.F
        for w in sorted(self.views, key=lambda w: w not in self.p.sections):
            along = self.in_plane(w, ax)
            if not along:
                continue
            a = next(k for k in others(ax) if self.in_plane(w, k))
            i, sg = self.in_plane(w, a)
            mid = c[others(ax).index(a)]
            end = m.hi if F.box[ax + 3] - m.hi <= m.lo - F.box[ax] else m.lo             # the free end
            box = self.span(ax, c, m.lo, m.hi, m.r)
            if not all(self.seen(w, i, q * sg, box) == 2 for q in (mid - m.r, mid + m.r)):
                continue
            e = end * along[1]
            side = (("left", "right") if along[0] == 0 else ("bottom", "top"))[(end == m.hi) == (along[1] > 0)]
            self.views[w].dim(side, *sorted((mid * sg - m.r, mid * sg + m.r)), e, e, d, (f"{len(group)}X " if len(group) > 1 else "") + "Ø",
                                self.tol.size("shaft", ax, d), axis="Ø")
            self.required[("Ø", d)] = "boss"
            for q, _ in group:
                for k, x in zip(others(ax), q):
                    if self.in_plane(w, k):
                        self.loc(k, x, w, self.span(ax, q, m.lo, m.hi, m.r), "boss", 50, ("boss", ax, d))
            return True
        return False

    def _spheres(self):
        g = defaultdict(list)
        for f in self.F.faces:
            if f.kind == "sphere":
                g[r3(f.r)].append(f)
        rest = []
        for r, fs in sorted(g.items(), key=lambda kv: -sum(f.area for f in kv[1])):
            v = "front"
            spots = {tuple(round(q, 2) for q in f.loc) for f in fs}
            if r * self.views[v].s < 1.5 or len(rest) or sum(f.area for f in fs) < 0.02 * sum(f.area for f in self.F.faces):
                rest.append(r)
                continue
            ball = sum(f.area for f in fs) / len(spots) > 2.2 * math.pi * r * r           # more than a hemisphere: give the diameter
            n = f"{len(spots)}X " if len(spots) > 1 else ""
            self.call(v, [(self.pt(v, c), r) for c in spots], [n + (f"SØ{self.f(2 * r)}" if ball else f"SR{self.f(r)}")],
                      [("Ø", r3(2 * r)) if ball else ("R", r)], 9)
        self._sizes_note("UNMARKED SPHERICAL SURFACES", rest, lambda q: f"SR{self.f(q)}")

    def _cyclic(self):
        """Hexagons get one across-flats note; teeth get count, diameters and an enlarged detail."""
        for C in self.F.cyclic:
            v = next((r["view"] for r in self.p.removed for _, f in r["items"] if f is C and r["view"] in self.cuts), None) or self.view_along(C.ax)
            teeth = C.root > 0.6 * C.tip
            if C.hexagon:
                lines = [f"HEX {'SOCKET ' if C.internal else ''}{self.f(C.root)} A/F" + (f" ↧{self.f(C.hi - C.lo)}" if C.internal else "")]
                covers = [("A/F", C.root)]
            elif teeth:
                names = ("MAJOR", "MINOR") if C.internal else ("TIP", "ROOT")
                lines = [f"{C.n}X {'INTERNAL ' if C.internal else ''}PROFILE EQ SP", f"{names[0]} Ø{self.f(C.tip)}",
                         f"{names[1]} Ø{self.f(C.root)}", "FORM PER CAD MODEL"]
                covers = [("Ø", C.tip), ("Ø", C.root)]
            else:
                lines, covers = [f"{C.n}X CUTOUT EQ SP", "FORM PER CAD MODEL"], []
            whole = 0 < len(C.arcs) < 4 and not C.hexagon
            if whole:                                    # arcs on circles, joined by tangent lines: the note says it all
                lines = [f"{C.n}X {'INTERNAL ' if C.internal else ''}PROFILE EQ SP"] + [f"{C.n}X R{self.f(r)} CENTERED ON Ø{self.f(d)}" for r, d in C.arcs]
                lines += ["JOINED BY TANGENT LINES"] * any(f.kind == "plane" for f in C.faces)
                covers = [q for r, d in C.arcs for q in (("R", r), ("Ø", d))]
            elif not C.hexagon:
                self.model_defined.append(("repeated form", None, "profile"))
            if not v:
                self.unplaced.append(", ".join(lines))
                continue
            if self.p.turned and C.ax == 0 and not C.internal and teeth and not C.hexagon and not whole:
                lines.pop(1)                             # the tip diameter is on the axis view
                covers.pop(0)
            a, b = others(C.ax)
            view = self.cuts.get(v) or self.views[v]
            # Aim at the tip that points most nearly to the upper right.
            best, spot = None, lambda d, t: self.pt(v, self.at(C.ax, (C.c[0] + d / 2 * math.cos(t), C.c[1] + d / 2 * math.sin(t)), C.hi))
            turns, O = [math.radians(C.a_tip + 360 * i / C.n) for i in range(C.n)], self.pt(v, self.at(C.ax, C.c, C.hi))
            for t in turns:
                P = spot(C.tip, t)
                off = abs((math.degrees(math.atan2(P[1] - O[1], P[0] - O[0])) - 55 + 180) % 360 - 180)
                if best is None or off < best[0]:
                    best = (off, t, P)
            _, t, P = best
            tips, roots = [spot(C.tip, q) for q in turns], [spot(C.root, q + math.pi / C.n) for q in turns]
            aim = next(filter(None, ([q for q in qs if self.on_edge(v, q)] for qs in ([P] if C.hexagon else tips, roots))), None)
            if not aim:                                  # rounded or partly covered: the nearest edge that this view shows
                near = sorted(self.snap(v, q) for q in tips + roots)
                aim = [q for gap, q in near if gap < near[0][0] + 0.01 and gap * view.s < 3] or [P]
            self.call(v, [(q, 0) for q in aim[::math.ceil(len(aim) / 8)]], lines, covers, 9)
            view.center_mark(O, C.tip / 2)
            if teeth and not C.hexagon and not whole:
                gap = 0 if C.internal else math.pi / C.n
                mid = t - gap * (1 if P[0] >= O[0] else -1)      # the space below the marked tooth, clear of cutting-plane letters
                rm = (C.tip + C.root) / 4
                c = self.pt(v, self.at(C.ax, (C.c[0] + rm * math.cos(mid), C.c[1] + rm * math.sin(mid)), C.hi))
                rad = max((C.tip - C.root) * 0.62, 0.85 * math.pi * C.tip / C.n)
                calls = []
                rr = sorted({r3(f.r) for f in C.faces if f.kind == "cyl" and math.hypot(f.loc[a] - C.c[0], f.loc[b] - C.c[1]) > 1e-2})
                near, every = [], set()
                for f in C.faces:
                    if f.kind == "cyl" and rr and r3(f.r) == rr[0]:
                        every.add((round(f.loc[a], 2), round(f.loc[b], 2)))
                        q = [(f.box[i] + f.box[i + 3]) / 2 - f.loc[i] for i in (a, b)]
                        k = f.r / (math.hypot(*q) or 1)          # from the middle of its box out to the arc itself
                        m = self.pt(v, self.at(C.ax, (f.loc[a] + k * q[0], f.loc[b] + k * q[1]), C.hi))
                        if math.dist(m, c) < rad * 0.9:
                            near.append((m, 0))
                small = (C.tip - C.root) / 2 * view.s < 9        # then it gets a detail, else the notes go on the view itself
                if near:
                    calls.append((near, [f"R{self.f(rr[0])}" if small else f"{len(every)}X R{self.f(rr[0])}"]))
                fa = flank_angle(self.F, C)
                if fa:
                    q = [self.pt(v, [(f.box[i] + f.box[i + 3]) / 2 for i in range(3)]) for f in C.faces if f.kind == "plane"]
                    fl = [(p, 0) for p in q if math.dist(p, c) < rad * 0.8 and abs(math.dist(p, O) - math.hypot(*fa[1])) < 1e-2]
                    if fl:
                        calls.append((fl, [f"{fa[0]:g}° BETWEEN FLANKS"]))
                if small:
                    self.details.append(dict(view=v, c=c, r=rad, calls=calls))
                else:
                    for tg, t in calls:
                        self.call(v, tg, t, (), 6)

    def _rounds(self):
        F, g = self.F, defaultdict(list)
        same = lambda r, m: m.ax == r.ax and abs(m.r - r.r) < 5e-3 and math.dist(r.c, [m.loc[k] for k in others(m.ax)]) < 5e-3
        for r in F.rounds:                               # a boss already has its Ø, and a sliver is a slip of the modeller
            if not (self.p.turned and r.ax != 0) and not any(same(r, m) for m in F.bosses) and r.hi - r.lo > 0.02:
                g[(r.ax, r3(r.r))].append(r)
        cross = self._cutouts() if self.p.turned else []
        rest = [SimpleNamespace(r=r, convex=convex, faces=faces, arcs=[]) for r, convex, faces in cross]
        off = {ax: {r3(f.off) for f in F.planes(ax)} | {r3(F.box[ax]), r3(F.box[ax + 3])} for ax in range(3)}
        circles = defaultdict(set)
        for m in F.bosses:
            circles[m.ax].add((tuple(r3(m.loc[k]) for k in others(m.ax)), r3(m.r)))
        order = sorted(g.items(), key=lambda kv: -kv[0][1] * (1 + 0.3 * len(kv[1])))
        limit = max(1, round(4 * self.density)) if len(order) > 5 else 5
        shown = 0
        for (ax, r), rs in order:
            a, k = others(ax)
            mid = lambda x, i=0: tuple(self.at(ax, (x.a_mid, x.a_alt)[i], x.at))
            v, seen = self.edge_view(ax, [mid(x, i) for x in rs for i in (0, 1)])
            left = lambda xs: [SimpleNamespace(r=r, convex=x.convex, faces=x.faces, arcs=[(v, P, x.c) for P in (mid(x), mid(x, 1)) if P in seen][:1]) for x in xs]
            if not seen or shown >= limit or r * self.views[v].s < 0.5:
                rest += left(rs)
                continue
            shown += 1
            uniq = {(r3(x.c[0]), r3(x.c[1])): x for x in rs if mid(x) in seen or mid(x, 1) in seen}
            rest += left(x for x in rs if not any(math.dist(x.c, c) < 0.02 for c in uniq))          # no view shows these as arcs
            tg = []
            for c, x in uniq.items():
                C = self.pt(v, self.at(ax, c, x.at))
                if x.convex and 3 <= r * self.views[v].s <= 40 and self.views[v]._drawn(C, r) is not None:
                    tg.append((C, r))                    # an outside radius: the leader points at the centre
                else:
                    P = self.pt(v, mid(x) if mid(x) in seen else mid(x, 1))
                    sg = 1 if x.convex else -1           # from the open side: outside of an edge, inside of a corner
                    tg.append((P, 0, (sg * (P[0] - C[0]), sg * (P[1] - C[1]))))
                touch = sum(any(abs(abs(q - o) - r) < 6e-3 for o in off[i]) for i, q in ((a, c[0]), (k, c[1])))
                touch += sum(any(abs(math.dist(c, m) - q) < 6e-3 for q in (R + r, abs(R - r))) for m, R in circles.get(ax, ()))
                # Two lines or circles that it touches fix the centre, and so does a hole or boss around the same centre.
                tangent = touch >= 2 or any(math.dist(m, c) < 0.02 for m in self._located(ax)[1])
                inside = all(F.box[i] <= q <= F.box[i + 3] for i, q in ((a, c[0]), (k, c[1])))
                if not tangent and inside and len(uniq) <= 4 and not self.p.turned:
                    bx = self.span(ax, c, x.at, x.at)
                    self.loc(a, c[0], v, bx, "arc centre", 12)
                    self.loc(k, c[1], v, bx, "arc centre", 12)
                    self.views[v].center_mark(self.pt(v, self.at(ax, c, x.at)), 0.0, 2.0)
            if not self.call(v, tg, [(f"{len(uniq)}X " if len(uniq) > 1 else "") + f"R{self.f(r)}"], [("R", r)], 4):
                self.model_defined.pop()
                rest += left(uniq.values())
        rest += [SimpleNamespace(r=r, convex=convex, faces=faces, arcs=[]) for r, convex, faces in
                 self._fillets(max(1, limit - shown)) + [(r3(f.r), not f.concave, [f]) for f in self.fillets]]
        self._unmarked(rest)

    def _unmarked(self, rest):
        """The note can give one radius for the inside corners and one for the outside edges: the one that no leader can show, else the
        most frequent. Every other radius gets a leader at one of its arcs, with the number of places. What cannot be marked is reported."""
        general, text = {}, lambda r: f"R{self.f(r)}"
        for convex, name in ((False, "FILLETS"), (True, "ROUNDS")):
            sizes = {t: list(qs) for t, qs in _grouped([q for q in rest if q.convex == convex], lambda q: text(q.r))}
            if not sizes:
                continue
            number = {t: fillet_runs(self.F, [f for q in qs for f in q.faces]) for t, qs in sizes.items()}
            arcs = {t: [a for q in qs for a in q.arcs if q.r * self.views[a[0]].s >= 0.5] for t, qs in sizes.items()}
            usual = max(sizes, key=lambda t: (not arcs[t], number[t], sizes[t][0].r))
            lost = []
            for t, qs in sorted(sizes.items(), key=lambda kv: -kv[1][0].r):
                if t == usual:
                    continue
                v = Counter(a[0] for a in arcs[t]).most_common(1)[0][0] if arcs[t] else None
                tg = []
                for w, P, c in arcs[t]:
                    if w == v:
                        P, C = self.pt(v, P), self.pt(v, self.at(DIRS[v][0], c, 0))
                        tg.append((P, 0, tuple((1 if convex else -1) * (p - q) for p, q in zip(P, C))))
                if v is None or not self.call(v, tg, [f"{number[t]}X {t}" if number[t] > 1 else t], [("R", qs[0].r)], 4):
                    if v is not None:
                        self.model_defined.pop()
                    self.model_defined.append(("R", qs[0].r, "radius"))
                    lost.append(t)
            general[name] = usual + (f", IN PLACES {', '.join(lost)} PER CAD MODEL" if lost else "")
        if len(general) == 2 and len(set(general.values())) == 1:
            general = {"FILLETS AND ROUNDS": general["ROUNDS"]}
        self.notes += [f"UNMARKED {name}: {t}" for name, t in general.items()]

    def _cutouts(self):
        """Round cut-outs across a turned part, such as notches in its rim: radius, and depth from the face they start at.
        Returns those that are left for the general note: [(radius, outside edge?, faces)]."""
        F, g, rest = self.F, defaultdict(list), []
        for r in F.rounds:
            if r.ax != 0 and not any(m.ax == r.ax and abs(m.r - r.r) < 5e-3 for m in F.bosses):
                x, off = r.c if others(r.ax)[0] == 0 else r.c[::-1]
                g[(r3(r.r), r3(x), r3(abs(off)), r.convex)].append(r)
        for (rad, x, off, convex), rs in sorted(g.items(), key=lambda kv: -len(kv[1]) * kv[0][0]):
            found = []
            for ax in {r.ax for r in rs}:                # equal ones about the axis: the view that shows some of them is enough
                pts = [tuple(self.at(ax, p, r.at)) for r in rs if r.ax == ax for p in {r.a_mid, r.a_alt}]
                v, seen = self.edge_view(ax, pts)
                if seen:
                    found.append((v == "front", len(seen), v, seen))
            if not found or rad * self.views[max(found)[2]].s < 0.5:
                rest.append((rad, convex, [f for r in rs for f in r.faces]))
                continue
            _, _, v, seen = max(found)
            lo, hi = F.box[0], F.box[3]
            n = f"{len(rs)}X " if len(rs) > 1 else ""
            t = f"{n}R{self.f(rad)}"
            deep = x + rad - lo if x - rad < lo < x + rad else hi - (x - rad) if x - rad < hi < x + rad else 0
            if deep and off < 1e-2 and not convex:       # open to an end face: complete in one note
                t += f" X {self.f(deep)} DEEP"
            elif not convex and lo < x < hi:
                r = next(r for r in rs if tuple(self.at(r.ax, r.a_mid, r.at)) in seen or tuple(self.at(r.ax, r.a_alt, r.at)) in seen)
                self.loc(0, x, v, self.span(r.ax, r.c, r.at, r.at), "arc centre", 30)
                self.views[v].center_mark(self.pt(v, self.at(r.ax, r.c, r.at)), 0.0, 2.0)
            if not self.call(v, [(self.pt(v, p), 0) for p in seen], [t], [("R", rad)], 7):
                self.model_defined.pop()
                rest.append((rad, convex, [f for r in rs for f in r.faces]))
        return rest

    def _fillets(self, limit):
        """Fillets round the axis of a turned part show their true radius in the axis view.
        Returns those that get no leader: [(radius, outside edge?, faces)]."""
        g, rest, V, own = defaultdict(dict), [], self.views["front"], defaultdict(list)
        for f in self.F.faces:
            if f.kind != "torus":
                continue
            if not (self.p.turned and f.ax == 0 and math.hypot(f.loc[1], f.loc[2]) < 1e-2):
                rest.append((r3(f.r2), not f.concave, [f]))
                continue
            own[r3(f.r2)].append(f)
            ends = [(p[0], math.hypot(p[1], p[2])) for p in _vertices(f.topo)] or [(f.loc[0], f.r + f.r2)]
            dx, dr = (sum(e[i] for e in ends) / len(ends) - c for i, c in ((0, f.loc[0]), (1, f.r)))
            d = math.hypot(dx, dr) or 1
            P = (f.loc[0] + dx / d * f.r2, f.r + dr / d * f.r2)                            # the middle of the arc
            sg = -1 if f.concave else 1
            g[r3(f.r2)][(r3(P[0]), r3(P[1]))] = (*P, sg * dx, sg * dr)
        for r, spots in sorted(g.items(), key=lambda kv: (-len(kv[1]), -kv[0])):
            tg = [(self.pt("front", (x, k * y, 0)), 0, self.pt("front", (dx, k * dy, 0))) for x, y, dx, dy in spots.values() for k in (1, -1)]
            tg = [t for t in tg if self.on_edge("front", t[0])]
            if limit <= 0 or r * V.s < 0.7 or not tg or \
                    not self.call("front", tg, [(f"{len(spots)}X " if len(spots) > 1 else "") + f"R{self.f(r)}"], [("R", r)], 4):
                rest += [(r, not f.concave, [f]) for f in own[r]]
                self.model_defined = [m for m in self.model_defined if m != (f"R{self.f(r)}", None, "note")]
            limit -= 1
        return rest

    def _cones(self):
        """Tapers: a short one gets length and angle, a long or free-standing one the diameters of both ends."""
        F, g = self.F, {}
        for f in F.cones:
            if id(f) not in F.taken:
                a, k = others(f.ax)
                g[(f.ax, r3(f.loc[a]), r3(f.loc[k]), r3(f.lo), r3(f.hi), f.concave)] = f         # split halves count once
        small, given, equal = min(F.size), [2 * m.r for m in F.bosses], defaultdict(list)
        for (ax, u, w, lo, hi, concave), f in g.items():
            a, k = others(ax)
            L, big, end = hi - lo, 2 * max(f.r, f.r2), 2 * min(f.r, f.r2)
            views = [v for v in self.views if self.in_plane(v, ax)]
            views.sort(key=lambda v: (v not in self.p.sections) if concave else v != "front")
            spot = None
            for v in views:
                side = next(q for q in (a, k) if self.in_plane(v, q))
                pts = []
                for sg in (1, -1):
                    c = [u, w]
                    c[0 if side == a else 1] += sg * (big + end) / 4
                    pts.append(self.pt(v, self.at(ax, c, (lo + hi) / 2)))
                pts = [p for p in pts if self.on_edge(v, p)]
                if pts and L * self.views[v].s >= 0.35:
                    spot = v, pts
                    break
            if not concave and L < 0.3 * small and any(abs(d - big) < 5e-3 or end and abs(d - end) < 5e-3 for d in given):
                t = f"{self.f(L)} X {math.degrees(math.atan2((big - end) / 2, L)):.4g}°"
            else:
                t = f"Ø{self.f(big)} TO " + (f"Ø{self.f(end)}" if end > 1e-3 else "A POINT") + f" X {self.f(L)} LONG"
            equal[(t, r3(L))].append((spot, ax, u, w, lo, hi, big))
        for (t, L), qs in equal.items():
            seen = defaultdict(list)
            for spot, *_ in qs:
                if spot:
                    seen[spot[0]] += [(p, 0) for p in spot[1]]
            v = max(seen, key=lambda v: len(seen[v]), default=None)
            if v is None or not self.call(v, seen[v], [(f"{len(qs)}X " if len(qs) > 1 else "") + t], [("taper", L)], 6):
                self.model_defined += [("length", L, "taper")] * (len(qs) - (v is not None))
                continue
            for spot, ax, u, w, lo, hi, big in qs:
                if not any(abs(p.off - q) < 5e-3 for p in F.planes(ax) for q in (lo, hi)):       # between two cylinders: where it starts
                    near = min((lo, hi), key=lambda q: abs(q - self.p.origin[ax]))
                    self.loc(ax, near, (spot or (v,))[0], self.span(ax, (u, w), near, near, big / 2), "taper", 45)
                if not (self.p.turned and ax == 0):
                    for i, c in zip(others(ax), (u, w)):
                        self.loc(i, c, ax, self.span(ax, (u, w), lo, hi, big / 2), "boss", 45)

    def _sizes_note(self, head, vals, text):
        vals = sorted(set(vals))
        if vals:
            t = ", ".join(map(text, vals)) if len(vals) <= 4 else f"{text(vals[0])} TO {text(vals[-1])}, PER CAD MODEL"
            self.notes.append(f"{head}: {t}")

    def _chamfers(self):
        txt = lambda c: f"{self.f(c)} X 45°"
        g = defaultdict(list)
        for ax, a, b, p, chain, ring in self.F.chamfers:
            g[(a, ring)].append((ax, b, p, chain))
        rest = []
        for i, ((c, ring), ps) in enumerate(sorted(g.items(), key=lambda kv: -len(kv[1]))):
            by, n = defaultdict(list), len({q[3] for q in ps})           # count cuts, not faces
            for ax, rm, p, _ in ps:
                if ax < 0:                               # counted, but it cannot carry the leader
                    continue
                if ax >= 10:                             # chamfer on a turned edge, seen from the side
                    v = "front" if self.p.turned else next((v for v in self.views if DIRS[v][0] != ax - 10), None)
                else:
                    v = self.edge_view(ax, [p])
                    v = v[0] if v[1] else None
                if v and c * self.views[v].s >= 0.35:
                    if ax >= 10:
                        k = next(k for k in others(ax - 10) if self.in_plane(v, k))
                        by[v] += [(q, 0) for sg in (1, -1) for q in [self.pt(v, [q + (sg * rm if j == k else 0) for j, q in enumerate(p)])] if self.on_edge(v, q)]
                    else:
                        by[v].insert(0, (self.pt(v, p), 0))
            if not any(by.values()) or i >= 3:
                rest.append(c)
                continue
            v = max(by, key=lambda k: (k == "front" and bool(self.p.turned), len(by[k])))
            if not self.call(v, by[v], [(f"{n}X " if n > 1 else "") + txt(c) + " ALL AROUND" * ring], [("C", c)], 4):
                self.model_defined.pop()
                rest.append(c)
        self._sizes_note("UNMARKED CHAMFERS", rest, txt)

    def _turned(self):
        """Diameters on the axis view. Steps are dimensioned off the end they can be reached from."""
        F, V, b = self.F, self.views["front"], self.F.box
        for v, view in self.views.items():               # the axis, in every view from the side
            if self.in_plane(v, 0):
                view.center_line(self.pt(v, (b[0], 0, 0)), self.pt(v, (b[3], 0, 0)), 4)
        steps = defaultdict(list)
        for m in F.bosses:
            if m.ax == 0 and math.hypot(m.loc[1], m.loc[2]) < 1e-2 and not self.in_groove(m):
                steps[r3(2 * m.r)].append(SimpleNamespace(lo=m.lo, hi=m.hi, r=m.r))
        for C in F.cyclic:
            if C.ax == 0 and not C.internal and (C.hexagon or C.root > 0.6 * C.tip):
                steps[C.root if C.hexagon else C.tip].append(SimpleNamespace(lo=C.lo, hi=C.hi, r=C.tip / 2, hexagon=C.hexagon))
        prof = [m for ms in steps.values() for m in ms]
        A = self.p.axis_datum and r3(2 * self.p.axis_datum)
        for d, ms in sorted(steps.items()):
            if any(getattr(m, "hexagon", False) for m in ms):
                continue                                 # given across flats in the end view
            r = d / 2
            opt = []
            for m in ms:
                if all(q.r <= r + 1e-3 for q in prof if q.lo >= m.hi - 1e-3):
                    opt.append((b[3] - m.hi, 0, "right", m.hi))
                if all(q.r <= r + 1e-3 for q in prof if q.hi <= m.lo + 1e-3):
                    opt.append((m.lo - b[0], 1, "left", m.lo))
            n = len(ms)
            pre = (f"{n}X " if n > 1 else "") + "Ø"
            if self.tol.needs_note("shaft", 0, d, room=self._room(V, d)):
                m = max(ms, key=lambda m: m.hi - m.lo)
                at = [((m.lo + k * (m.hi - m.lo), q), 0, (0, q)) for k in (.5, .3, .7, .15, .85) for q in (r, -r)]
                self.call("front", [t for t in at if self.on_edge("front", t[0])] or at[:2],
                          [pre + self.dia("shaft", 0, d)[1:], *self.tol.marks("shaft", 0, d)], [("Ø", d)], 9, "A" if self.opts.datums and d == A else None)
            elif opt:
                opt.sort()
                same = [o for o in opt if abs(o[0] - opt[0][0]) < 1e-6]
                _, _, side, x = min(same, key=lambda o: len(V.linear[o[2]]))
                self.required[("Ø", d)] = "diameter"
                V.dim(side, -r, r, x, x, d, pre, self.tol.size("shaft", 0, d), axis="Ø", datum="A" if self.opts.datums and d == A else None)
            else:                                        # groove or neck between larger diameters
                m = ms[0]
                w, x = m.hi - m.lo, (m.lo + m.hi) / 2
                t = [f"{f'{n}X ' if n > 1 else ''}{self.f(w)} WIDE X {self.dia('shaft', 0, d)}"]
                if w * V.s < 4 and len(self.details) < 2:
                    deep = max((q.r for q in prof if q.hi <= m.lo + 1e-2 or q.lo >= m.hi - 1e-2), default=r) - r
                    self.required[("Ø", d)] = "diameter"
                    self.details.append(dict(view="front", c=(x, r + deep / 2), r=1.3 * max(w, deep), calls=[([((x, r), 0)], t)], covers=[("Ø", d)]))
                else:
                    self.call("front", [((x, r), 0), ((x, -r), 0)], t, [("Ø", d)], 9)
        ev = self.view_along(0)                          # flats milled on the outside: from the axis, in the end view
        cut = {id(f) for r in self.p.removed for _, f in r["items"]}
        for f in F.faces:
            if f.kind == "plane" and f.ax in (1, 2) and id(f) not in F.taken | cut and not self.F.in_slot(f):
                if ev:
                    self.loc(f.ax, f.off, 0, f.box, "flat", 40)
                else:
                    self.model_defined.append((AX[f.ax], f.off, "flat"))

    # -- choose view, side and style for every location
    def _emit(self):
        plan, used, done = defaultdict(list), defaultdict(int), defaultdict(list)
        fits = lambda s, v: s.pref == v or DIRS[v][0] == s.pref          # pref: a view, a model axis or None
        pair = lambda s, t, ax: all(abs(s.box[k + j] - t.box[k + j]) < 0.01 for k in others(ax) for j in (0, 3))      # two sides of a rib
        for (ax, val), src in sorted(self.pos.items(), key=lambda kv: -max(s.w for s in kv[1])):
            pref = [s for s in src if s.pref is not None]
            cand = []
            for v in self.views:
                ip = self.in_plane(v, ax)
                if ip and not ("#" in v and any(s.w >= 100 for s in src)):               # overall sizes belong to the whole part
                    # Holes, slots and patterns are located by centres, which carry no edge of their own.
                    see = 2 if any(s.w >= 100 or s.what in CENTRES and fits(s, v) for s in src) else \
                        max(self.seen(v, ip[0], val * ip[1], s.box) for s in src)
                    if not see:                          # never dimension to something the view does not show
                        continue
                    sc = (4 if any(fits(s, v) for s in pref) else 0) + (1.5 if v == "front" and ax != 2 else 0) - 5 * (see == 1)
                    sc += 0.2 * any(pair(s, t, ax) for s in src for t in done[(v, ax)])
                    cand.append((sc - 0.3 * (v in self.p.sections and v != "front") - 0.03 * used[(v, ax)], v, ip))
            if not cand:
                self.model_defined.append((AX[ax], val, f"hidden {src[0].what}"))
                self.hidden.append((ax, val, src))
                if max(s.w for s in src) == ASKED:
                    self.missed.append(f"plan.dims: no view shows an edge or a centre at {AX[ax]} = {val:g}")
                continue
            _, v, (i, sg) = max(cand)
            used[(v, ax)] += 1
            done[(v, ax)] += src
            # A wall that this view hides is sized in a view that shows it: the size of what stands in front of it at the same place does
            # not tell where it is. Is there no such view, then it is as hidden as a wall that shares its place with nothing, unless it
            # goes on from one that is seen: the same plane, facing the same way.
            homes, away = defaultdict(list), []
            walls = [(s, self.edge_part(v, ax, val, s.box)) for s in src if s.what == "face"]
            k = 3 - ax - DIRS[v][0]
            reach = lambda s: s.box[k + 3] - s.box[k]
            for s, here in walls:
                if here >= 0.1 or min((s.box[k + 3] - s.box[k] for k in others(ax)), default=0) <= self.least():
                    continue
                part, w = max(((self.edge_part(w, ax, val, s.box), w) for w in self.views if w != v and self.in_plane(w, ax)), default=(0, None))
                if part > 0.5:
                    homes[w].append(s)
                    away.append(s)
                elif part < 0.1 and not any(t.faces == s.faces and q * reach(t) > self.least() for t, q in walls):
                    away.append(s)
                    self.model_defined.append((AX[ax], val, f"hidden {s.what}"))
                    self.hidden.append((ax, val, [s]))
            box = [s.box for s in ([s for s in pref if fits(s, v)] or [s for s in src if not any(s is q for q in away)] or src)]
            what = "tangent" if any(s.what == "tangent" for s in src) else src[0].what
            plan[(v, ax)].append(SimpleNamespace(v=val, sg=sg, box=box, w=max(s.w for s in src) + 2 * len(src), what=what,
                                                 groups={s.group for s in src} - {None}, given=all(s.given for s in src)))
            # A hole is located where it is seen as a circle, even when a hole in another face lines up with it.
            for s in pref:
                if s.what in CENTRES and not fits(s, v):
                    w = s.pref if s.pref in self.views else next((w for w in self.views if DIRS[w][0] == s.pref), None)
                    if w and self.in_plane(w, ax):
                        homes[w].append(s)
            for w, own in homes.items():
                plan[(w, ax)].append(SimpleNamespace(v=val, sg=self.in_plane(w, ax)[1], box=[s.box for s in own], w=max(s.w for s in own), what=own[0].what,
                                                     groups={s.group for s in own} - {None}, given=False))
        self.overall = {}
        for (v, ax), items in plan.items():
            self._emit_axis(v, ax, items)
        for ax, (v, args, *_) in self.overall.items():       # datum inside the part: overall size once, for reference
            if args and not self.given(ax):
                self.views[v].dim(*args, axis=AX[ax], ref=True)

    @staticmethod
    def _pitches(items, o, both=()):
        """Holes of one pattern belong together: the first is located from the datum, the others from the first one.
        Two positions get the distance between them, equal steps get "3X 20 (= 60)". `both` are the two sides of ribs and grooves."""
        drop = set()
        for i in items:
            i.base, i.steps = None, 1
        count = Counter(g for i in items for g in i.groups)
        for g in sorted(count, key=lambda g: (-count[g], str(g))):
            on = sorted((i for i in items if g in i.groups), key=lambda i: abs(i.v - o))
            if len(on) < 2 or (on[0].v - o) * (on[-1].v - o) < 0 or any(i.base or id(i) in drop for i in on) or max(i.w for i in on) >= 100:
                continue
            step = {round(abs(b.v - a.v), 2) for a, b in zip(on, on[1:])}
            if len(on) > 2 and (max(step) - min(step) > 0.011 or any(len(i.groups) > 1 for i in on[1:-1])):
                continue
            if any(i.base is on[-1] for i in items):
                continue
            on[-1].base, on[-1].steps = on[0], len(on) - 1
            drop |= {id(i) for i in on[1:-1]}
        for a, b in both:                                # the thickness of a rib, the width of a groove
            on = [next((i for i in items if abs(i.v - q) < 6e-3), None) for q in sorted((a, b), key=lambda q: abs(q - o))]
            if None in on or (a - o) * (b - o) <= 0 or any(i.base or i.w >= 100 or id(i) in drop for i in on) or any(i.base is on[1] for i in items):
                continue
            on[1].base = on[0]
        return [i for i in items if id(i) not in drop]

    def _walls(self, ax):
        """Two equal faces back to back or facing each other, with nothing between them: the sides of a rib or of a groove."""
        fs = sorted((f for f in self.F.planes(ax) if f.n and id(f) not in self.F.taken and not self.F.in_slot(f)), key=lambda f: f.off)
        alike = lambda f, g: all(abs(f.box[k + j] - g.box[k + j]) < 0.01 for k in others(ax) for j in (0, 3))
        out, used = [], set()
        for sign in (-1, 1):                             # ribs first
            for n, f in enumerate(fs):
                g = next((g for g in fs[n + 1:] if g.off > f.off + 1e-2 and alike(f, g)), None)
                if g and f.n[ax] * sign > 0.5 and g.n[ax] * sign < -0.5 and not used & {r3(f.off), r3(g.off)}:
                    used |= {r3(f.off), r3(g.off)}
                    out.append((f.off, g.off))
        return out

    def given(self, ax):
        """Is the overall size along this axis on another view?"""
        return False

    def _start(self, v, boxes, hor, side):
        """Where an extension line leaves the part: the end of the feature nearest to that side."""
        o, low = (1 if hor else 0), side in ("bottom", "left")
        e = [(min if low else max)(self.pt(v, b[:3])[o], self.pt(v, b[3:])[o]) for b in boxes]
        return min(e) if low else max(e)

    def home(self, v):
        """Where the sizes of this view start. A free cut may leave the datums out: its sizes then start at the largest hole in it that
        another view locates, because nobody can measure from a line in the air."""
        if v not in self._homes:
            o, axes = self.p.origin, others(DIRS[v][0])
            if "#" in v:
                body, plain = self.views[v].proj.bounds(), [w for w in self.views if "#" not in w and DIRS[w][0] == DIRS[v][0]]
                on = lambda i, sg, q: body[i] - 0.02 <= q * sg <= body[i + 2] + 0.02
                fixed = lambda h: any(self.hole_rim(w, g) for g in self.F.holes if g.ax == h.ax and math.dist(g.c, h.c) < 0.02 for w in plain)
                hs = [h for h in self.F.holes if h.ax == DIRS[v][0] and self.hole_rim(v, h) and fixed(h)]
                if hs and not all(on(*self.in_plane(v, k), o[k]) for k in axes):
                    h = max(hs, key=lambda h: h.d)
                    c = h.c
                    self.views[v].center_mark(self.pt(v, self.at(h.ax, c, h.hi)), h.d / 2)
                    o = [c[axes.index(k)] if k in axes else o[k] for k in range(3)]
            self._homes[v] = o
        return self._homes[v]

    def _emit_axis(self, v, ax, items):
        view, o, F = self.views[v], self.home(v)[ax], self.F
        if o != self.p.origin[ax]:                       # the place of the hole itself is given in the other view
            items = [i for i in items if abs(i.v - o) > 5e-3]
        hor = self.in_plane(v, ax)[0] == 0
        ends = ("bottom", "top") if hor else ("left", "right")

        def apart(i, k):
            """Extension lines too close to each other: can one go out on this side of the view and the other on that side?"""
            (a0, a1), (b0, b1) = ([f(self.pt(v, c)[1 if hor else 0] for b in q.box for c in (b[:3], b[3:])) for f in (min, max)] for q in (i, k))
            to = ends if a1 < b0 + 1e-3 else ends[::-1] if b1 < a0 + 1e-3 else None
            if not to or getattr(i, "to", to[0]) != to[0] or getattr(k, "to", to[1]) != to[1]:
                return False
            i.to, k.to = to
            return True
        # Offsets too small to read at this scale, or almost on top of a more important one, stay with the model.
        items.sort(key=lambda i: -i.w)
        keep = []
        for i in items:
            near = min([abs(i.v - o)] + [abs(i.v - k.v) for k in keep if (i.v - k.v) * view.s >= LINE_GAP or (k.v - i.v) * view.s >= LINE_GAP
                                         or i.w >= 60 or i.given or not apart(i, k)]) * view.s
            twin = any((i.v - o) * (k.v - o) < 0 and 6e-3 < abs(i.v + k.v - 2 * o) < 0.25 for k in keep)     # almost a mirror image
            if not self.p.turned and (i.w < 60 and near < LINE_GAP or i.w < 30 and twin):
                if not i.given:
                    self.model_defined.append((AX[ax], i.v, i.what))
            else:
                keep.append(i)
        items = keep
        if not items:
            return
        sg = items[0].sg
        d0 = self.side(v, hor)
        d1 = {"bottom": "top", "top": "bottom", "left": "right", "right": "left"}[d0]
        style, h = self.opts.dimension_style, view.h
        want = lambda val, what: self.required.__setitem__((AX[ax], r3(val)), what)
        face = [f.box for f in F.planes(ax) if abs(f.off - o) < 5e-3 and id(f) not in F.taken]
        k = 1 if hor else 0
        edge = {s: view.body[(k if s in ("bottom", "left") else k + 2)] / view.s for s in (d0, d1)}
        deep = abs(edge[d0] - edge[d1]) or 1

        def ostart(s):
            """Where the extension line of the origin starts: at the datum face, or at the bore or boss whose centre it is."""
            if face or self.p.turned:
                return self._start(v, face, hor, s) if face else 0.0
            axes = [self.span(h.ax, h.c, h.lo, h.hi) for h in F.holes if h.ax != ax and abs(h.c[others(h.ax).index(ax)] - o) < 5e-3]
            axes += [self.span(m.ax, [m.loc[q] for q in others(m.ax)], m.lo, m.hi) for m in F.bosses if m.ax != ax and abs(m.loc[ax] - o) < 5e-3]
            at = self._start(v, axes, hor, s) if axes else edge[s]
            return at if abs(at - edge[s]) < 0.55 * deep else edge[s]              # but it does not run through the whole part

        def nearer(*boxes):
            """The side these features can be reached from without crossing the part. The usual side wins when it is close."""
            far = [max(abs(self._start(v, b, hor, s) - edge[s]) for b in boxes) for s in (d0, d1)]
            return d1 if style != "ordinate" and far[1] + 0.25 * deep < far[0] else d0

        lo, hi = F.box[ax], F.box[ax + 3]
        if lo + 1e-3 < o < hi - 1e-3 and not self.p.turned:                # round ends either side of a centre: the overall size says it once
            ends = [i for i in items if i.what == "tangent" and min(abs(i.v - lo), abs(i.v - hi)) < 6e-3]
            items = [i for i in items if not any(i is e for e in ends)]
            if ends and any(m.ax != ax and abs(m.loc[ax] - (lo + hi) / 2) < 5e-3 and abs(2 * m.r - (hi - lo)) < 0.02 for m in F.bosses):
                self.overall[ax] = (v, None)             # and a diameter says the same
        # Features mirrored about a centre datum: one dimension across both, not two halves.
        pairs = [(p, q) for p in items for q in items if p.v > o > q.v and abs(p.v + q.v - 2 * o) < 6e-3]
        if style == "ordinate":
            pairs = []
        pairs.sort(key=lambda t: -min(t[0].w, t[1].w))
        keep = max(2, round(5 * self.density))
        for p, q in [t for t in pairs[keep:] if min(t[0].w, t[1].w) < 40 and max(t[0].w, t[1].w) < ASKED]:
            items = [i for i in items if i is not p and i is not q]
            self.model_defined.append((AX[ax], p.v, p.what))
        pairs = pairs[:keep]
        lo_, hi_ = (view.body[k_] / view.s for k_ in ((0, 2) if hor else (1, 3)))
        if pairs and not self.p.turned and abs(o * sg - (lo_ + hi_) / 2) < 0.02:       # sizes across the middle need the line of symmetry
            e0, e1 = (view.body[k_] / view.s for k_ in ((1, 3) if hor else (0, 2)))
            view.center_line(*(((o * sg, e0), (o * sg, e1)) if hor else ((e0, o * sg), (e1, o * sg))))
        for p, q in pairs:
            items = [i for i in items if i is not p and i is not q]
            if p.what == "tangent":                      # already given by the diameter
                continue
            if any(q_.convex and q_.ax != ax and abs(2 * q_.r - (p.v - q.v)) < 6e-3 and abs(q_.c[others(q_.ax).index(ax)] - o) < 6e-3 for q_ in F.rounds):
                continue                                 # two flanks that run into a round end: its radius says it
            want(p.v - q.v, p.what)
            if abs(p.v - F.box[ax + 3]) < 6e-3 and abs(q.v - F.box[ax]) < 6e-3:
                self.overall[ax] = (v, None)
            sd = getattr(p, "to", None) or getattr(q, "to", None) or nearer(p.box, q.box)
            view.dim(sd, q.v * sg, p.v * sg, self._start(v, q.box, hor, sd), self._start(v, p.box, hor, sd), p.v - q.v, axis=AX[ax])

        # Each remaining location goes to the side it can reach without crossing the part.
        sides = {d0: [], d1: []}
        for i in items:
            sides[getattr(i, "to", None) or (d0 if i.w >= 100 else nearer(i.box))].append(i)
        both = self._walls(ax) if style == "auto" else ()
        room = (view.body[2 if hor else 3] - view.body[0 if hor else 1]) * 1.1 + 14
        base_max = max(3, round((6 if hor else 5) * self.density))
        for sd, its in sides.items():
            if not its:
                continue
            if style == "auto":                          # a pitch stands in line with others and needs no lane of its own
                rows = [i for i in self._pitches(its, o, both) if not i.base]
                split = max(sum(i.v > o for i in rows), sum(i.v < o for i in rows))
            else:
                split = max(sum(i.v > o for i in its), sum(i.v < o for i in its))
            if style == "ordinate" or (style == "auto" and split > base_max):
                cap = max(4, min(18, int(room * self.density / (h * 1.45))) - 1)
                its.sort(key=lambda i: -i.w)
                for i in its[cap:]:
                    self.model_defined.append((AX[ax], i.v, i.what))
                view.ordinate(sd, o * sg, ostart(sd), 0.0, AX[ax])
                for i in its[:cap]:
                    want(abs(i.v - o), i.what)
                    view.ordinate(sd, i.v * sg, self._start(v, i.box, hor, sd), i.v - o, AX[ax])
            else:
                if style == "baseline" and split > 9:
                    its.sort(key=lambda i: -i.w)
                    for i in its[9:]:
                        self.model_defined.append((AX[ax], i.v, i.what))
                    its = its[:9]
                for i in self._pitches(its, o, both) if style == "auto" else its:
                    if i.base:                           # from its neighbour in the same pattern, or from the other side of the same rib
                        want(abs(i.v - i.base.v), "pitch" if i.groups & i.base.groups else "thickness")
                        view.dim(sd, i.base.v * sg, i.v * sg, self._start(v, i.base.box, hor, sd), self._start(v, i.box, hor, sd), abs(i.v - i.base.v),
                                 axis=AX[ax], each=i.steps)
                        continue
                    want(abs(i.v - o), i.what)
                    view.dim(sd, o * sg, i.v * sg, ostart(sd), self._start(v, i.box, hor, sd), abs(i.v - o), axis=AX[ax],
                             origin=-1, ref=i.what == "tangent")
        lo, hi = F.box[ax], F.box[ax + 3]
        if "#" not in v and lo < o - 1e-3 and hi > o + 1e-3 and not (self.p.turned and ax) and not any(i.what == "tangent" for i in items) and \
                (ax not in self.overall or self.overall[ax][1] and len(items) > self.overall[ax][2]):
            # Keep it clear of ordinate labels: their column would sit on its extension lines.
            sd = d1 if view.ords[d0] and not view.ords[d1] else d0
            e = 0.0 if self.p.turned else edge[sd]
            self.overall[ax] = (v, (sd, lo * sg, hi * sg, e, e, hi - lo), len(items))


# --------------------------------------------------------------- the sheet
def iso_picture(shape, color, frame, px_target=900):
    """Shaded raster behind the pictorial view, in model units."""
    m = raster.mesh(shape)
    if not len(m[0]):
        return None
    P = [m[0] @ k for k in map(raster.np.array, (frame[1], frame[2]))]
    px = max(p.max() - p.min() for p in P) / px_target
    ID, S, lo, _ = raster.render([m], frame, px)
    return raster.shade_png(ID, S, [color]), lo[0], lo[1], ID.shape[1] * px, ID.shape[0] * px


class TiltDims(Dims):
    """Dimensions of an auxiliary view. What the principal views say already is left out."""

    def approved(self):
        return ()                                        # its axes are not those of the part, so no feature here has a name

    def loc(self, ax, v, pref, box, what, weight, group=None, given=False, faces=0):
        T = self.p
        if ax == 2 or ax == T.pi and what in ("face", "extent") and any(abs(v - q) < 0.02 for q in T.known):
            return
        super().loc(ax, v, pref, box, what, weight, group, given, faces)

    def given(self, ax):
        T = self.p
        return ax == T.pi and all(any(abs(v - q) < 0.02 for q in T.known) for v in (T.F.box[ax], T.F.box[ax + 3]))


class PartSheet:
    def __init__(self, part, opts, threads=None, up="z", fits=None, near=None):
        self.part, self.opts, self.scales = part, opts, usable_scales(opts.standard)
        self.plan = p = PartPlan(part, opts, threads, up, fits, near)
        self.dashed = True                               # may views show hidden lines?
        self.first = None                                # the views as planned at first, when others were added to show what they hide
        sh = p.shape
        plain = [v for v in p.views if v not in p.sections]
        jobs = [hlr_task(t.shape, FRAMES["front"], False) for t in p.tilts] + [hlr_task(sh, FRAMES[v]) for v in plain] + ([hlr_task(sh, FRAMES[p.picture], False)] if opts.isometric else [])
        res = run_many(jobs, 60) if jobs else []
        for t in p.tilts:
            t.proj, t.known = t.crop(res.pop(0)), [q * (t.r if t.pi == 0 else t.u)[t.p] for q in (p.F.box[t.p], p.F.box[t.p + 3])]
        self.proj = dict(zip(plain, res))
        for v, (ax, at) in list(p.sections.items()):
            try:
                self.proj[v] = section(part.id, sh, ax, at, FRAMES[v])
            except RuntimeError:                         # an uncuttable body still deserves its plain view
                del p.sections[v]
                self.proj[v] = run_many([hlr_task(sh, FRAMES[v])], 60)[0]
        for r in list(p.removed):
            try:
                r["proj"] = section(part.id, sh, 0, r["at"], FRAMES[base(r["view"])])
            except RuntimeError:
                p.removed.remove(r)
        if not p.over.get("views"):
            self._reveal()
            if not p.turned and not p.tilts:
                self._spare()
        self._complete()
        self.iso = res[-1] if opts.isometric else None
        self.pic = iso_picture(sh, part.color, FRAMES[p.picture]) if opts.isometric and opts.shaded_iso else None

    def _reveal(self):
        """A hole that no planned view shows gets the view from the other side, if that one shows it."""
        p = self.plan
        d = Dims(p, {v: SimpleNamespace(proj=q, show_hidden=False) for v, q in self.proj.items()}, {})
        lost = [h for h in p.F.holes if not d.hole_view(h) and not d.cut_view(h)]
        both = lambda h, g: h is not g and g.ax == h.ax and abs(g.d - h.d) < 5e-3 and abs(g.depth - h.depth) < 5e-3 and math.dist(g.c, h.c) < 0.02
        lost = [h for h in lost if not any(both(h, g) and d.hole_view(g) for g in p.F.holes)]            # "EACH END" covers it
        more = [v for v in DIRS if v not in p.views and any(DIRS[v][0] == h.ax for h in lost)]
        for v, q in zip(more, run_many([hlr_task(p.shape, FRAMES[v]) for v in more], 60) if more else []):
            d.views[v] = SimpleNamespace(proj=q, show_hidden=False)
            if any(d.hole_view(h) for h in lost if h.ax == DIRS[v][0]):
                p.views.append(v)
                self.proj[v] = q
            else:
                del d.views[v]
        p.views.sort(key=("front", "top", "bottom", "right", "left", "back").index)

    def _spare(self):
        """A plain view that a section from the other side makes superfluous, such as an elevation of a flange with one cross hole.
        The section has to show every hole of that direction as a circle and every edge that would be dimensioned there."""
        p, F = self.plan, self.plan.F
        for w in [v for v in p.views if v != "front" and v not in p.sections]:
            ax = DIRS[w][0]
            s = next((v for v in p.sections if v != "front" and v in p.views and DIRS[v][0] == ax), None)
            if not s or any(q.ax == ax for q in F.slots + F.bosses + F.cyclic + F.rounds) or any(a == ax for a, _ in F.angled) or \
                    any(c[0] == ax for c in F.chamfers):
                continue
            now, d = (Dims(p, {v: SimpleNamespace(proj=self.proj[v], show_hidden=False) for v in vs}, {}) for vs in (p.views, [v for v in p.views if v != w]))
            shows = lambda D, f: any(ip and D.seen(v, ip[0], f.off * ip[1], f.box) == 2 for v in D.views for ip in [D.in_plane(v, f.ax)])
            if all(h.thru and not (h.cbore or h.csk or h.thread) and d.hole_view(h) == s for h in F.holes if h.ax == ax) and \
                    all(shows(d, f) or not shows(now, f) for f in F.faces if f.kind == "plane" and f.ax >= 0 and f.ax != ax):
                p.views.remove(w)
                del self.proj[w]
        p.seen = {}, {}

    def _state(self, new=None):
        """What this sheet shows: (views, sections, projections). With `new`, take over that choice."""
        p = self.plan
        if new:
            (p.views, p.sections, self.proj), p.seen = (list(new[0]), dict(new[1]), dict(new[2])), ({}, {})
        return list(p.views), dict(p.sections), dict(self.proj)

    def _trial(self):
        """The dimensions with the views of now, on no sheet in particular. A shape that only hidden lines show counts as not shown."""
        self.dashed = False
        try:
            return self.make_views(1.0, 2.5, 1.0, 1000)[1]
        finally:
            self.dashed = True

    def _complete(self):
        """Shapes that no planned view shows would be left to the CAD model. They get the fewest further views that show them: views
        from the other sides, or one cut that stands free on the sheet, through walls and pockets that nothing shows from the outside.
        Views that the person has chosen stay as they are, only the cut may be added. `build` goes back to the first plan when the sheet
        gets no better."""
        p, o = self.plan, self.opts
        first, was = self._state(), self._trial()
        lost, shapes = was.lost(), was.unseen()
        if not lost and not shapes:
            return
        spare = [v for v in DIRS if v not in p.views and not p.over.get("views")]
        proj = dict(zip(spare, run_many([hlr_task(p.shape, FRAMES[v]) for v in spare], 60))) if spare else {}
        cuts = self._cuts(lost, shapes) if o.sections and "section" not in p.over else {}
        proj |= {v: q for v, (q, _) in cuts.items()}
        look = Dims(p, {v: SimpleNamespace(proj=q, show_hidden=False) for v, q in proj.items()}, {})
        shows = {v: {("at", n) for n, q in enumerate(lost) if self._shows(look, v, *q)} |
                    {("shape", n) for n, q in enumerate(shapes) if DIRS[v][0] == q[0] and look.profile(v, q)} for v in proj}
        # A cut needs a view that sees its plane edge-on, for the cutting line. One cut at most: two more would be hard to follow.
        fits = lambda c: sum("#" in v for v in c) < 2 and all(any(DIRS[w][0] != DIRS[v][0] for w in [*p.views, *c] if "#" not in w) for v in c if "#" in v)
        sets = {c: len(set().union(*(shows[v] for v in c))) for n in range(5) for c in combinations(proj, n) if fits(c)}
        most = max(sets.values())
        size = min(len(c) for c, n in sets.items() if n == most)
        tried = []
        for c in sorted((c for c, n in sets.items() if n == most and len(c) == size), key=lambda c: -sum(len(shows[v]) for v in c))[:8] if size else ():
            self._state(first)                           # equally many views: the ones that leave least to the model, rather a view than a cut
            self._add({v: proj[v] for v in c}, {v: cuts[v][1] for v in c if v in cuts})
            tried.append(((*self._rank(self._trial()), any("#" in v for v in c)), c, self._state()))
        self._state(first)
        if not tried or min(tried, key=lambda q: q[0])[0][:2] >= self._rank(was):
            return
        _, more, (views, at, shown) = min(tried, key=lambda q: q[0])
        name = lambda v: f"{base(v)}#{len(p.removed)}" if "#" in v else v          # the name of a cut does not tell how many were tried
        self._state((views, {name(v): q for v, q in at.items()}, {name(v): q for v, q in shown.items()}))
        for v in map(name, more):
            self._merge(v)
        self.first = first, self._rank(was)

    def _merge(self, v):
        """Fewer views when that loses nothing. A planned view goes when the added view `v` from the other side says all that it said,
        and it becomes the section itself when `v` is a cut that looks the same way."""
        p = self.plan
        asked = {q["view"] for q in (p.over.get("details") or []) + self._flags()} | {"front", *(p.over.get("views") or [])}
        views, at, shown = full = self._state()
        w = next((w for w in views if w != v and w not in at and w not in asked and (w == base(v) if "#" in v else DIRS[w][0] == DIRS[v][0])), None)
        if not w:
            return
        now = self._trial()
        if "#" in v:
            self._state((views, {w if q == v else q: k for q, k in at.items()}, {q: k for q, k in shown.items() if q != v} | {w: shown[v]}))
        else:
            self._state(([q for q in views if q != w], at, {q: k for q, k in shown.items() if q != w}))
        less = self._trial()
        if set(now.required) - set(less.required) or self._rank(less) > self._rank(now):
            self._state(full)

    @staticmethod
    def _rank(d):
        """What a set of views leaves out: shapes that no view shows, then sizes and notes without a place."""
        return len(d.hidden) + len(d.unseen()), len(d.model_defined) + len(d.buried) + len(d.unplaced)

    @staticmethod
    def _shows(d, v, ax, val, src):
        """Does view v show an edge or a centre at this location?"""
        ip = d.in_plane(v, ax)
        return bool(ip) and any(s.what in CENTRES and s.pref in (v, DIRS[v][0]) or d.seen(v, ip[0], val * ip[1], s.box) == 2 for s in src)

    def _add(self, proj, cuts):
        views, at, now = self._state()
        views = sorted([*views, *(v for v in proj if "#" not in v)], key=("front", "top", "bottom", "right", "left", "back").index)
        self._state((views, at | cuts, now | proj))

    def _cuts(self, lost, shapes):
        """Cuts worth trying: {name: (projection, (axis, position))}. Across each axis the planes that meet most of the hidden shapes."""
        p, meets, best = self.plan, defaultdict(list), []
        for ax, lo, hi, *_ in shapes:
            meets[ax].append((lo, hi, 3))                # a profile is shown square on by this cut only
        for ax, _, src in lost:
            for k in others(ax):
                meets[k].append((src[0].box[k], src[0].box[k + 3], 1))
        for k, spans in meets.items():
            ends = sorted({r3(q) for lo, hi, _ in spans for q in (lo, hi)})
            planes = {}                                  # the shapes that a plane meets: the middle of the widest gap where it does
            for a, b in zip(ends, ends[1:]):
                met = frozenset(n for n, (lo, hi, _) in enumerate(spans) if lo < (a + b) / 2 < hi)
                if met and b - a > max(0.02, planes.get(met, (0, 0))[0]):
                    planes[met] = b - a, r3((a + b) / 2)
            best += [(sum(spans[n][2] for n in met), k, at) for met, (_, at) in planes.items() if not any(met < q for q in planes)
                     and not any(ax == k and abs(at - q) < 0.02 for ax, q in p.sections.values())]
        best = sorted(best, key=lambda q: (-q[0], q[1:]))[:6]
        views = {0: "right", 1: "top", 2: "front"}
        cut = lambda some: sections(self.part.id, p.shape, [(k, at, FRAMES[views[k]]) for _, k, at in some])
        try:
            shown = cut(best)
        except RuntimeError:                             # one of these planes cannot be cut: find out which, and do without it
            shown = []
            for q in best:
                try:
                    shown += cut([q])
                except RuntimeError:
                    shown.append(None)
        return {f"{views[k]}#{len(p.removed) + n}": (q, (k, at)) for n, (q, (_, k, at)) in enumerate(zip(shown, best)) if q}

    def _hidden(self, v):
        m = self.opts.hidden_lines
        if v in self.plan.sections or m == "none" or not self.dashed:
            return False
        return m == "show" or (not self.plan.sections and len(self.proj[v].hidden) <= 60)

    def make_views(self, scale, h, density, max_rows):
        o, p = self.opts, self.plan
        letters = p.letters()
        # A section that is the only view shows the axis of a turned part: no other view could carry its cutting line, and none is needed.
        beside = lambda v, ax: any(w != v and abs(FRAMES[w][0][ax]) < .5 for w in p.views)
        names = {v: next(letters) for v, (ax, _) in p.sections.items() if beside(v, ax)}
        label = lambda v: f"SECTION {names[v]}-{names[v]}" if v in names else "REAR VIEW" if v == "back" else ""
        views = {v: View(v, self.proj[v], scale, o, h, label(v), hidden=self._hidden(v), smooth=o.tangent_edges) for v in p.views}
        free = {v: View(f"section {names[v]}", self.proj[v], scale, o, h, label(v), smooth=o.tangent_edges) for v in p.sections if "#" in v}
        for v, (ax, at) in p.sections.items():
            for w in sorted(p.views, key=lambda w: w in p.sections) if v in names else ():         # an uncut view if there is one
                if w == v:
                    continue
                _, r, u = FRAMES[w]
                sight = -DIRS[v][1]                      # sight direction along the model axis
                if abs(r[ax]) > .5 or abs(u[ax]) > .5:
                    hor = abs(r[ax]) > .5
                    k = r[ax] if hor else u[ax]
                    views[w].cut_line(hor, at * k, names[v], int(sight * k))
                    if v in free:
                        free[v].near = (w, (at * k, 0) if hor else (0, at * k), False)
                    break
        cuts, cut_letter = {}, {}
        for r in p.removed:
            L = cut_letter[r["view"]] = next(letters)
            cuts[r["view"]] = View(f"section {L}", r["proj"], scale, o, h, f"SECTION {L}-{L}")
        d = Dims(p, {**views, **free}, cuts, density, max_rows)
        slopes = []
        for t in p.tilts:
            L, v = next(letters), d.parent(t)
            spots = [t.corner(t.F.box[t.qi] + k * t.F.size[t.qi], t.z) for k in (.5, .42, .58, .34, .66, .26, .74, .18, .82, .1, .9, .03, .97)]
            V = View(f"view {L}", t.proj, scale, o, h, f"VIEW {L}")
            V.near = (v, d.pt(v, spots[0]), d.pt(v, t.n))
            slopes.append((t, V, TiltDims(t, {"front": V}, {}, density, max_rows), (v, [d.pt(v, P) for P in spots], d.pt(v, t.n), L)))
        d.build()
        for t, V, e, (v, *arrow) in slopes:
            views[v].sight(*arrow)
            e.build()
            own = lambda a: f"{V.name[-1]}{a}" if a in AXN else a                    # x and y of this view are not those of the part
            d.required.update({(own(a), q): w for (a, q), w in e.required.items()})
            d.model_defined += [(own(a) if a in AXN else a, q, w) for a, q, w in e.model_defined if a != "z"]
            d.notes += e.notes
            d.unplaced += e.unplaced
            d.buried += e.buried
        if o.datums:
            self._datum_marks(views, d)
        for r in p.removed:
            self._cross_section(views, r, cuts[r["view"]], cut_letter[r["view"]], d)
        extra = []
        for q in (p.over.get("details") or []):          # details asked for by an agent
            d.details.append(dict(view=q["view"], c=tuple(q["at"]), r=float(q["radius"]), scale=q.get("scale"), calls=[]))
        for q in d.details[:4]:
            src = cuts.get(q["view"]) or d.views.get(q["view"])
            if src is None:
                continue
            want = parse_scale(q["scale"]) if q.get("scale") else None
            ks = want or next((s for s in self.scales if s > scale * 1.4 and 2 * q["r"] * s <= (52 if h < 3 else 70)), None)
            if not ks:
                continue
            L = next(letters)
            src.detail_mark(q["c"], q["r"], L)
            V = View(f"detail {L}", clip_circle(src.proj, q["c"], q["r"]), ks, o, h, f"DETAIL {L}\nSCALE {scale_text(ks)}")
            V.prims.append(Arc(*V.P(q["c"]), q["r"] * ks, layer="DIM"))
            V.enlarge(src, q["c"], q["r"])
            c, r = V.P(q["c"]), q["r"] * ks
            V.body = (c[0] - r, c[1] - r, c[0] + r, c[1] + r)
            if q["view"] in views:
                V.near = (q["view"], q["c"], False)
            for tg, lines in q["calls"]:
                V.callout(tg, lines, q.get("covers", ()))
            V.finish()
            extra.append(V)
        for i, q in enumerate(self._flags(), 1):
            V = cuts.get(q["view"]) or d.views.get(q["view"])
            if V is None:
                raise ValueError(f"plan.notes: this sheet has no view {q['view']!r}. It has {', '.join([*d.views, *cuts])}")
            V.callout([(tuple(q["at"]), 0)], [str(i)], kind="flag")
        extra = [V.finish() for _, V, *_ in slopes] + [c.finish() for c in [*free.values(), *cuts.values()]] + extra
        for _, V, *_ in slopes:
            for q in V.dims_out:
                q["axis"] = V.name[-1] + q["axis"] if q["axis"] in AXN else q["axis"]
        for v in views.values():
            v.finish()
        for v in list(views.values()) + extra:           # callouts that found no room are given in the notes
            keep = [t for t in v.dropped if t.startswith(("datum ", "hole tag ", "balloon ", "flag note ", "│", "√"))]
            d.unplaced += [t for t in v.dropped if t not in keep]
            v.dropped = keep
        return views, d, extra

    def _cross_section(self, views, r, V, letter, d):
        """Cut across a shaft, placed freely. Heights are given from the far side of the shaft, as they are measured."""
        v, k = r["view"], FRAMES["front"][1][0]
        views["front"].cut_line(True, r["at"] * k, letter, -DIRS[base(v)][1])
        body = V.proj.bounds()
        V.center_mark((0, 0), max(abs(q) for q in body))
        R = self.plan.radius_at(r["lo"] - 1e-2) or self.plan.radius_at(r["hi"] + 1e-2) or max(abs(q) for q in body)
        V.near = ("front", (r["at"] * k, 0.0), True)
        by = defaultdict(set)
        for f in [f for kind, f in r["items"] if kind == "slot" and f.dir == 0]:       # width of a keyway, across its mouth
            i, sg = d.in_plane(v, f.ax)
            j, sw = d.in_plane(v, 3 - f.ax)
            side = (("left", "right"), ("bottom", "top"))[i][f.entry * sg > 0]
            e = math.sqrt(max(R * R - f.w * f.w / 4, 0)) * f.entry * sg
            V.dim(side, f.c[1] * sw - f.w / 2, f.c[1] * sw + f.w / 2, e, e, f.w, suffix=d.tol.size("slot", f.ax, f.w), axis="slot")
        for kind, f in r["items"]:
            if kind == "flat":
                by[f.ax].add((r3(f.off), f.off * f.n[f.ax] > 0))
            elif kind == "slot":
                by[f.ax].add((r3(f.lo if f.entry > 0 else f.hi), True))
        for ax, offs in by.items():
            i, sg = d.in_plane(v, ax)
            vals, done = {q for q, _ in offs}, set()
            for q, outer in sorted(offs):
                if q in done:
                    continue
                # Opposite faces: one size across. A single flat: from the far side of the shaft. A pocket wall: from the axis.
                a = -q if -q in vals and q else (-math.copysign(R, q) if outer else 0.0)
                done |= {q, -q} if -q in vals else {q}
                p0, p1 = sorted((a * sg, q * sg))
                V.dim("bottom" if i == 0 else "left", p0, p1, 0, 0, abs(q - a), axis=AX[ax])

    def _datum_marks(self, views, d):
        F = self.plan.F
        big = max(F.size)
        for L, (ax, at, pos) in self.plan.datum_face.items():
            best = None
            for v in views:
                fr = FRAMES[v]
                i = 0 if abs(fr[1][ax]) > .5 else 1 if abs(fr[2][ax]) > .5 else None
                fs = [f for f in F.planes(ax) if abs(f.off - at) < 5e-3 and (f.n[ax] > 0) == pos]
                if i is None or not fs:
                    continue
                f = max(fs, key=lambda f: f.area)
                a, b = project(f.box[:3], fr), project(f.box[3:], fr)
                n = (fr[1][ax] * (1 if pos else -1), 0) if i == 0 else (0, fr[2][ax] * (1 if pos else -1))
                seg = ((a[0], a[1]), (a[0], b[1])) if i == 0 else ((a[0], a[1]), (b[0], a[1]))
                sc = math.dist(*seg) + (0.3 * big if v == "front" else 0) - 0.4 * big * len(views[v].datum_req)
                if best is None or sc > best[0]:
                    best = (sc, v, seg, n)
            if best:
                views[best[1]].datum(L, *best[2], best[3])
        for L, (dia, ax, c) in d.round_datums.items():   # no note on the sheet carries this letter: put it on the outline
            best = (0, None, [])
            for v in views:
                if DIRS[v][0] != ax:
                    continue
                C, pts = d.pt(v, d.at(ax, c, 0)), []
                for t in range(0, 360, 15):
                    n = (math.cos(math.radians(t)), math.sin(math.radians(t)))
                    P = (C[0] + n[0] * dia / 2, C[1] + n[1] * dia / 2)
                    if d.on_edge(v, P):
                        pts.append((P, n))
                best = max(best, (len(pts), v, pts), key=lambda q: q[0])
            if best[0]:
                views[best[1]].datum_round(L, best[2])
            elif not d.datum_on_wall(L, dia, ax, c) and (ax, r3(c[0]), r3(c[1])) in d.rows:
                d.rows[(ax, r3(c[0]), r3(c[1]))][3] += f", DATUM {L}"
                views["front"].datums.append(L)

    def _limited(self, d):
        F, total = self.plan.F, sum(f.area for f in self.plan.F.faces) or 1
        shown = {k for t in self.plan.tilts for k in t.cyls}                           # an auxiliary view shows these in true size
        return F.freeform - sum(f.area for f in F.faces if id(f) in shown) / total > 0.12 or bool(d.model_defined)

    def _flags(self):
        """Notes that belong to one place on the part. Their number stands in a triangle, in the list and at the leader."""
        return [q for q in self.plan.over.get("notes") or [] if isinstance(q, dict)]

    def _notes(self, d):
        o, n = self.opts, [q["text"].upper() for q in self._flags()]
        if self._limited(d):
            n.append("LIMITED-DIMENSION DRAWING: GEOMETRY NOT DIMENSIONED HERE IS DEFINED BY THE CAD MODEL")
        n += d.notes
        if d.buried:
            n.append("HIDDEN IN ALL VIEWS: " + "; ".join(d.buried[:6]))
        if d.unplaced:
            n.append("ALSO: " + "; ".join(d.unplaced[:6]))
        if self.plan.threads_inferred:
            n.append("THREADS INFERRED FROM MATING FASTENERS. CONFIRM BEFORE RELEASE")
        if o.coating and (self.part.finish or o.default_finish):
            n.append(f"ALL DIMENSIONS APPLY {o.coating.upper()} COATING")
        return n + [t.upper() for t in (self.plan.over.get("notes") or []) if isinstance(t, str)] + [t.upper() for t in o.notes]

    def attempt(self, size, scale, sheet_no, sheets, density=1.0, strict=True):
        o, part = self.opts, self.part
        h = text_height(size)
        views, d, extra = self.make_views(scale, h, density, self._max_rows(size, h))
        sh = new_sheet(size, part.number, part.name, scale, o)
        tb = title_block(sh, o, dict(title=part.name, number=part.number, material=part.material, finish=part.finish or o.default_finish,
                                     mass=mass_text(part.volume, part.material, o.units), sheet_no=sheet_no, sheets=sheets, kind="part",
                                     toleranced=bool(self.plan.tolerances)))
        fixed = [tb] + ([revision_block(sh, o)] if o.revision_block else [])
        x0, y0, x1, y1 = sh.frame
        area = (x0 + 4, y0 + 4, x1 - 4, y1 - 4)
        front = views["front"]
        notes, flags = self._notes(d), len(self._flags())
        nw = min(130, (x1 - x0) * 0.42)
        _, w_n, h_n = measure_notes(notes, h * 0.9, nw, flags) if notes else (0, 0, 0)
        tabs = [self._table_size(t, h, area) for t in d.tables]
        best, self.why = None, ""
        for stack in ((False, True) if "back" in views else (False,)):
            g = arrange(front, {k: v for k, v in views.items() if k != "front"}, o.projection == "third", stack)
            gw, gh = g[2] - g[0], g[3] - g[1]
            self.why += f" views need {gw:.0f} x {gh:.0f} mm"
            if gw <= area[2] - area[0] and gh <= area[3] - area[1]:
                best = self._place(g, area, fixed, views, extra, (notes, w_n, h_n), tabs, h, scale, strict)
                if best:
                    break
        if best is None:
            return None
        _, gx, gy, spots, iso = best
        for v in views.values():
            translate(v, v.origin[0] + gx, v.origin[1] + gy)
            commit(sh, v)
        spots = iter(spots)
        if notes:
            q = next(spots)
            notes_block(sh, q[0], q[1] + h_n, notes, h * 0.9, nw, flags)
        for t in tabs:
            q = next(spots)
            self._draw_table(sh, t, q, h)
        for V in extra:
            q = next(spots)
            translate(V, q[0] - V.bbox[0], q[1] - V.bbox[1])
            commit(sh, V)
        if iso:
            s, (ix, iy) = iso
            V = View("iso", self.iso, s, o, h, "" if s == scale else f"SCALE {scale_text(s)}", image=self.pic).finish()
            translate(V, ix - V.bbox[0], iy - V.bbox[1])
            commit(sh, V)
        elif self.iso:
            sh.issues.append("isometric view omitted: no room")
        sh.issues += d.missed
        sh.meta.update(kind="part", part=part.id, plan=self.plan.describe(), unplaced=d.unplaced, buried=d.buried,
                       unseen=[dict(axis=AX[ax], at=r3((lo + hi) / 2)) for ax, lo, hi, *_ in d.unseen()],
                       required=[(a, v, w) for (a, v), w in d.required.items()], limited=self._limited(d),
                       no_size=[dict(what=w, axis=a, at=r3(v)) if a in AXN else dict(what=w, size=f"{a} {v:g}") if v is not None else
                                dict(what=w, text=a) if w == "note" else dict(what=w) for a, v, w in d.model_defined],
                       notes=notes, density=density, tolerances=d.tol.report(), exact={k: sorted(v) for k, v in d.tol.exact.items()},
                       held={k: sorted(v) for k, v in d.tol.held.items()},
                       features=feature_list(self.plan.F, sh.dims, self.plan.describe(), self.plan.near, group_holes(self.plan.F.holes)),
                       lanes=max([n for v in views.values() for n in v.lanes_used.values()] + [0]))
        return sh

    def _place(self, g, area, fixed, views, extra, notes, tabs, h, scale, strict):
        """Try the view group in several places and find room for notes, tables, details and the picture around it."""
        o, best = self.opts, None
        gw, gh = g[2] - g[0], g[3] - g[1]
        notes, w_n, h_n = notes
        x0, y0, x1, y1 = area[0] - 4, area[1] - 4, area[2] + 4, area[3] + 4
        for ax, ay in ((.5, .5), (0, 1), (0, .5), (.25, .75), (0, 0), (.5, 1), (1, 1), (.25, 1), (0, .75), (.5, .75), (.5, 0), (1, .5)):
            gx = area[0] + ax * (area[2] - area[0] - gw) - g[0]
            gy = area[1] + ay * (area[3] - area[1] - gh) - g[1]
            boxes = [(v.placed[0] + gx, v.placed[1] + gy, v.placed[2] + gx, v.placed[3] + gy) for v in views.values()]
            taken = fixed + boxes
            if any(b[0] < f[2] + 3 and b[2] > f[0] - 3 and b[1] < f[3] + 3 and b[3] > f[1] - 3 for b in boxes for f in fixed):
                self.why += ", title block"
                continue
            spots, ok = [], True
            blocks = [("notes", w_n, h_n, (0, 1) if o.standard == "ASME" else (0, 0))] if notes else []
            blocks += [("table", t["w"], t["h"], (1, .8)) for t in tabs]
            blocks += [("detail", V.bbox[2] - V.bbox[0], V.bbox[3] - V.bbox[1], self._beside(V, views, gx, gy) or (.9, .5)) for V in extra]
            for _, w, hh, pref in blocks:
                q = free_spot(w, hh, area, taken, pref)
                if q is None:
                    ok = False
                    self.why += f", {_}"
                    break
                spots.append(q)
                taken.append((q[0], q[1], q[0] + w, q[1] + hh))
            if not ok:
                continue
            iso = None
            if self.iso:
                b = self.iso.bounds()
                bw, bh = b[2] - b[0], b[3] - b[1]
                for s in [s for s in self.scales if s <= scale * 1.01]:
                    if max(bw, bh) * s < 22 and s < scale * 0.99:
                        break
                    if bw * s > 0.33 * (x1 - x0) or bh * s > 0.36 * (y1 - y0):
                        continue
                    q = free_spot(bw * s, bh * s + (0 if s == scale else h * 1.3 + 4), area, taken, (1, 1))
                    if q:
                        iso = (s, q)
                        break
                if iso is None and strict:
                    self.why += ", iso"
                    continue
            score = (iso[0] / scale * 2 if iso else 0) - abs(ax - .3) * 0.4 - abs(ay - .6) * 0.4
            for V, q in zip(extra, spots[len(spots) - len(extra):]):         # a cross-section or detail far from its place is hard to read
                want = self._beside(V, views, gx, gy)
                score -= min(1.5, min(abs(q[0] - t[0]) + abs(q[1] - t[1]) for t in want) / 60) if want else 0
            if best is None or score > best[0]:
                rest = [t for t in taken if t not in boxes] + ([(*iso[1], iso[1][0] + bw * iso[0], iso[1][1] + bh * iso[0])] if iso else [])
                dx, dy = centre(boxes, area, rest)
                if notes:                                # their corner may be free now
                    own = (*spots[0], spots[0][0] + w_n, spots[0][1] + h_n)
                    now = [t for t in rest if t != own] + [(b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) for b in boxes]
                    spots = [free_spot(w_n, h_n, area, now, blocks[0][3]) or spots[0]] + spots[1:]
                for i, V in enumerate(extra, len(spots) - len(extra)):       # the views have moved: follow them
                    w, hh = V.bbox[2] - V.bbox[0], V.bbox[3] - V.bbox[1]
                    size = [(w_n, h_n)] * bool(notes) + [(t["w"], t["h"]) for t in tabs] + [(e.bbox[2] - e.bbox[0], e.bbox[3] - e.bbox[1]) for e in extra]
                    now = fixed + [(b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) for b in boxes] + \
                        [(q[0], q[1], q[0] + size[j][0], q[1] + size[j][1]) for j, q in enumerate(spots) if j != i] + \
                        ([(*iso[1], iso[1][0] + bw * iso[0], iso[1][1] + bh * iso[0] + (0 if iso[0] == scale else h * 1.3 + 4))] if iso else [])
                    want = self._beside(V, views, gx + dx, gy + dy)
                    spots[i] = want and free_spot(w, hh, area, now, want) or spots[i]
                best = (score, gx + dx, gy + dy, spots, iso)
        return best

    @staticmethod
    def _beside(V, views, gx, gy):
        """Where a free view should stand: a cross-section in line with its cutting plane, a detail next to the place it enlarges."""
        if not V.near:
            return None
        src, p, plane = V.near
        S = views[src]
        x, y = S.origin[0] + gx + p[0] * S.s, S.origin[1] + gy + p[1] * S.s
        w, h = V.bbox[2] - V.bbox[0], V.bbox[3] - V.bbox[1]
        if isinstance(plane, tuple):                     # auxiliary view: out along the line of sight
            n = math.hypot(*plane) or 1
            return [(x + plane[0] / n * k - w / 2, y + plane[1] / n * k - h / 2) for k in (max(w, h) / 2 + q for q in (30, 60, 90))]
        if plane:
            return [(x + V.bbox[0], S.placed[1] + gy - GAP - h), (x + V.bbox[0], S.placed[3] + gy + GAP)]
        return [(x - w / 2, y - h / 2)]

    @staticmethod
    def _max_rows(size, h):
        """Rows of a hole table that fit beside the views, on two fifths of the sheet."""
        W, H = SHEETS[size]
        return max(6, int((H - 106) / (h * 1.45)) - 1) * max(1, int(0.4 * W / (h * 20)))

    def _table_size(self, t, h, area):
        from .canvas import text_width
        hh, rows = h * 0.85, t["rows"]
        w = [max([text_width(r[i], hh) for r in rows] + [text_width(n, hh)]) + 3 for i, n in enumerate(("TAG", "X", "Y", "SIZE"))]
        rh = hh * 1.7
        per = max(6, int((area[3] - area[1] - 70) / rh) - 1)
        cols = math.ceil(len(rows) / per)
        return dict(t, widths=w, rh=rh, hh=hh, per=per, cols=cols, w=max(cols * sum(w) + 4 * (cols - 1), text_width(t["title"], hh)),
                    h=(min(per, len(rows)) + 1) * rh + hh * 1.8)

    def _draw_table(self, sh, t, q, h):
        with sh.item("holes", "block"):
            sh.add(Text(q[0], q[1] + t["h"] - t["hh"], t["title"], t["hh"], role="note"))
            x, top = q[0], q[1] + t["h"] - t["hh"] * 1.8
            cols = [(n, w, a) for (n, a), w in zip((("TAG", "middle"), ("X", "end"), ("Y", "end"), ("SIZE", "start")), t["widths"])]
            for i in range(t["cols"]):
                table(sh, x, top, cols, t["rows"][i * t["per"]:(i + 1) * t["per"]], t["hh"], t["rh"], name="hole table")
                x += sum(t["widths"]) + 4

    # -------------------------------------------------------- fit the sheet
    def build(self, sheet_no=1, sheets=1):
        """The sheet with all the views. Added views stay only when they make it better: no new errors, and fewer shapes without a size."""
        from .qa import check_sheet
        if not self.first:
            return self._fit(sheet_no, sheets)
        rank = lambda sh: (sum(f["level"] == "error" for f in check_sheet(sh, self.opts)), len(sh.meta["no_size"]))
        (plan, (_, lost)), more, best = self.first, self._state(), None
        try:
            best = self._fit(sheet_no, sheets)
            if rank(best) < (1, 0) and len(best.meta["no_size"]) <= lost:
                return best
        except RuntimeError:                             # no sheet has room for them
            pass
        self._state(plan)
        sh = self._fit(sheet_no, sheets)
        if best and rank(best) < rank(sh):
            self._state(more)
            return best
        return sh

    def _fit(self, sheet_no, sheets):
        """Draw, check, and redraw until a sheet passes.

        Large scales come first. When even the smallest legible scale is too crowded, secondary locations are
        left to the CAD model (lower density) before the views are allowed to become too small to read.
        """
        from .qa import check_sheet
        o, S = self.opts, self.plan.F.size
        series = ANSI_SERIES if o.standard == "ASME" else ISO_SERIES
        sizes = series if o.sheet == "auto" else [o.sheet]
        over = self.plan.over.get("scale") or o.scale
        fixed = parse_scale(over) if over != "auto" else None
        best = None
        for size in sizes:
            W, H = SHEETS[size]
            col = S[1] + (S[2] if {"top", "bottom"} & set(self.plan.views) else 0)
            row = S[0] + (S[2] if {"left", "right"} & set(self.plan.views) else 0)
            top = next((s for s in (10, 20) if max(S) * s >= 40), 50)      # beyond 10:1 only for tiny parts
            fits = [s for s in self.scales if s <= top and S[0] * s <= W * 0.5 and S[1] * s <= H * 0.55 and
                    row * s <= W - 60 and col * s <= H - 50]
            legible = [s for s in fits if max(S) * s >= 0.11 * W] or fits[:3]
            comfy = min(1.0, 150 / max(S))               # a sheet that forces a much smaller scale is too small
            for density in (1.0, 0.65, 0.4, 0.25):
                for s in ([fixed] if fixed else legible[:7]):
                    sh = self.attempt(size, s, sheet_no, sheets, density)
                    if sh is None:
                        continue
                    bad = sum(f["level"] == "error" for f in check_sheet(sh, o))
                    rank = (bad, bool(sh.meta["no_size"]), -s)
                    if best is None or rank < best[0]:
                        best = (rank, sh)
                    if not bad:
                        break
                if best and best[0][0] == 0:
                    break
            if best and best[0][0] == 0 and (o.sheet != "auto" or size == sizes[-1] or best[1].scale >= comfy * 0.45 and density > 0.5):
                return best[1]
        if best:
            return best[1]
        for s in ([fixed] if fixed else []) + self.scales:
            for density in (0.4, 0.15):
                sh = self.attempt(sizes[-1], s, sheet_no, sheets, density, strict=False)
                if sh:
                    if fixed and s != fixed:
                        sh.issues.append(f"requested scale {over} does not fit this sheet")
                    return sh
        raise RuntimeError(f"{self.part.name} cannot be fitted on sheet {sizes[-1]}")
