"""The CAD Viewer: every format that it opens, and how a model comes apart."""
import base64
import json
import struct
import zipfile

import numpy as np
import pytest
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Pnt
from OCP.IGESControl import IGESControl_Writer
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopoDS import TopoDS_Compound

from conftest import ROOT
from mechdraw import meshes, viewer
from mechdraw.loader import LoadError
from solids import box, cyl

CORNERS = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
SIDES = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])        # seen from outside, against the clock


def block(size, at=(0, 0, 0)):
    return CORNERS * size + at


def stl(path, *bodies):
    """Binary, as most programs write it. bodies: [(V, T)]"""
    tri = np.vstack([V[T] for V, T in bodies]).astype("<f4")
    rows = np.zeros(len(tri), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("x", "<u2")]))
    rows["v"] = tri
    path.write_bytes(b"solid that is binary all the same".ljust(80) + struct.pack("<I", len(tri)) + rows.tobytes())
    return path


def sizes(m):
    return sorted(tuple(round(x, 3) for x in p["size"]) for p in m["parts"])


def world(m):
    """Lowest and highest corner of everything where it stands."""
    P = {p["id"]: p["V"] for p in m["parts"]}
    A = np.vstack([P[i["part"]] @ M[:3, :3].T + M[:3, 3] for i in m["instances"] for M in [np.array(i["m"]).reshape(4, 4).T]])
    return [round(float(x), 3) for x in (*A.min(0), *A.max(0))]


def compound(*shapes):
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def sheet(x, y, z):
    p = BRepBuilderAPI_MakePolygon()
    for q in ((0, 0), (x, 0), (x, y), (0, y)):
        p.Add(gp_Pnt(*q, z))
    p.Close()
    return BRepBuilderAPI_MakeFace(p.Wire()).Face()


# ------------------------------------------------------------------ triangles
def test_the_bodies_of_an_stl_become_parts(tmp_path):
    hollow = (block(4, (3, 3, 3)), SIDES[:, ::-1])                # a space inside of the first body, so it is no part
    m, info = viewer.read(stl(tmp_path / "x.stl", (block(10), SIDES), hollow, (block((2, 3, 4), (20, 0, 0)), SIDES)), "two bodies")
    assert sizes(m) == [(2, 3, 4), (10, 10, 10)] and [p["name"] for p in m["parts"]] == ["BODY 1", "BODY 2"] and len(m["parts"][0]["T"]) == 24
    assert m["unit"] == "" and info["unique"] == info["instances"] == 2 and not info["drawable"]
    one, _ = viewer.read(stl(tmp_path / "y.stl", (block(10), SIDES)), "My block_2")
    assert [p["name"] for p in one["parts"]] == ["MY BLOCK"]


def test_bodies_that_touch_stay_apart(tmp_path):
    on_top, corner = (block(10, (0, 0, 10)), SIDES), (block(4, (10, 10, 20)), SIDES)      # the first shares a whole face with the block below, the second one corner
    m, _ = viewer.read(stl(tmp_path / "x.stl", (block(10), SIDES), on_top, corner))
    assert sizes(m) == [(4, 4, 4), (10, 10, 10), (10, 10, 10)] and all(len(p["T"]) == 12 for p in m["parts"])


def test_an_stl_as_text_keeps_its_names(tmp_path):
    f = tmp_path / "x.stl"
    f.write_text("".join(f"solid {n}\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {x:e} {y:e} {z:e}\n" for x, y, z in V[t]) + "endloop\nendfacet\n" for t in SIDES) + f"endsolid {n}\n"
                         for n, V in (("base plate", block(5)), ("lid", block(3, (0, 0, 6))))))
    m, _ = viewer.read(f)
    assert [p["name"] for p in m["parts"]] == ["BASE PLATE", "LID"] and sizes(m) == [(3, 3, 3), (5, 5, 5)]


