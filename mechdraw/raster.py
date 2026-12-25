"""Z-buffer: item visibility for balloons, shaded pictorials, and hidden-line clipping."""
from __future__ import annotations

import io
import math

import numpy as np
from numba import njit
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.IMeshTools import IMeshTools_MeshAlgoType_Delabella, IMeshTools_MeshAlgoType_Watson, IMeshTools_Parameters
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from .loader import bbox, explore


def mesh(shape, rel=0.001, ang=0.12, floor=1e-3):
    """(vertices Nx3, triangles Mx3) in the shape's own coordinates. `floor` is the finest deflection worth having."""
    b = bbox(shape)
    diag = math.dist(b[:3], b[3:]) or 1
    if diag * rel < floor and floor > 1e-3:          # a small part of a big scene
        ang = max(ang, 0.35)
    q = IMeshTools_Parameters()
    q.Deflection, q.Angle, q.Relative = max(diag * rel, floor), ang, False
    q.InParallel = False                             # never in parallel: a forked child would wait for threads that did not survive
    q.MeshAlgo = IMeshTools_MeshAlgoType_Delabella   # twenty times faster on a plate with hundreds of holes
    if BRepMesh_IncrementalMesh(shape, q).GetStatusFlags():
        q.MeshAlgo = IMeshTools_MeshAlgoType_Watson
        BRepMesh_IncrementalMesh(shape, q)
    V, T, base = [], [], 0
    for f in explore(shape, TopAbs_FACE):
        loc = TopLoc_Location()
        t = BRep_Tool.Triangulation_s(TopoDS.Face_s(f), loc)
        if t is None:
            continue
        tr = loc.Transformation()
        n = t.NbNodes()
        P = np.empty((n, 3))
        for i in range(n):
            p = t.Node(i + 1).Transformed(tr)
            P[i] = p.X(), p.Y(), p.Z()
        q = np.array([t.Triangle(i + 1).Get() for i in range(t.NbTriangles())], int).reshape(-1, 3) - 1
        if f.Orientation() == TopAbs_REVERSED:
            q = q[:, ::-1]
        V.append(P)
        T.append(q + base)
        base += n
    if not V:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    return np.vstack(V), np.vstack(T)


def matrix(trsf):
    return np.array([[trsf.Value(i, j) for j in range(1, 5)] for i in range(1, 4)])


def move(V, M):
    return V @ M[:, :3].T + M[:, 3]


