"""Reads any file that the CAD Viewer opens, for looking at it only. What the page needs of a model is made here: meshes, edges, names, places, and how it comes apart.

STEP, IGES and BREP go through the geometry kernel (loader.py), files with triangles through meshes.py. Nothing here is used for a drawing.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

from . import explode, meshes, raster
from .loader import PALETTE, LoadError, clean_name, explore, load_step

SOLID = {".step": "STEP", ".stp": "STEP", ".iges": "IGES", ".igs": "IGES", ".brep": "BREP", ".brp": "BREP"}
MESH = {".stl": "STL", ".obj": "OBJ", ".ply": "PLY", ".3mf": "3MF", ".glb": "glTF", ".gltf": "glTF"}
FORMATS = SOLID | MESH
NATIVE = {"sldprt": "SolidWorks", "sldasm": "SolidWorks", "ipt": "Inventor", "iam": "Inventor", "f3d": "Fusion", "f3z": "Fusion", "catpart": "CATIA", "catproduct": "CATIA",
          "prt": "", "asm": "", "par": "Solid Edge", "psm": "Solid Edge", "fcstd": "FreeCAD", "3dm": "Rhino", "skp": "SketchUp", "dwg": "AutoCAD", "dxf": "AutoCAD",
          "x_t": "Parasolid", "x_b": "Parasolid", "jt": "", "sat": "ACIS"}
LINES = 300_000                                  # points of edges in one file of triangles. A scanned surface has nothing but edges, and shows none
LIGHT = 2500                                     # triangles that are enough to find out how a part comes out
MOST = 600                                       # with more parts than this it takes too long to find out


def refused(name):
    """Why a file with this name cannot be opened, or nothing."""
    ending = Path(name).suffix.lower()
    if ending in FORMATS:
        return ""
    own = NATIVE.get(ending[1:])
    if own is not None:
        return f"The CAD Viewer cannot read {f'{own} files ({ending})' if own else f'{ending} files'}. Export the model as STEP in {own or 'its CAD program'}, and open that file here."
    return f"The CAD Viewer opens {', '.join(dict.fromkeys(FORMATS.values()))} files."


def _meshed(shape):
    """(V, T, E) of a body from the geometry kernel. E: its edges as pairs of points. They run along the mesh, so that no line dips into a round face.
    Where a round face meets itself there is no edge."""
    V, T, face = raster.mesh(shape, 0.002, 0.2, faces=True)
    if not len(T):
        return V, T, np.zeros((0, 3))
    order, key = meshes.sides(T, len(V))                 # every face has corners of its own, so a side with one triangle lies on its border
    first = np.nonzero(np.r_[True, key[1:] != key[:-1]])[0]
    rim = order[first[np.diff(np.r_[first, len(key)]) == 1]]
    a, b, face = T.reshape(-1)[rim], T[:, [1, 2, 0]].reshape(-1)[rim], face[rim // 3]
    at = meshes.same(V)
    lo, hi = np.minimum(at[a], at[b]), np.maximum(at[a], at[b])
    _, one, pair, n = np.unique(lo * len(V) + hi, return_index=True, return_inverse=True, return_counts=True)
    other = np.zeros(len(one), bool)
    np.logical_or.at(other, pair, face != face[one][pair])
    one = one[((n == 1) | other) & (lo[one] != hi[one])]
    return V, T, np.stack([V[a[one]], V[b[one]]], 1).reshape(-1, 3)


def _sewn(shape):
    """The connected surfaces of a body without a solid: [(shape, number of a face in it)]. IGES files often hold every face on its own."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL
    sew = BRepBuilderAPI_Sewing(0.02)
    faces = list(explore(shape, TopAbs_FACE))
    for f in faces:
        sew.Add(f)
    try:
        sew.Perform()
        whole = sew.SewedShape()
    except Exception:                                    # OCC gives up on some surfaces. They can still be shown
        return [shape]
    if whole is None or whole.IsNull():
        return [shape]
    shells = list(explore(whole, TopAbs_SHELL))
    used = {hash(f) for s in shells for f in explore(s, TopAbs_FACE)}
    out = shells + [f for f in explore(whole, TopAbs_FACE) if hash(f) not in used]
    return out if 1 < len(out) <= meshes.MANY else [shape]


def _part(id, name, color, V, T, E, **more):
    size = np.ptp(V[np.unique(T)], axis=0) if len(T) else np.zeros(3)
    return dict(id=id, name=name, color=[round(float(c), 3) for c in color], size=[round(float(x), 4) for x in size], V=V, T=T, E=E) | more


def _place(part, M, path=()):
    return dict(part=part, m=[round(float(v), 6) for v in np.asarray(M, float).T.reshape(-1)], path=[list(p) for p in path])