def test_edges_stay_sharp_and_round_things_round(tmp_path):
    V, T = meshes.weld(block(1)[SIDES].reshape(-1, 3), np.arange(36).reshape(-1, 3))
    assert len(V) == 8
    W, U, E = meshes.shaded(V, T)
    assert len(W) == 24 and len(E) == 2 * 12                      # three corners at every corner of a cube, and its twelve edges without the diagonals
    assert np.allclose(W[U], V[T])
    a = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    V = np.array([(np.cos(q), np.sin(q), z) for z in (0, 1) for q in a])
    T = np.array([t for k in range(48) for n in [(k + 1) % 48] for t in ((k, n, 48 + n), (k, 48 + n, 48 + k))])
    W, _, E = meshes.shaded(V, T)
    assert len(W) == 96 and len(E) == 2 * 96                      # an open tube: smooth all around, with a circle at both ends


def test_obj_with_objects_and_faces_of_many_corners(tmp_path):
    f = tmp_path / "x.obj"
    quads = [(1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4)]
    v = lambda V: "".join(f"v {x} {y} {z}\n" for x, y, z in V)
    f.write_text("mtllib ../../secret.mtl\no Housing\n" + v(block(10)) + "".join("f " + " ".join(f"{i}/1/1" for i in q) + "\n" for q in quads)
                 + "o Lid\ng a\n" + v(block(2, (0, 12, 0))) + "g b\n" + "".join("f " + " ".join(str(i - 9) for i in q) + "\n" for q in quads))     # numbers that count from the end
    m, _ = viewer.read(f)
    assert [p["name"] for p in m["parts"]] == ["HOUSING", "LID"] and m["up"] == "y" and world(m) == [0, 0, 0, 10, 14, 10]


@pytest.mark.parametrize("form", ["ascii", "binary_little_endian", "binary_big_endian"])
def test_ply(tmp_path, form):
    V, f, end = block((1, 2, 3)), tmp_path / "x.ply", {"ascii": "", "binary_little_endian": "<", "binary_big_endian": ">"}[form]
    head = f"ply\nformat {form} 1.0\ncomment made by hand\nelement vertex 8\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nelement face 12\nproperty list uchar int vertex_indices\nend_header\n"
    if end:
        data = b"".join(struct.pack(end + "fffB", *p, 200) for p in V) + b"".join(struct.pack(end + "Biii", 3, *map(int, t)) for t in SIDES)
    else:
        data = ("".join("{} {} {} 200\n".format(*p) for p in V) + "".join("3 {} {} {}\n".format(*t) for t in SIDES)).encode()
    f.write_bytes(head.encode() + data)
    assert sizes(viewer.read(f)[0]) == [(1, 2, 3)]


def test_3mf_with_components_in_another_file_of_the_package(tmp_path):
    f, ns = tmp_path / "x.3mf", 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
    mesh = "<mesh><vertices>" + "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in block(1)) + "</vertices><triangles>" + "".join('<triangle v1="{}" v2="{}" v3="{}"/>'.format(*t) for t in SIDES) + "</triangles></mesh>"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/main.model" Id="r" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/main.model", f'<model unit="inch" {ns}><resources><object id="2" name="Pair"><components><component p:path="/3D/o.model" objectid="1"/><component p:path="/3D/o.model" objectid="1" transform="0 1 0 -1 0 0 0 0 1 5 0 0"/>'
                                    '</components></object></resources><build><item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0 10"/></build></model>')
        z.writestr("3D/o.model", f'<model unit="inch" {ns}><resources><basematerials id="5"><base name="red" displaycolor="#FF0000FF"/></basematerials><object id="1" name="Cube" pid="5" pindex="0">{mesh}</object></resources></model>')
    m, info = viewer.read(f)
    assert sizes(m) == [(25.4,) * 3] and info["parts"][0]["qty"] == 2 and info["parts"][0]["name"] == "CUBE" and m["parts"][0]["color"] == [1, 0, 0] and m["unit"] == "mm"
    assert world(m) == [0, 0, 254, 127, 25.4, 279.4] and m["instances"][0]["path"] == [[1, "PAIR"]]


