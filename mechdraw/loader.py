"""Read a STEP assembly into unique parts, instances and a product tree. For the CAD Viewer also IGES and BREP, see viewer.py."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Trsf
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.IGESCAFControl import IGESCAFControl_Reader
from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_LabelSequence
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.XCAFDoc import (XCAFDoc_ColorCurv, XCAFDoc_ColorGen, XCAFDoc_ColorSurf,
                         XCAFDoc_DocumentTool, XCAFDoc_ShapeTool)

PALETTE = [(.56, .68, .80), (.80, .69, .45), (.62, .74, .60), (.78, .58, .54),
           (.66, .62, .78), (.52, .73, .74), (.74, .74, .72), (.84, .76, .62)]


class LoadError(ValueError):
    """The file cannot be used; the message is safe to show to the user."""


@dataclass
class Part:
    """One unique part. `shape` is in the part's own modelling coordinates."""
    id: str
    name: str
    shape: object
    volume: float
    area: float
    size: tuple
    color: tuple
    qty: int = 0
    kind: str = "make"           # make | buy
    category: str = ""           # screw, nut, washer, bearing, pin, key ...
    material: str = ""
    finish: str = ""
    number: str = ""
    item: int = 0
    faces: int = 0


@dataclass
class Instance:
    part: Part
    trsf: gp_Trsf
    path: tuple = ()             # ((child index, name), ...) of the assemblies above it, root first

    @property
    def shape(self):
        return self.part.shape.Moved(TopLoc_Location(self.trsf))


@dataclass
class Assembly:
    name: str
    parts: list = field(default_factory=list)
    instances: list = field(default_factory=list)
    source: str = ""
    up: str = "z"                # modelling convention of the exporting system

    @property
    def is_assembly(self):
        return len(self.instances) > 1


# ------------------------------------------------------------------ helpers
def native_up(path):
    """Y for SolidWorks, Inventor, Solid Edge and Creo exports; Z for everything else."""
    with open(path, "rb") as f:
        head = f.read(6000).decode("latin1").upper()
    return "y" if any(k in head for k in ("SOLIDWORKS", "SWSTEP", "INVENTOR", "SOLID EDGE", "CREO", "PRO/ENGINEER")) else "z"


def bbox(shape, optimal=False):
    b = Bnd_Box()
    b.SetGap(0.0)
    if optimal:
        BRepBndLib.AddOptimal_s(shape, b, False, False)
    else:
        BRepBndLib.Add_s(shape, b, True)
    if b.IsVoid():
        return (0,) * 6
    return b.Get()                      # xmin ymin zmin xmax ymax zmax


def explore(shape, kind):
    ex = TopExp_Explorer(shape, kind)
    while ex.More():
        yield ex.Current()
        ex.Next()


def _label_name(lab: TDF_Label) -> str:
    a = TDataStd_Name()
    n = a.Get().ToExtString().strip() if lab.FindAttribute(TDataStd_Name.GetID_s(), a) else ""
    return "" if re.match(r"open ?cascade step translator", n, re.I) else n      # what an unnamed product gets by default


def clean_name(raw: str) -> str:
    """Strip exporter noise: instance suffixes, file extensions, underscores."""
    n = raw.strip()
    n = re.sub(r"\.(step|stp|sldprt|sldasm|ipt|iam|prt|asm|par|f3d)\b", "", n, flags=re.I)
    n = re.sub(r"(:\d+|<\d+>|\(\d+\))$", "", n)
    n = re.sub(r"(?<=[A-Za-z0-9)])_\d{1,3}$", "", n)
    n = re.sub(r"_+", " ", n)
    n = re.sub(r"\s+", " ", n).strip(" -.")
    return n.upper()


