import json
import os
import time

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE
from OCP.TopoDS import TopoDS
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union, polygonize

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
reader = STEPControl_Reader(); assert reader.ReadFile(os.path.join(base, "lower_finished.step")) == IFSelect_RetDone
reader.TransferRoots(); shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID); solid = exp.Current()
BRepMesh_IncrementalMesh(solid, 0.05, False, 0.1, True)
tris = []
fexp = TopExp_Explorer(solid, TopAbs_FACE)
while fexp.More():
    face = TopoDS.Face(fexp.Current())
    loc = TopLoc_Location(); tri = BRep_Tool.Triangulation_s(face, loc)
    if tri is not None:
        trsf = loc.Transformation()
        for i in range(1, tri.NbTriangles() + 1):
            t = tri.Triangle(i)
            pts = []
            for idx in (t.Value(1), t.Value(2), t.Value(3)):
                p = tri.Node(idx).Transformed(trsf); pts.append((p.X(), p.Y(), p.Z()))
            tris.append(pts)
    fexp.Next()
print("triangles", len(tris))

def slice_at(x0):
    segs = []
    for a, b, c in tris:
        xs = (a[0], b[0], c[0])
        if min(xs) > x0 or max(xs) < x0:
            continue
        pts = []
        for p, q in ((a, b), (b, c), (c, a)):
            if (p[0] - x0) * (q[0] - x0) < 0:
                t = (x0 - p[0]) / (q[0] - p[0])
                pts.append((p[1] + t * (q[1] - p[1]), p[2] + t * (q[2] - p[2])))
            elif abs(p[0] - x0) < 1e-9:
                pts.append((p[1], p[2]))
        # unique
        up = []
        for p in pts:
            if not any(abs(p[0] - q[0]) < 1e-7 and abs(p[1] - q[1]) < 1e-7 for q in up):
                up.append(p)
        if len(up) == 2:
            segs.append(LineString(up))
    if not segs:
        return 0.0, []
    u = unary_union(segs)
    polys = list(polygonize(u))
    return sum(p.area for p in polys), polys

xmin, xmax = -403.496164559, 403.496164559
res = []
t0 = time.time()
for i in range(0, 21):
    x0 = xmin + 5 + (xmax - xmin - 10) * i / 20.0
    area, polys = slice_at(x0)
    res.append((round(x0, 2), round(area, 3), len(polys)))
print("coarse slices:", res, "time", round(time.time() - t0, 1))

# fine scan using only the region where cutouts exist: whole length step 2.5
fine = []
for i in range(1, 323):
    x0 = xmin + (xmax - xmin) * i / 323.0
    area, _ = slice_at(x0)
    fine.append((x0, area))
areas = [a for _, a in fine]
print("fine slices: n", len(fine), "min", round(min(areas), 3), "max", round(max(areas), 3))
# report runs where area < max - 0.05
amax = max(areas)
low = [(x0, a) for x0, a in fine if a < amax - 0.05]
runs = []
for x0, a in low:
    if not runs or x0 - runs[-1][-1][0] > 4.0:
        runs.append([(x0, a)])
    else:
        runs[-1].append((x0, a))
print("dips (area < max-0.05):")
for r in runs:
    print("  x", round(r[0][0], 2), "..", round(r[-1][0], 2), "len", round(r[-1][0] - r[0][0], 2), "min area", round(min(a for _, a in r), 3), "max area", round(max(a for _, a in r), 3))
# save a full-area slice polygon (pick where area==amax)
xbest = max(fine, key=lambda t: t[1])[0]
area, polys = slice_at(xbest)
print("best x", round(xbest, 3), "area", round(area, 4), "polys", len(polys))
polys_sorted = sorted(polys, key=lambda p: -p.area)
out = {"x": xbest, "area": area, "polygons": [{"area": round(p.area, 4), "outer": [[round(x, 4), round(y, 4)] for x, y in list(p.exterior.coords)[:-1]], "holes": [[[round(x, 4), round(y, 4)] for x, y in list(r.coords)[:-1]] for r in p.interiors]} for p in polys_sorted]}
json.dump(out, open(os.path.join(base, "slice_profile.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump({"max_area": amax, "dips": [{"x0": round(r[0][0], 2), "x1": round(r[-1][0], 2), "min_area": round(min(a for _, a in r), 3)} for r in runs]}, open(os.path.join(base, "slice_dips.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved slice_profile.json / slice_dips.json")
