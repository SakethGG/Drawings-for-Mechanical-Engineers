"""Reads files that hold triangles and no solids: STL, OBJ, PLY, 3MF and glTF. Only the CAD Viewer uses them, a drawing needs the solids of a STEP file.

A file is read as it came from somebody else: it never leads to another file, and what does not fit together is a LoadError.
"""
from __future__ import annotations

import base64
import json
import re
import struct
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

import numpy as np
from numba import njit

from .loader import LoadError

SHARP = np.cos(np.radians(32))                   # two triangles that meet at more than this show an edge
MANY = 500                                       # a mesh that falls into more pieces than this is no assembly, it stays one part
BIGGEST = 1 << 30                                # bytes that a packed file may unfold to
TO_MM = dict(micron=1e-3, millimeter=1.0, centimeter=10.0, inch=25.4, foot=304.8, meter=1000.0)
STILL = np.eye(4)


@dataclass
class Mesh:
    """Triangles in coordinates of their own, and every place where they stand: (4x4 matrix without a scale, path as in loader.Instance)."""
    name: str
    V: np.ndarray
    T: np.ndarray
    color: tuple | None = None
    at: list = field(default_factory=lambda: [(STILL, ())])


def read(path):
    """(meshes, unit or "" when the file does not say it, axis that points up)."""
    ending = path.suffix.lower()
    try:
        meshes, unit, up = dict(zip((".stl", ".obj", ".ply", ".3mf", ".glb", ".gltf"), (_stl, _obj, _ply, _3mf, _gltf, _gltf)))[ending](path)
    except LoadError:
        raise
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, struct.error, zipfile.BadZipFile, ElementTree.ParseError) as e:
        raise LoadError(f"The {ending[1:].upper()} file could not be read. It may be damaged, or it is no {ending[1:].upper()} file.") from e
    out = []
    for m in meshes:
        m.V, m.T = np.asarray(m.V, float).reshape(-1, 3), np.asarray(m.T, np.int64).reshape(-1, 3)
        if len(m.T) and (m.T.min() < 0 or m.T.max() >= len(m.V)) or not np.isfinite(m.V).all():
            raise LoadError(f"The {ending[1:].upper()} file is damaged: some of its triangles have no corners.")
        m.V, m.T = weld(m.V, m.T)
        if len(m.T):
            out.append(m)
    if not out:
        raise LoadError("There are no surfaces in this file, so there is nothing to show.")
    return out, unit, up


# ------------------------------------------------------------------ triangles
def same(V):
    """For each point the number of the first one at the same place, up to a millionth of the whole."""
    k = np.round((V - V.min(0)) / (np.ptp(V, axis=0).max() or 1) * (2 ** 20 - 1)).astype(np.int64)
    _, first, at = np.unique(k[:, 0] << 42 | k[:, 1] << 21 | k[:, 2], return_index=True, return_inverse=True)
    return first[at]


def weld(V, T):
    """Joins corners at the same place, which most of these formats write again for every triangle, and drops triangles without an area."""
    if not len(T):
        return V, T
    V = V[T.reshape(-1)]
    at = same(V)
    first, at = np.unique(at, return_inverse=True)
    T = at.reshape(-1, 3)
    return V[first], T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])]


@njit(cache=True)
def _join(n, a, b):
    """The smallest number in the group of each of n things, when a[i] and b[i] belong together."""
    up = np.arange(n)
    for i in range(len(a)):
        x, y = a[i], b[i]
        while up[x] != x:
            up[x] = up[up[x]]
            x = up[x]
        while up[y] != y:
            up[y] = up[up[y]]
            y = up[y]
        if x < y:
            up[y] = x
        else:
            up[x] = y
    for i in range(n):
        up[i] = up[up[i]]                        # its leader is smaller and has its final number already
    return up


