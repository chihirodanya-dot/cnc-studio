"""Export the finished 下铝件 B-rep as triangle meshes in S1 (top) and S2 (+Y side, flipped) setup-local coordinates for the web 3D view."""
import json
import os

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "customer_models", "下铝件")
XMIN, YMIN, ZMAX = -403.496164559, -260.699378985, 4.1250001
YMAX = YMIN + 40.70  # -219.999378985
src = os.path.join(BASE, "lower_finished.step")

reader = STEPControl_Reader()
assert reader.ReadFile(src) == IFSelect_RetDone
reader.TransferRoots()
shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID)
solid = exp.Current()
BRepMesh_IncrementalMesh(solid, 0.15, False, 0.2, True)
pts_model = []
fexp = TopExp_Explorer(solid, TopAbs_FACE)
while fexp.More():
    face = TopoDS.Face(fexp.Current())
    loc = TopLoc_Location()
    tri = BRep_Tool.Triangulation_s(face, loc)
    if tri is not None:
        trsf = loc.Transformation()
        for i in range(1, tri.NbTriangles() + 1):
            t = tri.Triangle(i)
            for idx in (t.Value(1), t.Value(2), t.Value(3)):
                p = tri.Node(idx).Transformed(trsf)
                pts_model.append((p.X(), p.Y(), p.Z()))
    fexp.Next()

tri_count = len(pts_model) // 3
for setup, fn, tf, desc in (
    ("S1", "finished_mesh_s1.json", lambda x, y, z: (x - XMIN, y - YMIN, z - ZMAX),
     "S1 setup-local: X=x-XMIN, Y=y-YMIN, Z=z-ZMAX (Z=0 is top cap face)"),
    ("S2", "finished_mesh_s2.json", lambda x, y, z: (x - XMIN, ZMAX - z, y - YMAX),
     "S2 setup-local: X=x-XMIN, Y=ZMAX-z, Z=y-YMAX (after flipping +Y side up)"),
):
    positions = []
    for x, y, z in pts_model:
        a, b, c = tf(x, y, z)
        positions.extend([round(a, 3), round(b, 3), round(c, 3)])
    out = os.path.join(BASE, "nc", fn)
    data = {
        "source": "lower_finished.step (B-rep tessellation)",
        "setup": setup,
        "coordinate_system": desc,
        "deflection_mm": 0.15,
        "triangles": tri_count,
        "positions": positions,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("saved", out, "triangles", tri_count, "floats", len(positions), "bytes", os.path.getsize(out))
