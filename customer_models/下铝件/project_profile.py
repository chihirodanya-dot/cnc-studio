import json
import os
import sys
import time
from collections import Counter

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from shapely.geometry import Polygon
from shapely.ops import unary_union

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
path = os.path.join(base, "lower_finished.step")
reader = STEPControl_Reader()
assert reader.ReadFile(path) == IFSelect_RetDone
reader.TransferRoots()
shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID)
solid = exp.Current()
exp.Next()

t0 = time.time()
BRepMesh_IncrementalMesh(solid, 0.2, False, 0.15, True)
print("meshed in", round(time.time() - t0, 2), "s")
fexp = TopExp_Explorer(solid, TopAbs_FACE)
polys = []
tri_count = 0
face_count = 0
while fexp.More():
    face = TopoDS.Face(fexp.Current())
    face_count += 1
    loc = TopLoc_Location()
    tri = BRep_Tool.Triangulation_s(face, loc)
    if tri is not None:
        trsf = loc.Transformation()
        rev = face.Orientation() == TopAbs_REVERSED
        n = tri.NbTriangles()
        for i in range(1, n + 1):
            t = tri.Triangle(i)
            i1, i2, i3 = (t.Value(1), t.Value(2), t.Value(3))
            if rev:
                i2, i3 = i3, i2
            pts = []
            for idx in (i1, i2, i3):
                p = tri.Node(idx).Transformed(trsf)
                pts.append((p.Y(), p.Z()))
            # projected area
            area2 = abs((pts[1][0] - pts[0][0]) * (pts[2][1] - pts[0][1]) - (pts[2][0] - pts[0][0]) * (pts[1][1] - pts[0][1]))
            if area2 > 1e-12:
                polys.append(Polygon(pts))
                tri_count += 1
    fexp.Next()
print("faces", face_count, "projected triangles", len(polys))
t0 = time.time()
u = unary_union(polys)
print("union type", u.geom_type, "area", round(u.area, 3), "time", round(time.time() - t0, 2))
# clean up tiny slivers from meshing tolerance
u2 = u.buffer(0.01).buffer(-0.01)
geoms = list(u2.geoms) if u2.geom_type == "MultiPolygon" else [u2]
geoms = [g for g in geoms if g.geom_type == "Polygon" and g.area > 0.5]
geoms.sort(key=lambda g: -g.area)
print("polygons:", len(geoms), "total area (after 0.01 closing):", round(sum(g.area for g in geoms), 3))
for i, g in enumerate(geoms[:10]):
    print(i, "area", round(g.area, 3), "holes", len(g.interiors), "bounds", [round(v, 3) for v in g.bounds], "npts", len(g.exterior.coords))
    for j, ring in enumerate(g.interiors):
        rp = Polygon(ring)
        print("   hole", j, "area", round(rp.area, 3), "bounds", [round(v, 3) for v in rp.bounds])

# Normalise to local stock (Y0,Z0 at min of bbox) for extrusion module and save
allb = unary_union(geoms).bounds if geoms else None
print("bounds all", allb)
ymin, zmin = allb[0], allb[1]
out = {
    "source": "projection of lower_finished.step onto YZ plane (union of all X slices) = reconstructed raw extrusion silhouette",
    "bounds_model": [allb[0], allb[1], allb[2], allb[3]],
    "area_mm2": round(sum(g.area for g in geoms), 4),
    "polygons": [
        {
            "area": round(g.area, 4),
            "outer": [[round(y - ymin, 4), round(z - zmin, 4)] for y, z in list(g.exterior.coords)[:-1]],
            "holes": [[[round(y - ymin, 4), round(z - zmin, 4)] for y, z in list(ring.coords)[:-1]] for ring in g.interiors],
        }
        for g in geoms
    ],
}
with open(os.path.join(base, "lower_profile.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("saved lower_profile.json", "normalised min/bounds", ymin, zmin)
print("NOTE: projection components should be merged into one profile if they touch; shapely may show multiple if separated")