@njit(cache=True)
def _fill(X, Y, D, shade, k, Z, ID, S, x0, y0):
    """Rasterise triangles given in pixel units. Slivers still leave their edges, so nothing thin vanishes."""
    H, W = Z.shape
    for t in range(X.shape[0]):
        ax, bx, cx = X[t, 0] - x0, X[t, 1] - x0, X[t, 2] - x0
        ay, by, cy = Y[t, 0] - y0, Y[t, 1] - y0, Y[t, 2] - y0
        az, bz, cz = D[t, 0], D[t, 1], D[t, 2]
        den = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if abs(den) > 1e-9:
            i0, i1 = max(int(np.ceil(min(ax, bx, cx) - .5)), 0), min(int(np.floor(max(ax, bx, cx) - .5)), W - 1)
            j0, j1 = max(int(np.ceil(min(ay, by, cy) - .5)), 0), min(int(np.floor(max(ay, by, cy) - .5)), H - 1)
            for j in range(j0, j1 + 1):
                for i in range(i0, i1 + 1):
                    px, py = i + .5, j + .5
                    u = ((px - ax) * (cy - ay) - (py - ay) * (cx - ax)) / den
                    v = ((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / den
                    if u >= -1e-9 and v >= -1e-9 and u + v <= 1 + 1e-9:
                        z = az + u * (bz - az) + v * (cz - az)
                        if z > Z[j, i]:
                            Z[j, i] = z
                            ID[j, i] = k
                            S[j, i] = shade[t]
        for e in range(3):
            p, q = e, (e + 1) % 3
            x1, y1, z1 = X[t, p] - x0, Y[t, p] - y0, D[t, p]
            x2, y2, z2 = X[t, q] - x0, Y[t, q] - y0, D[t, q]
            n = int(max(abs(x2 - x1), abs(y2 - y1))) + 1
            for s in range(n + 1):
                f = s / n
                i, j = int(x1 + f * (x2 - x1)), int(y1 + f * (y2 - y1))
                if 0 <= i < W and 0 <= j < H:
                    z = z1 + f * (z2 - z1)
                    if z > Z[j, i]:
                        Z[j, i] = z
                        ID[j, i] = k
                        S[j, i] = shade[t]


def depth(V, T, frame, lo, px, W, H):
    """Depth image of one body on a scene's pixel grid, cropped to its own window: (Z, x offset, y offset)."""
    n, r, u = (np.array(a, float) for a in frame)
    x, y, z = (V @ r - lo[0]) / px, (V @ u - lo[1]) / px, V @ n
    x0, y0 = max(int(x.min()) - 2, 0), max(int(y.min()) - 2, 0)
    x1, y1 = min(int(x.max()) + 3, W), min(int(y.max()) + 3, H)
    Z = np.full((y1 - y0, x1 - x0), -np.inf)
    ID, S = np.zeros(Z.shape, np.int64), np.zeros(Z.shape)
    _fill(x[T], y[T], z[T], np.zeros(len(T)), 0, Z, ID, S, float(x0), float(y0))
    return Z, x0, y0


def render(meshes, frame, px):
    """meshes: [(V, T)]. Returns id buffer (-1 = empty), light 0..1, and the origin of pixel (0, 0)."""
    n, r, u = (np.array(a, float) for a in frame)
    lo = np.array([1e18, 1e18])
    hi = -lo
    for V, _ in meshes:
        if len(V):
            q = np.stack([V @ r, V @ u], 1)
            lo, hi = np.minimum(lo, q.min(0)), np.maximum(hi, q.max(0))
    lo = lo - 2 * px
    W, H = (np.ceil((hi - lo) / px).astype(int) + 3)
    Z, S = np.full((H, W), -np.inf), np.zeros((H, W))
    ID = np.full((H, W), -1, np.int64)
    light = n * 0.55 + u * 0.7 - r * 0.45
    light /= np.linalg.norm(light)
    for k, (V, T) in enumerate(meshes):
        if not len(T):
            continue
        N = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        sh = np.clip(np.where(N @ n < 0, -1, 1) * (N @ light), 0, 1)
        _fill(((V @ r - lo[0]) / px)[T], ((V @ u - lo[1]) / px)[T], (V @ n)[T], sh, k, Z, ID, S, 0.0, 0.0)
    return ID, S, lo, Z


def shade_png(ID, S, colors):
    """Soft shaded RGBA picture, light enough for line work to stay legible on top."""
    from PIL import Image
    H, W = ID.shape
    pal = np.array(list(colors) + [(1, 1, 1)])
    c = pal[ID]
    tone = (0.62 + 0.38 * S)[..., None]
    rgb = 0.30 + 0.70 * c * tone
    a = (ID >= 0).astype(float)
    im = np.dstack([np.clip(rgb, 0, 1), a])
    b = io.BytesIO()
    Image.fromarray((im[::-1] * 255).astype(np.uint8), "RGBA").save(b, "PNG")
    return b.getvalue()


def deepest(mask):
    """Pixel furthest from the edge of a mask, and its clearance in pixels."""
    d = np.zeros(mask.shape, int)
    m = np.pad(mask, 1)
    k = 0
    while m.any() and k < 60:
        k += 1
        d[m[1:-1, 1:-1]] = k
        m = m & np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1)
    i = np.unravel_index(np.argmax(d), d.shape)
    return (i[1], i[0]), d[i]