def of_assembly(asm, loose=()):
    """What the page shows of an assembly of solids. loose: bodies without a solid, see loader.load_step."""
    full = lambda t: np.vstack([raster.matrix(t), [0, 0, 0, 1]])
    parts = []
    for p in asm.parts:
        parts.append(_part(p.id, p.name, p.color, *_meshed(p.shape)))
    places = [_place(i.part.id, full(i.trsf), i.path) for i in asm.instances]
    if not asm.parts and len(loose) == 1:
        name, shape, trsf, path, color = loose[0]
        bodies = _sewn(shape)
        loose = [(f"{name or asm.name} BODY {k}" if len(bodies) > 1 else name or asm.name, b, trsf, path, color) for k, b in enumerate(bodies, 1)]
    for k, (name, shape, trsf, path, color) in enumerate(loose, 1):
        V, T, E = _meshed(shape)
        if len(T):
            parts.append(_part(f"S{k:03d}", name or "SURFACE", color or PALETTE[len(parts) % len(PALETTE)], V, T, E, loose=True))
            places.append(_place(f"S{k:03d}", full(trsf), path))
    if not parts:
        raise LoadError("There are no surfaces in this file, so there is nothing to show.")
    return dict(up=asm.up, unit="mm", parts=parts, instances=places)


def of_mesh(path, name):
    found, unit, up = meshes.read(path)
    whole = clean_name(name) or "MODEL"
    bodies = []                                          # (name, V, T, colour, places)
    for m in found:
        own = clean_name(m.name)
        split = meshes.pieces(m.V, m.T) if len(found) == 1 or path.suffix.lower() == ".stl" else [(m.V, m.T)]
        for k, (V, T) in enumerate(split, 1):
            bodies.append((f"{own or 'BODY'} {k}" if len(split) > 1 else own or whole, V, T, m.color, m.at))
    dup, n, parts, places = Counter(b[0] for b in bodies), Counter(), [], []
    lines = 0
    for k, (own, V, T, color, at) in enumerate(bodies, 1):
        if dup[own] > 1:
            n[own] += 1
            own = f"{own} ({n[own]})"
        V, T, E = meshes.shaded(V, T)
        lines += len(E)
        parts.append(_part(f"P{k:03d}", own, color or PALETTE[(k - 1) % len(PALETTE)], V, T, E))
        places += [_place(f"P{k:03d}", M, [(i, clean_name(q) or "GROUP") for i, q in path_]) for M, path_ in at]
    if lines > LINES:
        for p in parts:
            p["E"] = p["E"][:0]
    return dict(up=up, unit=unit, parts=parts, instances=places)


def read(path, name=""):
    """(what the page shows, facts about it in the form of pipeline.inspect). drawable: whether a set of drawings can be made of this file."""
    path = Path(path)
    if path.suffix.lower() in MESH:
        m, asm = of_mesh(path, name), None
    else:
        from .pipeline import facts
        loose = []
        asm = load_step(path, name, loose)
        m = of_assembly(asm, loose)
        if path.suffix.lower() in (".brep", ".brp"):
            m["unit"] = ""                               # the format has no place for it
    if asm and asm.parts:
        info = facts(asm)
    else:
        qty = Counter(i["part"] for i in m["instances"])
        info = dict(name=(asm.name if asm else clean_name(name)) or "MODEL", instances=len(m["instances"]), unique=len(m["parts"]),
                    parts=[dict(id=p["id"], item=k, name=p["name"], qty=qty[p["id"]], size=[round(x, 2) for x in p["size"]],
                                color="#%02x%02x%02x" % tuple(int(c * 255) for c in p["color"])) for k, p in enumerate(m["parts"], 1)])
    return m, info | dict(drawable=bool(asm and asm.parts) and SOLID.get(path.suffix.lower()) == "STEP")


# ------------------------------------------------------------- taking it apart
def _lighter(V, T):
    """A rough copy for planning, when a mesh has very many triangles: corners move to the next point of a grid."""
    for n in (60, 40, 25, 16, 10):
        if len(T) <= LIGHT:
            break
        lo, step = V.min(0), (np.ptp(V, axis=0).max() or 1) / n
        _, first, at = np.unique(np.round((V - lo) / step).astype(int), axis=0, return_index=True, return_inverse=True)
        t = at.reshape(-1)[T]
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])]
        if not len(t):
            break
        V, T = V[first], t[np.unique(np.sort(t, 1), axis=0, return_index=True)[1]]
    return V, T


def apart(parts, instances, kinds):
    """How far each instance moves when the model is taken apart, in the order in which it really comes apart: [[x, y, z]], or nothing when that takes too long.

    parts: {id: (V, T)}. instances: [(id, 4x4 matrix)]. kinds: {id: category of a bought part, see loader.STANDARD}."""
    if not 1 < len(instances) <= MOST:
        return None
    rough = {k: _lighter(V, T) for k, (V, T) in parts.items()}
    bodies = []
    for id, M in instances:
        V, T = rough[id]
        axis = None
        if kinds.get(id) in ("screw", "pin", "nut", "insert", "rivet"):
            d = np.maximum(np.ptp(V, axis=0), 1e-9)      # a turned part is equally wide across its axis
            axis = int(np.argmax(np.abs(M[:3, min(range(3), key=lambda a: abs(np.log(d[a - 1] / d[a - 2])))])))
        bodies.append((V @ M[:3, :3].T + M[:3, 3], T, id, axis))
    return np.round(explode.plan(bodies)[0], 4).tolist()
