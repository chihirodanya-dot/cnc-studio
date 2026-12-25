import json
import os

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.gp import gp_Pnt
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location
from shapely.geometry import Polygon
from shapely.ops import unary_union

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"

def load(name):
    r = STEPControl_Reader(); assert r.ReadFile(os.path.join(base, name)) == IFSelect_RetDone
    r.TransferRoots(); return r.OneShape()

rem = load("lower_removed.step")
box = BRepPrimAPI_MakeBox(gp_Pnt(-410, -275, 2.42), gp_Pnt(410, -210, 3.55)).Shape()
com = BRepAlgoAPI_Common(rem, box); com.Build()
caprem = com.Shape()
print("common done", com.IsDone())
# solids count
ex = TopExp_Explorer(caprem, TopAbs_SOLID); ns = 0
while ex.More(): ns += 1; ex.Next()
print("cap-removal solids", ns)
BRepMesh_IncrementalMesh(caprem, 0.05, False, 0.1, True)
polys = []
fex = TopExp_Explorer(caprem, TopAbs_FACE)
while fex.More():
    f = TopoDS.Face(fex.Current()); loc = TopLoc_Location(); tri = BRep_Tool.Triangulation_s(f, loc)
    if tri is not None:
        trsf = loc.Transformation()
        for i in range(1, tri.NbTriangles() + 1):
            t = tri.Triangle(i); pts = []
            for idx in (t.Value(1), t.Value(2), t.Value(3)):
                p = tri.Node(idx).Transformed(trsf); pts.append((p.X(), p.Y()))
            a = abs((pts[1][0] - pts[0][0]) * (pts[2][1] - pts[0][1]) - (pts[2][0] - pts[0][0]) * (pts[1][1] - pts[0][1]))
            if a > 1e-9:
                polys.append(Polygon(pts))
    fex.Next()
u = unary_union(polys)
u = u.buffer(0.01).buffer(-0.01)
geoms = list(u.geoms) if u.geom_type == "MultiPolygon" else [u]
geoms = [g for g in geoms if g.geom_type == "Polygon" and g.area > 0.2]
geoms.sort(key=lambda g: g.bounds[0])
print("S1 plan polygons:", len(geoms), "total area", round(sum(g.area for g in geoms), 2))
out = []
for i, g in enumerate(geoms):
    gs = g.simplify(0.01, preserve_topology=True)
    print(i, "area", round(gs.area, 2), "holes", len(gs.interiors), "bounds", [round(v, 3) for v in gs.bounds], "ext pts", len(gs.exterior.coords))
    for h in gs.interiors:
        hp = Polygon(h); print("   hole area", round(hp.area, 2), "bounds", [round(v, 2) for v in hp.bounds])
    out.append({"area": round(gs.area, 3), "outer": [[round(x, 4), round(y, 4)] for x, y in list(gs.exterior.coords)[:-1]],
                "holes": [[[round(x, 4), round(y, 4)] for x, y in list(r.coords)[:-1]] for r in gs.interiors]})
json.dump({"source": "removed ∩ slab Z 2.42..3.55 (below top chamfers) projected on XY (S1 top-cap removal plan regions, model coordinates)", "polygons": out}, open(os.path.join(base, "s1_wall_regions.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved s1_wall_regions.json")
