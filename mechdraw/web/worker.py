"""Reads an uploaded STEP file in its own process: parts list plus a light mesh for the 3D preview."""
from __future__ import annotations

import base64
import gzip
import json
import sys
from pathlib import Path

import numpy as np

from .. import raster
from ..children import end_children_with_me
from ..loader import LoadError
from ..pipeline import inspect


def _edges(shape):
    """Part outlines as line segments, so the preview reads like CAD and not like a triangle mesh."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    from ..loader import explore
    seen, out = set(), []
    for e in explore(shape, TopAbs_EDGE):
        if hash(e) in seen:
            continue
        seen.add(hash(e))
        try:
            c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
            a, b = c.FirstParameter(), c.LastParameter()
            if not (abs(a) < 1e90 and abs(b) < 1e90):
                continue
            p = [c.Value(t) for t in np.linspace(a, b, 2 if c.GetType() == GeomAbs_Line else 17)]
        except Exception:
            continue
        p = [(q.X(), q.Y(), q.Z()) for q in p]
        for q, r in zip(p, p[1:]):
            out += [q, r]
        if len(out) > 40000:
            break
    return np.array(out, np.float32).reshape(-1, 3)


def model(asm):
    b64 = lambda a, t: base64.b64encode(np.ascontiguousarray(a, t).tobytes()).decode()
    parts = []
    for p in asm.parts:
        V, T = raster.mesh(p.shape, 0.004, 0.35)
        parts.append(dict(id=p.id, color=[round(float(c), 3) for c in p.color], v=b64(V, np.float32), t=b64(T, np.uint32),
                          e=b64(_edges(p.shape), np.float32)))
    inst = []
    for i in asm.instances:
        M = raster.matrix(i.trsf)
        inst.append(dict(part=i.part.id, m=[round(float(v), 6) for v in np.vstack([M, [0, 0, 0, 1]]).T.reshape(-1)]))
    return dict(up=asm.up, parts=parts, instances=inst)


def main(folder, name):
    end_children_with_me()
    d = Path(folder)
    print("   20%  Reading the STEP file", file=sys.stderr, flush=True)
    try:
        asm, info = inspect(d / "input.step", name)
    except (LoadError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"   65%  Found {len(asm.parts)} unique parts", file=sys.stderr, flush=True)
    with gzip.open(d / "model.json.gz", "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump(model(asm), f, separators=(",", ":"))
    (d / "parts.json").write_text(json.dumps(info), encoding="utf-8")
    print("  100%  Ready", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