STANDARD = [
    ("bearing", r"\bbearing\b(?!.*(hous|block|unit|cap|cover|retain|seat|plate|mount|support|holder|spacer))|\b(60|62|63|68|69)\d{2}[- ]?(2?rs|zz|2z)?\b(?=.*bearing)"),
    ("washer", r"\bwashers?\b|iso ?70(89|90|91|92|93)|din ?(125|127|433|9021)\b"),
    ("nut", r"\b(lock ?)?nuts?\b|iso ?40(32|33|34|35)|din ?(934|985|439|562)\b"),
    ("screw", r"\b(screws?|bolts?|fasteners?|shcs|bhcs|fhcs|setscrews?)\b|iso ?(4762|7380|10642|4014|4017|4026|4027|4028|4029|7045|7046|14579|14581)|din ?(912|931|933|7991|84|963|965|913|914|915|916)\b"),
    ("pin", r"\b(dowel|dowel pin|spring pin|roll pin|cotter pin|taper pin|split pin)\b|iso ?(8734|2338|8752)|din ?(6325|7|1481)\b"),
    ("key", r"\b(parallel|woodruff|feather) key\b|din ?688[58]"),
    ("ring", r"\b(circlip|snap ring|retaining ring|e-?clip|o-?ring|oring)\b|din ?(471|472)\b"),
    ("rivet", r"\brivets?\b"), ("spring", r"\bspring\b(?! ?(seat|housing|cap|plate|guide))"),
    ("belt", r"\b(timing |v-?|drive )belts?\b"),
    ("insert", r"\b(helicoil|threaded insert)\b"),
]


def classify(name: str) -> str:
    low = name.lower()
    # "bolt plate", "nut holder": a made part that merely mentions hardware
    if re.search(r"\b(screw|bolt|nut|washer|pin|key) (plate|holder|block|bracket|housing|guide|cover|mount)\b", low):
        return ""
    for cat, pat in STANDARD:
        if re.search(pat, low):
            return cat
    return ""


def _signature(shape):
    v, s = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, v)
    BRepGProp.SurfaceProperties_s(shape, s)
    pr = v.PrincipalProperties()
    m = sorted(pr.Moments())
    b = bbox(shape)
    dims = tuple(b[i + 3] - b[i] for i in range(3))
    return abs(v.Mass()), s.Mass(), m, dims


def _same(a, b, tol=2e-4):
    def near(x, y):
        return abs(x - y) <= tol * max(abs(x), abs(y), 1e-6)
    return near(a[0], b[0]) and near(a[1], b[1]) and all(near(x, y) for x, y in zip(a[2], b[2]))


def _edge_points(shape):
    """Five points on every edge, in the order of the file."""
    out = []
    for e in explore(shape, TopAbs_EDGE):
        e = TopoDS.Edge_s(e)
        if not BRep_Tool.Degenerated_s(e):
            c = BRepAdaptor_Curve(e)
            a, b = c.FirstParameter(), c.LastParameter()
            out += [c.Value(a + (b - a) * k / 4).Coord() for k in range(5)]
    return np.array(out).reshape(-1, 3)


def _face_points(shape):
    """Centre and area of every face. Neither depends on the order or on where a seam lies."""
    c, a = [], []
    for f in explore(shape, TopAbs_FACE):
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, g)
        c.append(g.CentreOfMass().Coord())
        a.append(g.Mass())
    return np.array(c).reshape(-1, 3), np.array(a)


def _turn(p, q):
    """The rotation that brings the points p closest to the points q, both about their centres."""
    u, _, vt = np.linalg.svd(p.T @ q)
    return vt.T @ np.diag([1, 1, np.sign(np.linalg.det(vt.T @ u.T))]) @ u.T