def glb(path, **change):
    V, T = block(1).astype("<f4").tobytes(), SIDES.astype("<u2").tobytes()
    j = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=[0])],
             nodes=[dict(name="Robot", children=[1, 2, 3], translation=[0, 0, 1]), dict(name="Arm", mesh=0), dict(name="Arm", mesh=0, translation=[2, 0, 0], rotation=[0, 0, 2 ** -.5, 2 ** -.5]), dict(name="Long arm", mesh=0, scale=[1, 3, 1])],
             meshes=[dict(primitives=[dict(attributes=dict(POSITION=0), indices=1, material=0)])], materials=[dict(pbrMetallicRoughness=dict(baseColorFactor=[1, 0, 0, 1]))],
             accessors=[dict(bufferView=0, componentType=5126, count=8, type="VEC3"), dict(bufferView=1, componentType=5123, count=36, type="SCALAR")],
             bufferViews=[dict(buffer=0, byteLength=96), dict(buffer=0, byteOffset=96, byteLength=72)], buffers=[dict(byteLength=168)]) | change
    if path.suffix == ".gltf":
        path.write_text(json.dumps(j))
        return path
    head, body = json.dumps(j).encode(), V + T
    head += b" " * (-len(head) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(body)) + struct.pack("<I4s", len(head), b"JSON") + head + struct.pack("<I4s", len(body), b"BIN\0") + body)
    return path


def test_gltf_with_its_tree_and_scales(tmp_path):
    m, info = viewer.read(glb(tmp_path / "x.glb"))
    assert sizes(m) == [(1000, 1000, 1000), (1000, 3000, 1000)] and [p["qty"] for p in info["parts"]] == [2, 1]       # another scale is another part
    assert world(m) == [0, 0, 1000, 2000, 3000, 2000] and m["up"] == "y" and all(i["path"] == [[1, "ROBOT"]] for i in m["instances"]) and m["parts"][0]["color"] == [1, 0, 0]
    inside = base64.b64encode(block(1).astype("<f4").tobytes() + SIDES.astype("<u2").tobytes()).decode()
    assert sizes(viewer.read(glb(tmp_path / "x.gltf", buffers=[dict(byteLength=168, uri="data:application/octet-stream;base64," + inside)]))[0]) == sizes(m)


def test_a_file_never_opens_another_one(tmp_path):
    (tmp_path / "other.bin").write_bytes(block(1).astype("<f4").tobytes() + SIDES.astype("<u2").tobytes())
    with pytest.raises(LoadError, match="second file"):
        viewer.read(glb(tmp_path / "x.gltf", buffers=[dict(byteLength=168, uri="other.bin")]))


@pytest.mark.parametrize("name,data", [
    ("x.stl", b""), ("x.stl", b"hello"), ("x.stl", b"solid a\nvertex 1 2\nendsolid"), ("x.obj", b"v 0 0 0\nf 1 2 3\n"), ("x.obj", b"v a b c\n"), ("x.ply", b"ply\n"), ("x.3mf", b"PK"), ("x.glb", b"glTF\2\0\0\0"), ("x.gltf", b"{}"),
    ("x.ply", b"ply\nformat ascii 1.0\nelement vertex 1\nproperty float x\nproperty float y\nproperty float z\nend_header\n1 2 3\n"), ("x.igs", b"nothing"), ("x.brep", b"nothing"), ("x.step", b"ISO-10303-21;\n")])
