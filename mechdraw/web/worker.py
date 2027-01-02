"""Reads an uploaded file in its own process: parts list plus a light mesh for the 3D preview and the CAD Viewer.

    python -m mechdraw.web.worker FOLDER draw NAME       a STEP file to draw: writes model.json.gz and parts.json
    python -m mechdraw.web.worker FOLDER view NAME       the same for any file that the CAD Viewer opens
    python -m mechdraw.web.worker FOLDER apart           finds out how the model comes apart: writes explode.json
"""
from __future__ import annotations

import base64
import gzip
import json
import sys
from pathlib import Path

import numpy as np

from .. import viewer
from ..children import end_children_with_me
from ..files import put_in_place
from ..loader import LoadError, load_step
from ..pipeline import facts


def packed(m):
    """The same with the numbers as text, for JSON."""
    b64 = lambda a, t: base64.b64encode(np.ascontiguousarray(a, t).tobytes()).decode()
    return m | dict(parts=[{k: v for k, v in p.items() if k not in "VTE"} | dict(v=b64(p["V"], np.float32), t=b64(p["T"], np.uint32), e=b64(p["E"], np.float32)) for p in m["parts"]])


def source(d):
    """The file that was uploaded."""
    return next(f for f in sorted(d.glob("input.*")) if f.suffix in viewer.FORMATS)


def read(d, name, view):
    print("   20%  Reading the file" if view else "   20%  Reading the STEP file", file=sys.stderr, flush=True)
    try:
        if view:
            m, info = viewer.read(source(d), name)
        else:
            loose = []
            asm = load_step(source(d), name, loose)
            if not asm.parts:
                raise LoadError("No solid bodies were found. The file may hold only surfaces or a mesh; export solids. The CAD Viewer can show it as it is.")
            m, info = None, facts(asm)
    except (LoadError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"   65%  Found {info['unique']} unique parts", file=sys.stderr, flush=True)
    with gzip.open(d / "model.json.gz", "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump(packed(m or viewer.of_assembly(asm, loose)), f, separators=(",", ":"))
    (d / "parts.json").write_text(json.dumps(info), encoding="utf-8")
    print("  100%  Ready", file=sys.stderr, flush=True)
    return 0


def apart(d):
    with gzip.open(d / "model.json.gz", "rt", encoding="utf-8") as f:
        m = json.load(f)
    numbers = lambda s, t: np.frombuffer(base64.b64decode(s), t).reshape(-1, 3)
    parts = {p["id"]: (numbers(p["v"], np.float32).astype(float), numbers(p["t"], np.uint32).astype(int)) for p in m["parts"]}
    kinds = {p["id"]: p.get("category", "") for p in json.loads((d / "parts.json").read_text(encoding="utf-8"))["parts"]}
    off = viewer.apart(parts, [(i["part"], np.array(i["m"]).reshape(4, 4).T) for i in m["instances"]], kinds)
    t = d / "explode.json.tmp"
    t.write_text(json.dumps(dict(offsets=off)), encoding="utf-8")
    put_in_place(t, d / "explode.json")
    return 0


def main(folder, task, name=""):
    end_children_with_me()
    return apart(Path(folder)) if task == "apart" else read(Path(folder), name, task == "view")


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