def _motion(a, b, tol):
    """The rigid motion that lays solid a on solid b, or None when they are different solids (a mirrored pair, say).

    Many systems write a flat file: every copy of a screw is a solid of its own, saved at its final place."""
    p, q = _edge_points(a), _edge_points(b)
    if len(p) and p.shape == q.shape:                       # the copies list their edges in the same order
        cp, cq = p.mean(0), q.mean(0)
        r = _turn(p - cp, q - cq)
        if np.abs((p - cp) @ r.T + cq - q).max() <= tol:
            return _trsf(r, cq - r @ cp)
    (p, ap), (q, aq) = _face_points(a), _face_points(b)     # otherwise match the faces by size and place
    if len(p) != len(q):
        return None
    cp, cq = np.average(p, 0, ap), np.average(q, 0, aq)
    p, q = p - cp, q - cq
    size = np.abs(aq[:, None] - ap[None]) <= 1e-3 * np.maximum(ap, 1e-9)

    def fits(r):
        near = np.linalg.norm(q[:, None] - (p @ r.T)[None], axis=2) <= tol
        return bool((near & size).any(0).all() and (near & size).any(1).all())

    far = np.linalg.norm(p, axis=1)
    i = int(far.argmax())                                   # two faces in different directions settle the rotation
    j = int(np.linalg.norm(np.cross(p, p[i]), axis=1).argmax())
    side = np.linalg.norm(np.cross(p[j], p[i])) > tol * max(far[i], tol)
    for k in np.nonzero(size[:, i] & (np.abs(np.linalg.norm(q, axis=1) - far[i]) <= tol))[0]:
        for m in np.nonzero(size[:, j] & (np.abs(np.linalg.norm(q - q[k], axis=1) - np.linalg.norm(p[j] - p[i])) <= tol))[0] if side else [k]:
            r = _turn(np.array([p[i], p[j], np.cross(p[i], p[j])]), np.array([q[k], q[m], np.cross(q[k], q[m])])) if side else _turn(p[[i]], q[[k]])
            if fits(r):
                return _trsf(r, cq - r @ cp)
    return None


def _trsf(r, t):
    out = gp_Trsf()
    if np.abs(r - np.eye(3)).max() < 1e-9 and np.abs(t).max() < 1e-7:
        return out
    out.SetValues(*(float(x) for i in range(3) for x in (*r[i], t[i])))
    return out


def _color(ctool, *labels_or_shapes):
    c = Quantity_Color()
    for obj in labels_or_shapes:
        for t in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen, XCAFDoc_ColorCurv):
            try:
                if ctool.GetColor_s(obj, t, c) if isinstance(obj, TDF_Label) else ctool.GetColor(obj, t, c):
                    r = c.Values(Quantity_TOC_sRGB)
                    return tuple(round(x, 3) for x in r)
            except Exception:
                continue
    return None


# --------------------------------------------------------------------- main
def _document(path):
    """The file as a document of the kernel: shapes with names, colours and a product tree. What kind of file it is, its ending says."""
    doc = TDocStd_Document(TCollection_ExtendedString("mechdraw"))
    ending = Path(path).suffix.lower()
    if ending in (".brep", ".brp"):
        shape = TopoDS_Shape()
        try:
            ok = BRepTools.Read_s(shape, str(path), BRep_Builder()) and not shape.IsNull()
        except Exception:                                    # OCC raises on corrupt data
            ok = False
        if not ok:
            raise LoadError("The BREP file could not be read. It may be damaged.")
        XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()).AddShape(shape, True)
        return doc
    iges = ending in (".igs", ".iges")
    rd = IGESCAFControl_Reader() if iges else STEPCAFControl_Reader()
    rd.SetNameMode(True)
    rd.SetColorMode(True)
    kind = "IGES" if iges else "STEP"
    try:
        ok = rd.ReadFile(str(path)) == IFSelect_RetDone and rd.Transfer(doc)
    except Exception as e:                                   # OCC raises on corrupt data
        raise LoadError(f"The {kind} file could not be read: {e}") from e
    if not ok:
        raise LoadError("The IGES file could not be read. Re-export it and try again." if iges else
                        "The STEP file could not be read. Re-export it as AP214 or AP242 and try again.")
    return doc


