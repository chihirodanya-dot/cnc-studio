import json
import os
import time

from OCP.gp import gp_Pnt, gp_Vec
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.STEPControl import STEPControl_Reader, STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_SHELL
from OCP.TopoDS import TopoDS
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.ShapeFix import ShapeFix_Shape
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from shapely.geometry import Polygon
import shapely

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
part_path = os.path.join(base, "lower_finished.step")

def shape_props(shape):
    bb = Bnd_Box(); BRepBndLib.Add_s(shape, bb)
    cmin, cmax = bb.CornerMin(), bb.CornerMax()
    props = GProp_GProps(); BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass(), (cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z())

def iter_solids(shape):
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    out = []
    while exp.More():
        out.append(exp.Current()); exp.Next()
    return out

reader = STEPControl_Reader()
assert reader.ReadFile(part_path) == IFSelect_RetDone
reader.TransferRoots()
part = reader.OneShape()
pvol, pb = shape_props(part)
print("part volume cm3", round(pvol / 1000, 3), "bbox", [round(v, 3) for v in pb])

prof = json.load(open(os.path.join(base, "lower_profile.json"), encoding="utf-8"))
g = prof["polygons"][0]
outer = g["outer"]
print("profile points", len(outer), "area", prof["area_mm2"])
# normalize: lower_profile.json has local coords (Y - ymin, Z - zmin)
# model bounds from projection: Ymin=-260.699378985, Zmin=-9.544999999999
YMIN = -260.699378985
ZMIN = -9.544999999999
poly = Polygon([(y + YMIN, z + ZMIN) for y, z in outer])
print("poly valid", poly.is_valid, "area model", round(poly.area, 4), "bounds", poly.bounds)
simp = poly.simplify(0.004, preserve_topology=True)
print("simplified pts", len(simp.exterior.coords), "area", round(simp.area, 4), "delta", round(simp.area - poly.area, 4))
pts = list(simp.exterior.coords)[:-1]
# ensure CCW in (Y,Z)
if simp.exterior.is_ccw is False:
    pts = list(reversed(pts))

x0, x1 = pb[0], pb[3]
dx = x1 - x0

mp = BRepBuilderAPI_MakePolygon()
for y, z in pts:
    mp.Add(gp_Pnt(x0, y, z))
mp.Close()
wire = mp.Wire()
mf = BRepBuilderAPI_MakeFace(wire)
face = mf.Face()
prism = BRepPrimAPI_MakePrism(face, gp_Vec(dx, 0, 0))
stock = prism.Shape()
try:
    u = ShapeUpgrade_UnifySameDomain(stock, True, True, True)
    u.Build()
    stock2 = u.Shape()
    sv2 = shape_props(stock2)[0]
    if abs(sv2 - shape_props(stock)[0]) < 1:
        stock = stock2
except Exception as ex:
    print("unify failed", ex)
svol, sb = shape_props(stock)
print("stock volume cm3", round(svol / 1000, 3), "bbox", [round(v, 3) for v in sb], "solids", len(iter_solids(stock)))
print("expected stock volume cm3 ~", round(poly.area * dx / 1000, 3))

writer = STEPControl_Writer()
writer.Transfer(stock, STEPControl_AsIs)
print("write stock", writer.Write(os.path.join(base, "lower_stock.step")))

# boolean cut
t0 = time.time()
cut = BRepAlgoAPI_Cut(stock, part)
cut.Build()
print("cut done", cut.IsDone(), "elapsed", round(time.time() - t0, 2))
removed = cut.Shape()
rvol, rb = shape_props(removed)
print("removed volume cm3", round(rvol / 1000, 4), "bbox", [round(v, 3) for v in rb], "solids", len(iter_solids(removed)))
print("check: stock - part =", round((svol - pvol) / 1000, 4), "removed =", round(rvol / 1000, 4), "diff mm3", round(svol - pvol - rvol, 2))

# common volume to validate containment
try:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    com = BRepAlgoAPI_Common(stock, part); com.Build()
    cvol, _ = shape_props(com.Shape())
    print("common vol cm3", round(cvol / 1000, 3), "part vol cm3", round(pvol / 1000, 3), "missing mm3", round(pvol - cvol, 2))
except Exception as ex:
    print("common check failed", ex)

# simplify removed shape before writing/listing
try:
    u2 = ShapeUpgrade_UnifySameDomain(removed, True, True, True); u2.Build()
    removed_u = u2.Shape()
    if len(iter_solids(removed_u)) >= 1:
        removed = removed_u
except Exception as ex:
    print("unify removed failed", ex)
writer2 = STEPControl_Writer()
writer2.Transfer(removed, STEPControl_AsIs)
print("write removed", writer2.Write(os.path.join(base, "lower_removed.step")))

solids = iter_solids(removed)
rows = []
for sol in solids:
    v, b = shape_props(sol)
    rows.append((v, b))
rows.sort(key=lambda t: -t[0])
print("removed solids:", len(rows))
for i, (v, b) in enumerate(rows):
    print(f"  #{i:02d} vol={v:.1f}mm3 size=({b[3]-b[0]:.2f},{b[4]-b[1]:.2f},{b[5]-b[2]:.2f}) x=[{b[0]:.2f},{b[3]:.2f}] y=[{b[1]:.2f},{b[4]:.2f}] z=[{b[2]:.2f},{b[5]:.2f}]")

json.dump({
    "part_volume_cm3": round(pvol / 1000, 4), "stock_volume_cm3": round(svol / 1000, 4),
    "removed_volume_cm3": round(rvol / 1000, 5), "removed_mm3": round((svol - pvol) / 1000, 5) * 0 + round(rvol, 2),
    "stock_removed_volume_mm3": round(rvol, 2),
    "profile_area_mm2": round(poly.area, 4), "length_mm": round(dx, 4),
    "stock_bbox": sb, "part_bbox": pb,
    "removed_solids": [
        {"vol_mm3": round(v, 2), "bbox": [round(x, 3) for x in b], "size": [round(b[3]-b[0], 3), round(b[4]-b[1], 3), round(b[5]-b[2], 3)]}
        for v, b in rows
    ],
}, open(os.path.join(base, "diff_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved lower_stock.step, lower_removed.step, diff_summary.json")