def test_damaged_files_are_refused_with_a_reason(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(LoadError) as e:
        viewer.read(tmp_path / name)
    assert len(str(e.value)) > 20


def test_gltf_that_points_out_of_its_data(tmp_path):
    for count in (9999, -5):
        with pytest.raises(LoadError):
            viewer.read(glb(tmp_path / "x.glb", accessors=[dict(bufferView=0, componentType=5126, count=count, type="VEC3"), dict(bufferView=1, componentType=5123, count=36, type="SCALAR")]))


# --------------------------------------------------------- the geometry kernel
def test_step_keeps_its_tree(tmp_path):
    m, info = viewer.read(ROOT / "examples" / "bearing_unit.step", "Bearing unit")
    assert info["drawable"] and len(m["instances"]) == info["instances"] and {p["id"] for p in m["parts"]} == {p["id"] for p in info["parts"]} and m["unit"] == "mm"
    assert all(i["path"] for i in m["instances"])


@pytest.mark.parametrize("mode", [0, 1])
def test_iges_of_solids_and_of_bare_surfaces(tmp_path, mode):
    w = IGESControl_Writer("MM", mode)                            # 0: every face on its own, as many programs write it
    w.AddShape(compound(box(10, 20, 30), cyl(8, 40, (50, 0, 0))))
    w.ComputeModel()
    assert w.Write(str(tmp_path / "x.igs"))
    m, info = viewer.read(tmp_path / "x.igs", "two")
    assert [tuple(round(x) for x in s) for s in sizes(m)] == [(8, 8, 40), (10, 20, 30)] and not info["drawable"]


def test_brep(tmp_path):
    assert BRepTools.Write_s(compound(box(10, 20, 30), cyl(8, 40, (50, 0, 0))), str(tmp_path / "x.brep"))
    m, info = viewer.read(tmp_path / "x.brep")
    assert len(m["parts"]) == 2 and m["unit"] == "" and not info["drawable"]


def test_surfaces_are_shown_next_to_solids_and_alone(tmp_path):
    def step(name, *shapes):
        w = STEPControl_Writer()
        for s in shapes:
            w.Transfer(s, STEPControl_AsIs)
        w.Write(str(tmp_path / name))
        return tmp_path / name
    m, info = viewer.read(step("both.step", box(10, 20, 30), sheet(50, 60, -5)))
    assert sizes(m) == [(10, 20, 30), (50, 60, 0)] and info["drawable"] and [p["id"] for p in info["parts"]] == ["P001"]       # a drawing counts only the solid, so the numbers have to agree
    m, info = viewer.read(step("open.step", sheet(50, 60, 0)))
    assert sizes(m) == [(50, 60, 0)] and not info["drawable"] and info["unique"] == 1


# --------------------------------------------------------------------- apart
def test_a_model_comes_apart_along_its_screw():
    parts = {"plate": (block((40, 40, 5), (-20, -20, 0)), SIDES), "lid": (block((40, 40, 5), (-20, -20, 5)), SIDES), "screw": (block((6, 6, 12), (-3, -3, 1)), SIDES)}
    off = np.array(viewer.apart(parts, [(k, np.eye(4)) for k in parts], {"screw": "screw"}))
    assert np.abs(off[:, :2]).max() < 1e-6 and len(set(np.round(off[:, 2], 3))) == 3       # all three move along z only, each by its own way
    assert viewer.apart(parts, [("lid", np.eye(4))], {}) is None and viewer.apart(parts, [("lid", np.eye(4))] * (viewer.MOST + 1), {}) is None


def test_a_dense_mesh_gets_lighter_for_planning():
    u, v = np.meshgrid(np.linspace(0, np.pi, 120), np.linspace(0, 2 * np.pi, 120))
    V = np.stack([np.sin(u) * np.cos(v), np.sin(u) * np.sin(v), np.cos(u)], -1).reshape(-1, 3) * 50
    k = (np.arange(119)[:, None] * 120 + np.arange(119)).reshape(-1)
    T = np.vstack([np.stack([k, k + 1, k + 121], 1), np.stack([k, k + 121, k + 120], 1)])
    W, U = viewer._lighter(V, T)
    assert 100 < len(U) <= viewer.LIGHT < len(T) and np.allclose(np.ptp(W[U].reshape(-1, 3), axis=0), 100, atol=5)


def test_what_the_page_says_about_other_files():
    assert not viewer.refused("A.STEP") and not viewer.refused("b.stl")
    assert "SolidWorks files (.sldprt)" in viewer.refused("gear.SLDPRT") and "STEP" in viewer.refused("gear.sldprt") and "STL" in viewer.refused("notes.txt")
