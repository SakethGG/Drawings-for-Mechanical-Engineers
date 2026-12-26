"""General arrangement, exploded view with balloons, and the parts list."""
from __future__ import annotations

import math
import os
import re
from types import SimpleNamespace

import numpy as np

from . import raster
from .canvas import Line
from .explode import plan as explode_plan
from .features import analyse, others, turned_axis
from .interface import Interfaces, interface_dims
from .jobs import run_many
from .frame import bom_columns, measure_notes, new_sheet, notes_block, table, text_height, title_block, TB_W
from .layout import arrange, centre, commit, free_spot, translate
from .loader import bbox
from .projection import FRAMES, placed, project, shifted
from .scene import scene, section_scene
from .standards import density, parse_scale, usable_scales
from .view import View

HATCH = [(45, 3.0), (135, 3.0), (45, 1.8), (135, 1.8), (30, 2.4), (150, 2.4), (60, 2.4), (120, 2.4), (45, 4.2), (135, 4.2)]


MANY = 70                        # more loose bodies than this in one exploded view cannot be read
MARKED = 20                                      # up to so many items also get their number on the section
# Other sides to look from when an item stays hidden in the usual exploded view.
OTHER_SIDES = {"iso_below": "BELOW", "iso_left": "THE LEFT", "iso_back": "BEHIND", "iso_below_back": "BELOW AND BEHIND"}


def survey(shape, floor):
    """What the set needs to know about one part: mesh, holes, slots, bosses, turning axis, and whether it is a solid shaft."""
    out = SimpleNamespace(mesh=raster.mesh(shape, 0.001, 0.35, floor), holes=[], slots=[], bosses=[], planes=[], axis=None, solid=False)
    F = analyse(shape, bbox(shape))
    for m in F.bosses:
        m.topo = None                                    # shapes do not travel between processes
    out.holes, out.slots, out.bosses, out.axis = F.holes, F.slots, F.bosses, turned_axis(F)
    out.planes = [(tuple(f.n), tuple(f.box)) for f in sorted(F.faces, key=lambda f: -f.area) if f.kind == "plane" and f.ax >= 0]        # largest first
    if out.axis:
        ax, c = out.axis
        w = max(F.size[i] for i in range(3) if i != ax)
        bore = any(h.ax == ax and math.dist(h.c, c) < .01 and h.d > .25 * w for h in F.holes)
        out.solid = F.size[ax] > 1.2 * w and not bore
    return out


def _mesh_only(shape):
    return SimpleNamespace(mesh=raster.mesh(shape, 0.004, 0.5), holes=[], slots=[], bosses=[], planes=[], axis=None, solid=False)


def survey_all(asm):
    """{part id: survey}, in parallel. Odd geometry falls back to a mesh without features."""
    big = max(math.dist(b[:3], b[3:]) for b in (bbox(p.shape) for p in asm.parts))
    jobs = [(survey, (p.shape, big / 3000), _mesh_only, (p.shape,)) for p in asm.parts]
    return dict(zip((p.id for p in asm.parts), run_many(jobs, 90, os.cpu_count())))