def pieces(V, T):
    """The separate bodies of one mesh, the largest first: [(V, T)]. A hollow space belongs to the body around it. Bodies that touch stay apart."""
    group = _join(len(T), *_neighbours(T, len(V)))
    names, which = np.unique(group, return_inverse=True)
    if not 1 < len(names) <= MANY:
        return [(V, T)]
    order = np.argsort(which, kind="stable")
    sets = [T[q] for q in np.split(order, np.cumsum(np.bincount(which))[:-1])]
    lo, hi = np.array([V[t].min((0, 1)) for t in sets]), np.array([V[t].max((0, 1)) for t in sets])
    size = np.linalg.norm(hi - lo, axis=1)
    volume = np.array([np.einsum("ij,ij->i", V[t[:, 0]], np.cross(V[t[:, 1]], V[t[:, 2]])).sum() for t in sets])
    hollow = [volume[i] < 0 and _closed(t) for i, t in enumerate(sets)]
    home = list(range(len(sets)))
    for i in np.nonzero(hollow)[0]:
        slack = 1e-6 * size[i]
        round_ = [j for j in range(len(sets)) if not hollow[j] and (lo[j] <= lo[i] + slack).all() and (hi[j] >= hi[i] - slack).all()]
        if round_:
            home[i] = min(round_, key=lambda j: size[j])
    out = []
    for j in sorted(set(home), key=lambda j: -size[j]):
        t = np.vstack([sets[i] for i in range(len(sets)) if home[i] == j])
        used, at = np.unique(t, return_inverse=True)
        out.append((V[used], at.reshape(-1, 3)))
    return out