def load_step(path: str, name: str = "", loose: list | None = None) -> Assembly:
    """loose: bodies without a solid are put into this list, as (name, shape, transformation, path, colour), and are then no error. No drawing can be made of them."""
    doc = _document(path)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    roots = TDF_LabelSequence()
    st.GetFreeShapes(roots)

    leaves = []      # (key, name, shape, trsf, path, color)

    def walk(lab, trsf, path, color, at=0):
        ref = TDF_Label()
        target = lab
        if XCAFDoc_ShapeTool.IsReference_s(lab) and XCAFDoc_ShapeTool.GetReferredShape_s(lab, ref):
            target = ref
            own = _color(ct, lab)
            color = own or color
        nm = _label_name(target)
        inst = _label_name(lab)
        if not nm or re.fullmatch(r"(COMPOUND|SOLID|SHAPE|PART|Open CASCADE.*|=>.*|NAUO\d+)[\d.]*", nm, re.I):
            nm = inst or nm
        color = _color(ct, target) or color
        if XCAFDoc_ShapeTool.IsAssembly_s(target):
            kids = TDF_LabelSequence()
            XCAFDoc_ShapeTool.GetComponents_s(target, kids, False)
            for i in range(1, kids.Length() + 1):
                k = kids.Value(i)
                t = trsf.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(k).Transformation())
                walk(k, t, path + ((at, clean_name(nm)),), color, i)
            return
        sh = XCAFDoc_ShapeTool.GetShape_s(target)
        if sh is None or sh.IsNull():
            return
        solids = list(explore(sh, TopAbs_SOLID))
        if not solids:                      # wire/surface-only bodies are not parts
            if loose is not None and next(explore(sh, TopAbs_FACE), None) is not None:
                loose.append((clean_name(nm), sh, trsf, path, color))
            return
        if color is None:
            for f in explore(sh, TopAbs_FACE):
                color = _color(ct, f)
                break
        leaves.append((nm, sh, trsf, path, color))

    for i in range(1, roots.Length() + 1):
        lab = roots.Value(i)
        walk(lab, XCAFDoc_ShapeTool.GetLocation_s(lab).Transformation(), (), None)
    if not leaves and not loose:
        raise LoadError("No solid bodies were found. The file may hold only surfaces or a mesh; export solids.")

    # One label holding many solids: a multibody export. Treat each solid as a part.
    if len(leaves) == 1:
        nm, sh, t, tree, col = leaves[0]
        solids = list(explore(sh, TopAbs_SOLID))
        if len(solids) > 1:
            leaves = [(f"{nm} BODY", s, t, tree, col) for s in solids]

    own = _label_name(roots.Value(1)) if roots.Length() == 1 else ""
    asm = Assembly(name=clean_name(name or own or Path(path).stem) or "ASSEMBLY", source=str(path), up=native_up(path))
    seen = []                               # (shape, sig, part, motion that lays the part on this shape)
    for nm, sh, t, tree, col in leaves:
        hit, at = next(((p, m) for s, _, p, m in seen if s.IsPartner(sh) and s.Location().IsEqual(sh.Location())), (None, gp_Trsf()))
        cn = clean_name(nm) or "PART"
        if hit is None:
            sig = _signature(sh)
            # The same solid saved twice, under suffixed names or at another place, counts as one part.
            for _, s2, p, _ in seen:
                if p.name == cn and _same(sig, s2):
                    m = _motion(p.shape, sh, max(1e-3 * max(sig[3]), 1e-4))
                    if m is not None:
                        hit, at = p, m
                        break
            if hit is None:
                idx = len(asm.parts)
                hit = Part(id=f"P{idx + 1:03d}", name=cn, shape=sh, volume=sig[0], area=sig[1],
                           size=tuple(round(x, 4) for x in sig[3]), color=col or PALETTE[idx % len(PALETTE)],
                           faces=sum(1 for _ in explore(sh, TopAbs_FACE)))
                hit.category = classify(cn)
                hit.kind = "buy" if hit.category else "make"
                asm.parts.append(hit)
            seen.append((sh, sig, hit, at))
        hit.qty += 1
        asm.instances.append(Instance(hit, t.Multiplied(at), tree))

    # Distinct parts that share a name get a suffix, so BOM rows stay unambiguous.
    dup = Counter(p.name for p in asm.parts)
    n = Counter()
    for p in asm.parts:
        if dup[p.name] > 1:
            n[p.name] += 1
            p.name = f"{p.name} ({n[p.name]})"
    number(asm)
    return asm


def number(asm: Assembly, base: str = ""):
    """Item numbers: made parts first by size, then purchased parts."""
    base = base or re.sub(r"[^A-Z0-9]+", "", "".join(w[0] for w in asm.name.split()) or "A")[:4] or "A"
    order = sorted(asm.parts, key=lambda p: (p.kind == "buy", -p.volume))
    for i, p in enumerate(order, 1):
        p.item = i
        p.number = f"{base}-{i:03d}"
    asm.parts = order
    return base