class AsmSheets:
    def __init__(self, asm, opts, surveys=None):
        self.asm, self.opts = asm, opts
        self.up = opts.up_axis if opts.up_axis != "auto" else asm.up
        inst = asm.instances
        self.survey = surveys or survey_all(asm)
        world = [raster.move(self.survey[i.part.id].mesh[0], raster.matrix(i.trsf)) for i in inst]
        lo, hi = np.min([v.min(0) for v in world], 0), np.max([v.max(0) for v in world], 0)
        d, mid = hi - lo, (lo + hi) / 2
        if self.up == "z":
            # model Z is up; look along the shorter horizontal axis
            x, z = ((1, 0, 0), (0, -1, 0)) if d[0] >= d[1] * 0.98 else ((0, 1, 0), (1, 0, 0))
        else:
            x, z = ((1, 0, 0), (0, 0, 1)) if d[0] >= d[2] * 0.98 else ((0, 0, -1), (1, 0, 0))
        self.mid, self.cache, self.coarse = mid, {}, None
        self.rot = R = np.vstack([x, np.cross(z, x), z]).astype(float)
        self.shapes = [placed(i.shape, mid, x, z) for i in inst]
        self.mesh = [((v - mid) @ R.T, self.survey[i.part.id].mesh[1]) for v, i in zip(world, inst)]
        self.boxes = [(*v.min(0), *v.max(0)) for v, _ in self.mesh]
        self.box = self._exact_box()
        self.colors = [i.part.color for i in inst]
        # Instances with the same rotation share one hidden-line result.
        self.keys = [(i.part.id, tuple(np.round(raster.matrix(i.trsf)[:, :3].ravel(), 5))) for i in inst]

    def _exact_box(self):
        """Overall size to full precision: only the parts at the edges need the slow exact box."""
        B = np.array(self.boxes)
        box = [*B[:, :3].min(0), *B[:, 3:].max(0)]
        slack = 1.5 * max(0.05, 0.001 * float(np.linalg.norm(B[:, 3:] - B[:, :3], axis=1).max()))      # how far facets may lie inside
        who = [k for k in range(len(B)) if any(abs(B[k, i] - box[i]) < slack for i in range(6))]
        try:
            E = np.array(run_many([(bbox, (self.shapes[k], True), bbox, (self.shapes[k],)) for k in who], 20))
        except RuntimeError:
            return tuple(box)
        return (*E[:, :3].min(0), *E[:, 3:].max(0))

    def dims(self):
        return [self.box[i + 3] - self.box[i] for i in range(3)]

    # -------------------------------------------------------- arrangement
    def _cuttable(self, part):
        """Fasteners, pins, keys and solid shafts are drawn whole even when the plane passes through them."""
        if part.category in ("screw", "nut", "washer", "pin", "key", "rivet", "ring", "spring", "belt"):
            return False
        return not self.survey[part.id].solid

    def _rough(self):
        """Light meshes for planning: quick to intersect, good to about 2 % of a part."""
        if self.coarse is None:
            inst = self.asm.instances
            parts = {i.part.id: i.part.shape for i in inst}
            got = dict(zip(parts, run_many([(raster.mesh, (q, 0.02, 0.8)) for q in parts.values()], 60)))
            self.coarse = [((raster.move(got[i.part.id][0], raster.matrix(i.trsf)) - self.mid) @ self.rot.T, got[i.part.id][1]) for i in inst]
        return self.coarse

    def _plane(self):
        """Depth of the main section: through the middle of the most distinct parts. None when no plane explains
        much, or when the parts in front of it would leave a gap in the outline."""
        inst, B = self.asm.instances, np.array(self.boxes)
        mid, t = (B[:, 2] + B[:, 5]) / 2, B[:, 5] - B[:, 2]
        cands = []
        for v in {0.0, *(round(m, 2) for m in mid)}:
            cut = {(i.part.id, abs(m - v) < 0.02) for i, m, k in
                   zip(inst, mid, (B[:, 2] + 0.02 * t < v) & (v < B[:, 5] - 0.02 * t)) if k}
            if len({p for p, _ in cut}) >= 0.35 * len(self.asm.parts):
                cands.append((sum(2.0 if m else 1.0 for _, m in cut), -abs(v), v))
        V, T, base = [], [], 0
        for a, b in self._rough():
            V.append(a), T.append(b + base)
            base += len(a)
        V, T = np.vstack(V), np.vstack(T)
        near = V[T][:, :, 2].min(1)
        S = self.dims()
        px, lo = max(S[:2]) / 240, V[:, :2].min(0)
        W, H = (int(x / px) + 3 for x in S[:2])
        outline = lambda tri: np.isfinite(raster.depth(V, tri, FRAMES["front"], lo, px, W, H)[0]).sum()
        full = outline(T)
        return next((v for _, _, v in sorted(cands, reverse=True)[:12] if outline(T[near < v - 1e-6]) > 0.93 * full), None)

    def _hatch_styles(self, hatches):
        """Greedy colouring: parts that touch in the section never share a hatch."""
        polys = {}
        for k, g in hatches:
            polys.setdefault(k, []).append(g)
        eps = 0.004 * max(self.dims())
        nb = {k: {j for j in polys if j != k and any(a.distance(b) < eps for a in polys[k] for b in polys[j])} for k in polys}
        st = {}
        for k in sorted(polys, key=lambda k: -sum(g.area for g in polys[k])):
            used = {st[j] for j in nb[k] if j in st}
            st[k] = next((i for i in range(len(HATCH)) if i not in used), 0)
        return {k: HATCH[i] for k, i in st.items()}

    def prepare_ga(self):
        o = self.opts
        S = self.dims()
        self.ga_views = ["front", "left" if o.projection == "first" else "right", "top"]
        self.proj, self.at = {}, None
        for v in self.ga_views:
            if v == "front" and o.sections:
                self.at = self._plane()
            if v == "front" and self.at is not None:
                self.proj[v], self.cut_pic = section_scene(
                    [dict(part=i.part.id, shape=s, mesh=m, key=k, cut=self._cuttable(i.part)) for i, s, m, k in
                     zip(self.asm.instances, self.shapes, self.mesh, self.keys)], 2, self.at, FRAMES[v],
                    keep=self.cache.setdefault(v, {}))
            else:
                self.proj[v] = self._scene(self.shapes, self.mesh, v)[0]
        self.styles = self._hatch_styles(self.proj["front"].hatches)
        self.iso = None
        if o.isometric or not o.exploded_sheet:
            self.iso, self.iso_pic = self._scene(self.shapes, self.mesh, "iso")

    def _scene(self, shapes, meshes, view, target=1800, idx=None):
        idx = range(len(shapes)) if idx is None else idx
        return scene([dict(shape=s, mesh=m, key=self.keys[k]) for s, m, k in zip(shapes, meshes, idx)], FRAMES[view], target,
                     [self.colors[k] for k in idx] if self.opts.shaded_iso and view.startswith("iso") else None, self.cache.setdefault(view, {}))

    def _axes(self):
        """Axes of the turned parts and holes worth a centre line: [(axis index, (u, v), lo, hi, radius)]."""
        out = {}
        for i, b in zip(self.asm.instances, self.boxes):
            ta = self.survey[i.part.id].axis
            if not ta:
                continue
            d = [b[k + 3] - b[k] for k in range(3)]
            M = raster.matrix(i.trsf)
            v = self.rot @ M[:, ta[0]]                   # the axis direction on the sheet
            ax = int(np.argmax(np.abs(v)))
            if abs(v[ax]) < 0.9999:
                continue
            p = [0.0] * 3
            p[others(ta[0])[0]], p[others(ta[0])[1]] = ta[1]
            c = self.rot @ (M[:, :3] @ p + M[:, 3] - self.mid)
            u, w = others(ax)
            key = (ax, round(c[u], 1), round(c[w], 1))
            r = max(d[u], d[w]) / 2
            q = out.get(key)
            out[key] = (min(q[0], b[ax]), max(q[1], b[ax + 3]), max(q[2], r)) if q else (b[ax], b[ax + 3], r)
        return [(k[0], k[1:], *v) for k, v in out.items()]

    # --------------------------------------------------------------- BOM
    def bom_rows(self):
        rows = []
        for p in self.asm.parts:
            mat = p.material or ("PURCHASED" if p.kind == "buy" else "")
            rows.append([p.item, p.qty, p.number, p.name, mat])
        return rows

    def total_mass(self):
        """Only stated when every part has a known density: a partial sum would mislead."""
        if not all(density(p.material) for p in self.asm.parts):
            return ""
        g = sum(p.volume / 1000 * density(p.material) * p.qty for p in self.asm.parts)
        if self.opts.units == "in":
            return f"{g / 453.592:.3g} lb"
        return f"{g / 1000:.2f} kg" if g >= 1000 else f"{g:.3g} g"

    def _open(self, size, scale, no, total, title=None, suffix=""):
        o = self.opts
        num = f"{self.number}{suffix}"
        sh = new_sheet(size, num, title or self.asm.name, scale, o)
        tb = title_block(sh, o, dict(title=title or self.asm.name, number=num, material="", finish="", mass=self.total_mass(),
                                     sheet_no=no, sheets=total, kind="assembly"))
        x0, y0, x1, y1 = sh.frame
        return sh, tb, (x0 + 4, y0 + 4, x1 - 4, y1 - 4)

    def _bom_on(self, sh, tb, rows, limit=None):
        """Parts list stacked on the title block: header at the bottom, items reading upward (ISO 7573)."""
        rh = 5.6
        n = min(len(rows), int(((limit or sh.frame[3]) - tb[3]) / rh) - 1)
        r = table(sh, tb[0], tb[3], bom_columns(TB_W), rows[:n], 2.5, rh, up=True, name="parts list")
        sh.bom += [x[0] for x in rows[:n]]
        return r, rows[n:]

    # ------------------------------------------------------------ sheet 1
    def ga_sheet(self, size, no, total, with_bom=False):
        o = self.opts
        self.prepare_ga()
        h = text_height(size)
        S, b = self.dims(), self.box
        fixed = parse_scale(o.scale)
        axes, it = self._axes(), Interfaces(self)
        mount, shafts = it.mounting([v for v in self.ga_views if v != "front" or self.at is None]), it.shafts()
        for s in ([fixed] if fixed else []) + [x for x in usable_scales(o.standard) if x <= 10]:
            sh, tb, area = self._open(size, s, no, total)
            taken = [tb]
            if with_bom:
                r, rest = self._bom_on(sh, tb, self.bom_rows())
                taken.append(r)
                if rest:
                    sh.issues.append(f"{len(rest)} parts list rows did not fit")
            W, H = area[2] - area[0], area[3] - area[1]
            if S[0] * s + S[2] * s > W * 0.92 or S[1] * s + S[2] * s > H * 0.92:
                continue
            views = {}
            for v in self.ga_views:
                lab = "SECTION A-A" if v == "front" and self.at is not None else ""
                views[v] = View(v, self.proj[v], s, o, h, lab, hatch=self.styles)
            F, T = views["front"], views["top"]
            side = views[self.ga_views[1]]
            if self.at is not None:
                T.cut_line(False, -self.at, "A", 1)       # sight is away from the front viewer: up the page
            # Overall sizes only: an assembly drawing does not repeat part dimensions,
            # and what connects to the outside. All in parentheses, because the drawings of the parts control the sizes.
            F.dim("bottom", b[0], b[3], b[1], b[1], S[0], axis="x", ref=True)
            F.dim("left", b[1], b[4], b[0], b[0], S[1], axis="y", ref=True)
            r = FRAMES[side.name][1][2]
            side.dim("bottom", *sorted((b[2] * r, b[5] * r)), b[1], b[1], S[2], axis="z", ref=True)
            interface_dims(views, mount, shafts, b, o)
            for ax, c, lo, hi, r in axes:
                for n, v in views.items():
                    fr = FRAMES[n]
                    p, q = [0.0] * 3, [0.0] * 3
                    a, w = [k for k in range(3) if k != ax]
                    p[ax], q[ax], p[a], q[a], p[w], q[w] = lo, hi, c[0], c[0], c[1], c[1]
                    if abs(fr[0][ax]) > .5:
                        if r * s > 3:
                            v.center_mark(project(p, fr), r)
                    elif abs(c[1] - self.at) < 0.06 if n == "front" and self.at is not None and ax != 2 else r >= 0.1 * max(S):
                        v.center_line(project(p, fr), project(q, fr))      # screws in the plane of the section, shafts in all views
            if self.at is not None and not with_bom and len(self.asm.parts) <= MARKED:
                self._balloons(F, self.cut_pic, beside=True)
            for v in views.values():
                v.finish()
                v.dropped = [t for t in v.dropped if not t.startswith("(")]      # a reference note may be left out
            g = arrange(F, {k: v for k, v in views.items() if k != "front"}, o.projection == "third")
            gw, gh = g[2] - g[0], g[3] - g[1]
            if gw > W or gh > H:
                continue
            notes = self._notes(with_bom)
            nw = 110
            _, wn, hn = measure_notes(notes, h * 0.9, nw)
            best = None
            for ax, ay in ((0, 1), (0, .5), (.2, .8), (.5, .5), (0, 0), (.5, 1), (1, 1)):
                gx, gy = area[0] + ax * (W - gw) - g[0], area[1] + ay * (H - gh) - g[1]
                boxes = [(v.placed[0] + gx, v.placed[1] + gy, v.placed[2] + gx, v.placed[3] + gy) for v in views.values()]
                if any(q[0] < t[2] + 3 and q[2] > t[0] - 3 and q[1] < t[3] + 3 and q[3] > t[1] - 3 for q in boxes for t in taken):
                    continue
                occ = taken + boxes
                ns = free_spot(wn, hn, area, occ, (0, 1) if o.standard == "ASME" else (0, 0))
                if not ns:
                    continue
                occ.append((*ns, ns[0] + wn, ns[1] + hn))
                iso = None
                if self.iso:
                    q = self.iso.bounds()
                    bw, bh = q[2] - q[0], q[3] - q[1]
                    m = 32 if with_bom else 2                    # room for balloons
                    for s2 in [x for x in usable_scales(o.standard) if x <= s * 1.01]:
                        if max(bw, bh) * s2 < 30:
                            break
                        p = free_spot(bw * s2 + m, bh * s2 + m + h * 1.3 + 4, area, occ, (1, 1))
                        if p:
                            iso = (s2, p)
                            break
                    if not iso:
                        continue
                sc = (iso[0] / s if iso else 0) - abs(ax - .1) * .3 - abs(ay - .8) * .3
                if best is None or sc > best[0]:
                    free = [t for t in occ if t not in boxes]
                    if iso:
                        free.append((*iso[1], iso[1][0] + bw * iso[0] + m, iso[1][1] + bh * iso[0] + m + h * 1.3 + 4))
                    dx, dy = centre(boxes, area, free)
                    now = [t for t in free if t != (*ns, ns[0] + wn, ns[1] + hn)] + [(q[0] + dx, q[1] + dy, q[2] + dx, q[3] + dy) for q in boxes]
                    ns = free_spot(wn, hn, area, now, (0, 1) if o.standard == "ASME" else (0, 0)) or ns      # its corner may be free now
                    best = (sc, gx + dx, gy + dy, ns, iso, m if self.iso else 0)
            if not best:
                continue
            _, gx, gy, ns, iso, m = best
            for v in views.values():
                translate(v, v.origin[0] + gx, v.origin[1] + gy)
                commit(sh, v)
            if iso:
                s2, (ix, iy) = iso
                V = View("iso", self.iso, s2, o, h, "" if s2 == s else f"SCALE {_sc(s2)}", image=self.iso_pic.get("img"))
                if with_bom:
                    self._balloons(V, self.iso_pic)
                V.finish()
                translate(V, ix + m / 2 - V.bbox[0] - (m / 2 if with_bom else 0), iy + (0 if with_bom else m / 2) - V.bbox[1])
                commit(sh, V)
            notes_block(sh, ns[0], ns[1] + hn, notes, h * 0.9, nw)
            sh.meta.update(kind="assembly", expect_balloons=with_bom, section=self.at is not None,
                           required=[("x", round(S[0], 3), "extent"), ("y", round(S[1], 3), "extent"), ("z", round(S[2], 3), "extent")])
            return sh
        raise RuntimeError("The assembly views cannot be fitted on this sheet")

    def _notes(self, with_bom):
        n = [] if with_bom or not self.opts.exploded_sheet else ["SEE SHEET 2 FOR THE EXPLODED VIEW AND PARTS LIST"]
        n.append("FASTENERS, KEYS, PINS AND SOLID SHAFTS ARE SHOWN UNSECTIONED") if self.at is not None else None
        n.append("DIMENSIONS IN PARENTHESES ARE FOR REFERENCE. SEE DETAIL DRAWINGS FOR PART DIMENSIONS")
        return n + [str(t).upper() for t in self.opts.notes]

    # ------------------------------------------------------------ balloons
    def _balloons(self, V, pic, idx=None, only=None, beside=False):
        """One balloon per item, lined up in columns and rows around the view, leaders never crossing.
        beside: the view has dimensions. The balloons stand between them and the parts, so that no leader crosses a dimension
        line, and items that are not to be seen are left out."""
        ID, lo, px = pic["ID"], pic["lo"], pic["px"]
        inst = [self.asm.instances[k] for k in idx] if idx is not None else self.asm.instances
        tg = {}
        for p in {i.part.id: i.part for i in inst if not only or i.part.item in only}.values():
            best = None
            for k, i in enumerate(inst):
                if i.part is not p:
                    continue
                ys, xs = np.nonzero(ID == k)
                if len(xs) < 4:
                    continue
                x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
                step = max(1, (max(x1 - x0, y1 - y0)) // 160)
                (cx, cy), d = raster.deepest(ID[y0:y1 + 1:step, x0:x1 + 1:step] == k)
                q = (lo[0] + (x0 + cx * step + .5) * px, lo[1] + (y0 + cy * step + .5) * px)
                sc = min(d * step, 12) * 100 + len(xs) ** .5
                if best is None or sc > best[0]:
                    best = (sc, q)
            if best:
                tg[p.item] = V.P(best[1])
            elif not beside:
                V.dropped.append(f"balloon {p.item} (part not visible in this view)")
        h = V.h
        R = h * 1.35 if max([p.item for p in self.asm.parts] + [0]) < 100 else h * 1.6
        x0, y0, x1, y1 = V.body
        off, gap, sides_ = 9 + R, 2 * R + 2.2, ("left", "right", "top", "bottom")
        ends = {k: {round(q, 1) for a in ((1, 3) if k in ("left", "right") else (0, 2)) for q in [V.body[a]]} for k in sides_}
        busy = {k: 60 * any(round(d[e], 1) not in ends[k] for d in V.linear[k] for e in ("a", "b")) for k in sides_}      # extension lines inside
        sides = {"left": [], "right": [], "top": [], "bottom": []}
        cap = {"left": (y1 - y0 + 2 * off) / gap, "right": (y1 - y0 + 2 * off) / gap, "top": (x1 - x0) / gap, "bottom": (x1 - x0) / gap}
        for it, (x, y) in sorted(tg.items(), key=lambda t: min(t[1][0] - x0, x1 - t[1][0], t[1][1] - y0, y1 - t[1][1])):
            c = sorted(((x - x0 + busy["left"], "left"), (x1 - x + busy["right"], "right"),
                        ((y1 - y) * 1.15 + busy["top"], "top"), ((y - y0) * 1.15 + busy["bottom"], "bottom")))
            s = next((k for _, k in c if len(sides[k]) < int(cap[k])), c[0][1])
            sides[s].append((it, x, y))
        slots = []
        for s, items in sides.items():
            vert = s in ("left", "right")
            items.sort(key=lambda t: t[2] if vert else t[1])
            pos = [t[2] if vert else t[1] for t in items]
            for _ in range(400):
                mv = False
                for i in range(len(pos) - 1):
                    lack = gap - (pos[i + 1] - pos[i])
                    if lack > 1e-3:
                        pos[i] -= lack / 2
                        pos[i + 1] += lack / 2
                        mv = True
                if not mv:
                    break
            fx = {"left": x0 - off, "right": x1 + off, "top": y1 + off, "bottom": y0 - off}[s]
            if beside and items:
                V.reserve[s] = max(V.reserve[s], off + R - 4)
            slots += [[(fx, q + 4) if vert else (q + (5 if q > (x0 + x1) / 2 else -5), fx), t] for q, t in zip(pos, items)]
        from .view import segs_cross
        for _ in range(30):                              # swap any two balloons whose leaders cross
            sw = False
            for i in range(len(slots)):
                for j in range(i):
                    a, b = slots[i], slots[j]
                    if segs_cross(a[0], a[1][1:], b[0], b[1][1:]):
                        a[1], b[1] = b[1], a[1]
                        sw = True
            if not sw:
                break
        from .canvas import Arc
        for (bx, by), (it, x, y) in slots:
            a = math.atan2(y - by, x - bx)
            e = (bx + R * math.cos(a), by + R * math.sin(a))
            V.add_line(*e, x, y)
            V.prims.append(Arc(x, y, 0.7, layer="DIM", fill="#000000"))
            V.prims.append(Arc(bx, by, R, layer="TABLE", fill="#ffffff"))
            V.add_text(bx, by - h / 2, str(it), role="balloon")
            V.texts[-1] = (bx - R, by - R, bx + R, by + R)
            V.balloons.append(it)
            V.leaders.append(((x, y), e, "balloon"))

    # ------------------------------------------------------------ sheet 2
    def _bodies(self, idx, level):
        """{key: instances} to pull apart: single parts in a small set. In a large one, subassemblies or, when
        the file has none, the biggest parts with whatever sits on them."""
        inst = self.asm.instances
        single = {k: [k] for k in idx}
        if len(idx) <= MANY:
            return single
        for lv in range(level, max(len(inst[k].path) for k in idx)):
            g = {}
            for k in idx:
                g.setdefault(inst[k].path[:lv + 1] if len(inst[k].path) > lv else k, []).append(k)
            if 1 < len(g) <= MANY:
                return g
        B = np.array(self.boxes)
        order = sorted(idx, key=lambda k: -np.prod(np.maximum(B[k, 3:] - B[k, :3], 0.1)))
        lead = order[:30]
        g = {k: [k] for k in lead}
        for k in order[30:]:
            gap = np.maximum(np.maximum(B[lead, :3] - B[k, 3:], B[k, :3] - B[lead, 3:]), 0).sum(1)
            off = np.linalg.norm((B[lead, :3] + B[lead, 3:] - B[k, :3] - B[k, 3:]) / 2, axis=1)
            g[lead[int(np.argmin(gap * 1e3 + off))]].append(k)
        return g

    def _explode(self, idx, level):
        """Pull the instances `idx` apart and project the result."""
        inst, idx = self.asm.instances, list(idx)
        rough = self._rough()
        groups = self._bodies(idx, level)
        bodies, shift = [], {}
        for n, (key, ks) in enumerate(groups.items()):
            Vs, Ts, base = [], [], 0
            for k in ks:
                shift[k] = n
                V, T = rough[k]
                Vs.append(V), Ts.append(T + base)
                base += len(V)
            V, T, first, axis = np.vstack(Vs), np.vstack(Ts), inst[ks[0]], None
            if len(ks) == 1 and first.part.category in ("screw", "pin", "nut", "insert", "rivet"):
                ta = self.survey[first.part.id].axis
                axis = int(np.argmax(np.abs(self.rot @ raster.matrix(first.trsf)[:, ta[0]] if ta else np.ptp(V, axis=0))))
            twin = first.part.id if len(ks) == 1 else tuple(q[1] for q in key) if isinstance(key, tuple) else n
            bodies.append((V, T, twin, axis))
        off, legs = explode_plan(bodies)
        mid = [(b[0].min(0) + b[0].max(0)) / 2 for b in bodies]
        move = [off[shift[k]] for k in idx]
        mesh = [(self.mesh[k][0] + o, self.mesh[k][1]) for k, o in zip(idx, move)]
        shapes = [shifted(self.shapes[k], o) for k, o in zip(idx, move)]
        proj, pic = self._scene(shapes, mesh, "iso", 2400, idx)
        return SimpleNamespace(idx=idx, groups=groups, view="iso", scene=(shapes, mesh), proj=proj, pic=pic, legs=[(mid[n] + a, mid[n] + b) for n, a, b in legs])

    def _other_side(self, ex, todo):
        """The same exploded view from the side that shows most of the items `todo`, and which of them. None when no side does."""
        shapes, mesh = ex.scene
        item = np.array([self.asm.instances[k].part.item for k in ex.idx])
        span = max(np.ptp(np.vstack([v for v, _ in mesh]), axis=0))
        best = (0, None, ())
        for view in OTHER_SIDES:
            ID = raster.render(mesh, FRAMES[view], span / 1200)[0]
            seen = np.bincount(ID[ID >= 0], minlength=len(mesh))
            got = todo & set(item[seen >= 6].tolist())
            best = max(best, (len(got), view, got), key=lambda t: t[0])
        n, view, got = best
        if not n:
            return None
        proj, pic = self._scene(shapes, mesh, view, 2400, ex.idx)
        return SimpleNamespace(**{**vars(ex), "view": view, "proj": proj, "pic": pic}), got

    def _legs(self, V, pic, frame, legs):
        """Explosion lines, broken where a part stands in front of them."""
        n, r, u = (np.array(a) for a in frame)
        Z, lo, px = pic["Z"], pic["lo"], pic["px"]
        for a, b in legs:
            P = a + np.linspace(0, 1, 200)[:, None] * (b - a)
            x, y, z = P @ r, P @ u, P @ n
            ix = np.clip(((x - lo[0]) / px).astype(int), 0, Z.shape[1] - 1)
            iy = np.clip(((y - lo[1]) / px).astype(int), 0, Z.shape[0] - 1)
            vis = z >= Z[iy, ix] - 2 * px
            i = 0
            while i < len(vis):
                if vis[i]:
                    j = i
                    while j + 1 < len(vis) and vis[j + 1]:
                        j += 1
                    if math.hypot(x[j] - x[i], y[j] - y[i]) * V.s > 1.5:
                        V.prims.append(Line(x[i] * V.s, y[i] * V.s, x[j] * V.s, y[j] * V.s, "PHANTOM"))
                    i = j
                i += 1

    def exploded_sheets(self, size, no, total):
        """The exploded view with the parts list, then one view per subassembly that hides items from the first one."""
        inst = self.asm.instances
        ex = self._explode(range(len(inst)), 1)
        out = self._exploded_sheet(ex, size, no, total, self.asm.name, self.bom_rows())
        todo = {p.item for p in self.asm.parts} - set(out[0].balloons)
        pool = [(key, ks) for key, ks in ex.groups.items() if len(ks) > 1]
        items = lambda ks: {inst[k].part.item for k in ks}
        extra, done = 0, [(ex, "")]
        while todo and pool and extra < 8:
            key, ks = max(pool, key=lambda g: (len(items(g[1]) & todo), -len(g[1])))
            pool.remove((key, ks))
            if not items(ks) & todo:
                break
            name = key[-1][1] if isinstance(key, tuple) else inst[key].part.name
            sub = self._explode(ks, len(key) if isinstance(key, tuple) else 99)
            rows = [r for r in self.bom_rows() if r[0] in items(ks)]
            for r in rows:
                r[1] = sum(inst[k].part.item == r[0] for k in ks)
            sh = self._exploded_sheet(sub, size, no + len(out), total, name, rows, main=False)
            todo -= set(sh[0].balloons)
            pool += [(q, v) for q, v in sub.groups.items() if len(v) > 1]
            done.append((sub, name))
            out += sh
            extra += 1
        for sub, name in reversed(done):                 # what is still hidden: look at the smallest view that holds it from another side
            while extra < 8 and items(sub.idx) & todo and (other := self._other_side(sub, todo)):
                view, only = other
                rows = [r for r in self.bom_rows() if r[0] in only]
                for r in rows:
                    r[1] = sum(inst[k].part.item == r[0] for k in sub.idx)
                sh = self._exploded_sheet(view, size, no + len(out), total, name, rows, main=False, only=only)
                out += sh
                extra += 1
                if not todo & set(sh[0].balloons):
                    break
                todo -= set(sh[0].balloons)
        drawn = {b for sh in out for b in sh.balloons}
        for sh in out:                                   # hidden here, but balloons elsewhere in the set
            sh.issues = [t for t in sh.issues if not (m := re.search(r"balloon (\d+) ", t)) or int(m[1]) not in drawn]
        return out

    def _exploded_sheet(self, ex, size, no, total, name, rows, main=True, only=None):
        """One exploded view with balloons and its list. The full list moves to sheets of its own when it is too long."""
        o, h, rh = self.opts, text_height(size), 5.6
        side = f", SEEN FROM {OTHER_SIDES[ex.view]}" if ex.view in OTHER_SIDES else ""
        title = (self.asm.name if main or not name else f"{self.asm.name}, {name}"[:60 - len(side)]) + side
        sh, tb, area = self._open(size, 1, no, total, title)
        own = (len(rows) + 1) * rh > sh.frame[3] - tb[3] - 30
        b = ex.proj.bounds()
        for s in [x for x in usable_scales(o.standard) if x <= 5]:
            if (b[2] - b[0]) * s > area[2] - area[0] - 20 or (b[3] - b[1]) * s > area[3] - area[1] - 20:
                continue
            sh, tb, area = self._open(size, s, no, total, title)
            taken = [tb]
            if not own:
                r, _ = self._bom_on(sh, tb, rows)
                taken.append(r)
            of = f" OF {name}"[:46] if name and not main else ""
            V = View("exploded", ex.proj, s, o, h, f"EXPLODED VIEW{of}{side}", image=ex.pic.get("img"))
            self._legs(V, ex.pic, FRAMES[ex.view], ex.legs)
            self._balloons(V, ex.pic, ex.idx, only)
            V.finish()
            w, hh = V.bbox[2] - V.bbox[0], V.bbox[3] - V.bbox[1]
            spots = []
            for q in filter(None, (free_spot(w, hh, area, taken, a) for a in ((.5, 1), (0, .5), (.5, .5)))):
                dx, dy = centre([(*q, q[0] + w, q[1] + hh)], area, taken)
                x, y = q[0] + dx, q[1] + dy
                spots.append((math.hypot(x + w / 2 - (area[0] + area[2]) / 2, y + hh / 2 - (area[1] + area[3]) / 2), x, y))
            if not spots:
                continue
            _, x, y = min(spots)
            translate(V, x - V.bbox[0], y - V.bbox[1])
            commit(sh, V)
            sh.meta.update(kind="exploded", expect_balloons=True, required=[], bom_elsewhere=own)
            if main:
                return [sh] + (self.bom_sheets(size, no + 1, total, rows) if own else [])
            sh.bom = []                                  # a subassembly list repeats items of the main list
            return [sh]
        raise RuntimeError("The exploded view cannot be fitted on this sheet")

    def bom_sheets(self, size, no, total, rows):
        out = []
        while rows:
            sh, tb, area = self._open(size, 1, no + len(out), total, title=f"{self.asm.name} PARTS LIST", suffix="-PL")
            x, rh = area[0], 5.6
            while rows and x + TB_W <= area[2] + 1:
                top = area[3]
                floor = tb[3] + 4 if x + TB_W > tb[0] else area[1]
                n = int((top - floor) / rh) - 1
                table(sh, x, top, bom_columns(TB_W), rows[:n], 2.5, rh, name="parts list")
                sh.bom += [r[0] for r in rows[:n]]
                rows = rows[n:]
                x += TB_W + 6
            sh.meta.update(kind="bom", required=[])
            out.append(sh)
        return out

    @property
    def number(self):
        base = self.asm.parts[0].number.rsplit("-", 1)[0]
        return f"{base}-000"


def _sc(s):
    from .standards import scale_text
    return scale_text(s)