def _neighbours(T, n):
    """Pairs of triangles that go on from each other over a common side. Where bodies lie on each other, more than two triangles have the same side. Each body
    has one there in either direction, and is written in one go: so the first in one direction belongs to the first in the other."""
    a, b = T.reshape(-1), T[:, [1, 2, 0]].reshape(-1)
    key = np.minimum(a, b) * n + np.maximum(a, b)
    order = np.lexsort((a > b, key))
    key, back, tri = key[order], (a > b)[order], order // 3
    start = np.nonzero(np.r_[True, key[1:] != key[:-1]])[0]
    many = np.diff(np.r_[start, len(key)])
    even = np.repeat(2 * np.add.reduceat(back.astype(int), start) == many, many)
    half, at = np.repeat(many // 2, many), np.arange(len(key))
    one = np.nonzero(even & ~back)[0]
    rest = np.nonzero(~even & (at > np.repeat(start, many)))[0]          # sides that do not fit: whatever meets there belongs together
    return np.r_[tri[one], tri[rest]], np.r_[tri[one + half[one]], tri[rest - 1]]


def sides(T, n):
    """The sides of all triangles, equal ones next to each other: (number of the side 3t+k, a key for its two corners), sorted by key."""
    a, b = T.reshape(-1), T[:, [1, 2, 0]].reshape(-1)
    key = np.minimum(a, b) * n + np.maximum(a, b)
    order = np.argsort(key, kind="stable")
    return order, key[order]


def _closed(T):
    key = sides(T, int(T.max()) + 1)[1]
    return bool((np.unique(key, return_counts=True)[1] == 2).all())


def shaded(V, T):
    """(V, T, E): the same triangles, but with corners of their own on both sides of an edge, so that it does not look round. E: the edges as pairs of points."""
    n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
    order, key = sides(T, len(V))
    first = np.r_[True, key[1:] != key[:-1]]
    start = np.nonzero(first)[0]
    two = np.diff(np.r_[start, len(key)]) == 2
    p, q = order[start[two]], order[start[two] + 1]
    soft = np.einsum("ij,ij->i", n[p // 3], n[q // 3]) > SHARP
    flat, after = T.reshape(-1), T[:, [1, 2, 0]].reshape(-1)
    drawn = np.r_[order[start[~two]], p[~soft]]                 # open, with more than two triangles, or sharp
    E = np.stack([V[flat[drawn]], V[after[drawn]]], 1).reshape(-1, 3)
    p, q = p[soft], q[soft]
    turn = lambda s: s // 3 * 3 + (s + 1) % 3                   # the next corner of the same triangle
    same = flat[p] == flat[q]
    corner = _join(len(flat), np.r_[p, turn(p)], np.r_[np.where(same, q, turn(q)), np.where(same, turn(q), q)])
    lead, at = np.unique(corner, return_inverse=True)
    return V[flat[lead]], at.reshape(-1, 3), E


def _fans(faces):
    """Triangles from faces with any number of corners."""
    return [(f[0], f[i], f[i + 1]) for f in faces for i in range(1, len(f) - 1)]


# -------------------------------------------------------------------- formats
def _stl(path):
    data = path.read_bytes()
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else -1
    if n >= 0 and len(data) >= 84 + 50 * n and not (data[:5] == b"solid" and b"vertex" in data[:2000]):
        tri = np.frombuffer(data, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("x", "<u2")]), n, 84)
        return [Mesh("", tri["v"].reshape(-1, 3), np.arange(3 * n))], "", "z"
    out = []
    for solid in re.split(rb"(?mi)^\s*solid\b", data)[1:]:      # written as text: may hold several bodies with names
        v = np.array(re.findall(rb"(?i)vertex\s+(\S+)\s+(\S+)\s+(\S+)", solid), dtype="S32").astype(float)
        out.append(Mesh(solid.split(b"\n", 1)[0].decode("utf-8", "replace").strip(), v, np.arange(len(v) // 3 * 3)))
    return out, "", "z"


def _obj(path):
    V, faces, names = [], {}, {"o": "", "g": ""}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            w = line.split()
            if not w:
                continue
            if w[0] == "v":
                V.append((float(w[1]), float(w[2]), float(w[3])))
            elif w[0] == "f":
                at = [int(q.split("/", 1)[0]) for q in w[1:]]
                at = [q - 1 if q > 0 else len(V) + q for q in at]
                faces.setdefault((names["o"], names["g"]), []).append(at)
            elif w[0] in names:
                names[w[0]] = " ".join(w[1:])
    k, groups = 0 if len({o for o, _ in faces}) > 1 else 1, {}          # objects say more than groups, when there are several
    for both, f in faces.items():
        groups.setdefault(both[k] or both[0], []).extend(f)
    V = np.array(V, float).reshape(-1, 3)
    return [Mesh(k, V, np.array(_fans(f), np.int64).reshape(-1, 3)) for k, f in groups.items()], "", "y"


PLY = dict(char="i1", int8="i1", uchar="u1", uint8="u1", short="i2", int16="i2", ushort="u2", uint16="u2", int="i4", int32="i4", uint="u4", uint32="u4", float="f4", float32="f4", double="f8", float64="f8")


def _ply(path):
    data = path.read_bytes()
    end = re.search(rb"end_header\r?\n", data[:1 << 16])
    if not data.startswith(b"ply") or not end:
        raise LoadError("The PLY file could not be read: its first lines are missing.")
    form, parts = "", []                                       # parts: [name, count, [(property, type, type of the count of a list or "")]]
    for w in (line.split() for line in data[:end.start()].decode("latin1").splitlines()):
        if w[:1] == ["format"]:
            form = w[1]
        elif w[:1] == ["element"]:
            parts.append([w[1], int(w[2]), []])
        elif w[:1] == ["property"]:
            parts[-1][2].append((w[4], PLY[w[3]], PLY[w[2]]) if w[1] == "list" else (w[2], PLY[w[1]], ""))
    order, pos = {"binary_little_endian": "<", "binary_big_endian": ">"}.get(form, ""), end.end()
    words, V, F = iter(data[pos:].split()) if not order else None, None, []
    for name, count, props in parts:
        if not any(c for *_, c in props):
            if order:
                t = np.dtype([(p, order + k) for p, k, _ in props])
                rows = np.frombuffer(data, t, count, pos)
                pos += t.itemsize * count
            else:
                rows = np.array([next(words) for _ in range(count * len(props))], dtype="S32").astype(float).reshape(count, len(props))
                rows = {p: rows[:, i] for i, (p, *_) in enumerate(props)}
            if name == "vertex":
                V = np.stack([rows[c] for c in "xyz"], 1).astype(float)
            continue
        if order and len(props) == 1:                          # nearly always: nothing but triangles
            t = np.dtype([("n", order + props[0][2]), ("v", order + props[0][1], 3)])
            if pos + t.itemsize * count <= len(data) and (np.frombuffer(data, t, count, pos)["n"] == 3).all():
                if name == "face":
                    F = np.frombuffer(data, t, count, pos)["v"].astype(np.int64)
                pos += t.itemsize * count
                continue
        rows = []
        for _ in range(count):
            for p, k, c in props:
                if order:
                    n = int(np.frombuffer(data, order + c, 1, pos)[0]) if c else 1
                    pos += np.dtype(c).itemsize if c else 0
                    got = np.frombuffer(data, order + k, n, pos)
                    pos += got.nbytes
                else:
                    got = [next(words) for _ in range(int(next(words)) if c else 1)]
                if c and p in ("vertex_indices", "vertex_index"):
                    rows.append([int(q) for q in got])
        if name == "face":
            F = np.array(_fans(rows), np.int64).reshape(-1, 3)
    if V is None or not len(F):
        raise LoadError("This PLY file holds points and no surfaces, so there is nothing to show.")
    return [Mesh("", V, F)], "", "z"


def _rigid(M):
    """A matrix as (movement and rotation alone, what is left: scale and mirror). A part keeps its size in every place where it stands, so the second belongs to its shape."""
    u, s, vt = np.linalg.svd(M[:3, :3])
    left = vt.T @ np.diag(s) @ vt
    r = u @ vt
    if np.linalg.det(r) < 0:
        r, left = -r, -left
    out = np.eye(4)
    out[:3, :3], out[:3, 3] = r, M[:3, 3]
    return out, left


class _Places:
    """Collects meshes that are used in several places, and gives back one Mesh for each shape."""

    def __init__(self):
        self.found = {}

    def add(self, key, name, V, T, color, M, path):
        r, left = _rigid(M)
        key = (key, tuple(np.round(left, 6).reshape(-1)))
        if key not in self.found:
            T = np.asarray(T, np.int64).reshape(-1, 3)
            self.found[key] = Mesh(name, V @ left.T, T[:, ::-1] if np.linalg.det(left) < 0 else T, color, [])
        self.found[key].at.append((r, path))


def _3mf(path):
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > BIGGEST:
            raise LoadError("This 3MF file is too large when it is unpacked.")
        files, tag = {}, lambda e: e.tag.rsplit("}", 1)[-1]
        inside = lambda e, *names: [c for c in e if tag(c) in names]
        at = lambda e, name: next((v for k, v in e.items() if k.rsplit("}", 1)[-1] == name), None)

        def model(name):
            """One file in the package. Its objects may point to other files in there, never outside."""
            name = name.lstrip("/")
            if name not in files:
                files[name] = ElementTree.fromstring(z.read(name))
            return files[name]
        rels = ElementTree.fromstring(z.read("_rels/.rels")) if "_rels/.rels" in z.namelist() else []
        main = next((r.get("Target") for r in rels if r.get("Type", "").endswith("3dmodel")), "3D/3dmodel.model")
        root, out = model(main), _Places()
        k = TO_MM[root.get("unit", "millimeter")]

        def matrix(text):
            M = np.eye(4)
            if text:
                M[:3, :] = np.array(text.split(), float).reshape(4, 3).T
            return M

        def put(file, number, M, path, depth=0):
            if depth > 30:
                raise LoadError("This 3MF file could not be read: its parts contain each other.")
            res = [o for r in inside(model(file), "resources") for o in r]
            o = next(o for o in res if tag(o) == "object" and o.get("id") == number)
            name = o.get("name") or ""
            for mesh in inside(o, "mesh"):
                V = np.array([[float(v.get(c)) for c in "xyz"] for s in inside(mesh, "vertices") for v in s], float).reshape(-1, 3)
                T = np.array([[int(t.get(c)) for c in ("v1", "v2", "v3")] for s in inside(mesh, "triangles") for t in s], np.int64)
                out.add((file, number), name, V * k, T, self_color(res, o), M, path)
            for n, c in enumerate([c for s in inside(o, "components") for c in s], 1):
                put(at(c, "path") or file, c.get("objectid"), M @ scaled(matrix(c.get("transform"))), path + ((n, name),), depth + 1)

        def scaled(M):
            M[:3, 3] *= k
            return M

        def self_color(res, o):
            base = next((r for r in res if tag(r) == "basematerials" and r.get("id") == o.get("pid")), None)
            if base is None:
                return None
            c = list(base)[int(o.get("pindex") or 0)].get("displaycolor", "")
            return tuple(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)) if re.match(r"#[0-9a-fA-F]{6}", c) else None
        for b in inside(root, "build"):
            for item in b:
                put(at(item, "path") or main, item.get("objectid"), scaled(matrix(item.get("transform"))), ())
    return list(out.found.values()), "mm", "z"


NUMBERS = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
PACKED = ("KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_mesh_quantization")


def _gltf(path):
    data, binary = path.read_bytes(), b""
    if data[:4] == b"glTF":
        pos, j = 12, None
        while pos + 8 <= len(data):
            n, kind = struct.unpack_from("<I4s", data, pos)
            chunk = data[pos + 8:pos + 8 + n]
            j, binary = (json.loads(chunk), binary) if kind == b"JSON" else (j, chunk if kind == b"BIN\0" else binary)
            pos += 8 + n
    else:
        j = json.loads(data)
    if any(x in PACKED[:2] for x in j.get("extensionsRequired", [])):
        raise LoadError("This glTF file is compressed (Draco or meshopt). Export it without compression and try again.")

    def buffer(i):
        uri = j["buffers"][i].get("uri")
        if uri is None:
            return binary
        if not uri.startswith("data:"):                        # never open what a file from somebody else names
            raise LoadError("This glTF file keeps its geometry in a second file. Export it as one file (.glb) and try again.")
        return base64.b64decode(uri.split(",", 1)[1])

    def numbers(i):
        a = j["accessors"][i]
        if "sparse" in a or "bufferView" not in a:
            raise LoadError("This glTF file stores its geometry in a way that cannot be read here. Export it as .glb from another program.")
        view, kind = j["bufferViews"][a["bufferView"]], np.dtype(NUMBERS[a["componentType"]])
        wide = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        raw, start, step = buffer(view["buffer"]), view.get("byteOffset", 0) + a.get("byteOffset", 0), view.get("byteStride") or wide * kind.itemsize
        if start < 0 or a["count"] < 0 or step < wide * kind.itemsize or start + step * (a["count"] - 1) + wide * kind.itemsize > len(raw):
            raise ValueError("outside of the buffer")
        out = np.ndarray((a["count"], wide), kind, raw, start, (step, kind.itemsize))
        return out / np.iinfo(kind).max if a.get("normalized") else out

    def shape(i):
        """(V, T, colour of its largest piece) of one mesh. Lines and points are left out."""
        V, T, base, most, color = [], [], 0, 0, None
        for p in j["meshes"][i]["primitives"]:
            if p.get("mode", 4) not in (4, 5, 6):
                continue
            v = np.asarray(numbers(p["attributes"]["POSITION"]), float)
            t = numbers(p["indices"]).reshape(-1).astype(np.int64) if "indices" in p else np.arange(len(v))
            if p.get("mode", 4) == 4:
                t = t[:len(t) // 3 * 3].reshape(-1, 3)
            else:
                k = np.arange(max(len(t) - 2, 0))
                t = np.stack([t[k], t[k + 1], t[k + 2]], 1) if p["mode"] == 5 else np.stack([np.full(len(k), t[0]), t[k + 1], t[k + 2]], 1)
                if p["mode"] == 5:
                    t[1::2] = t[1::2, ::-1]
            if len(t) > most and "material" in p:
                most = len(t)
                c = j["materials"][p["material"]].get("pbrMetallicRoughness", {}).get("baseColorFactor")
                color = tuple(12.92 * x if x <= .0031308 else 1.055 * x ** (1 / 2.4) - .055 for x in np.clip(c[:3], 0, 1)) if c else None
            V.append(v), T.append(t + base)
            base += len(v)
        return (np.vstack(V), np.vstack(T), color) if V else None

    out, shapes = _Places(), {}

    def put(n, M, path, at, depth=0):
        node = j["nodes"][n]
        if depth > 200:
            raise LoadError("This glTF file could not be read: its parts contain each other.")
        if "matrix" in node:
            M = M @ np.array(node["matrix"], float).reshape(4, 4).T
        else:
            x, y, z, w = node.get("rotation", (0, 0, 0, 1))
            L = np.eye(4)
            L[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) @ np.diag(np.array(node.get("scale", (1, 1, 1)), float))
            L[:3, 3] = node.get("translation", (0, 0, 0))
            M = M @ L
        name, kids = node.get("name") or "", node.get("children", [])
        if "mesh" in node:
            i = node["mesh"]
            if i not in shapes:
                shapes[i] = shape(i)
            if shapes[i]:
                V, T, color = shapes[i]
                out.add(i, j["meshes"][i].get("name") or name, V, T, color, M, path + ((at, name),) if kids else path)
        for k, c in enumerate(kids, 1):
            put(c, M, path + ((at, name),), k, depth + 1)
    nodes = j.get("nodes", [])
    roots = j["scenes"][j.get("scene", 0)].get("nodes", []) if j.get("scenes") else sorted(set(range(len(nodes))) - {c for n in nodes for c in n.get("children", [])})
    for k, n in enumerate(roots, 1):
        put(n, np.diag([1000.0, 1000, 1000, 1]), (), k)        # glTF measures in metres
    return list(out.found.values()), "mm", "y"
