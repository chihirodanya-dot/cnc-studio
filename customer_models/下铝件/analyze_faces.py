import os
from collections import Counter, defaultdict

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Torus, GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_SurfaceOfRevolution, GeomAbs_SurfaceOfExtrusion, GeomAbs_OtherSurface
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.BRep import BRep_Tool

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
reader = STEPControl_Reader(); assert reader.ReadFile(os.path.join(base, "lower_finished.step")) == IFSelect_RetDone
reader.TransferRoots(); shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID); solid = exp.Current()

type_names = {GeomAbs_Plane: "Plane", GeomAbs_Cylinder: "Cylinder", GeomAbs_Cone: "Cone", GeomAbs_Torus: "Torus", GeomAbs_BSplineSurface: "BSpline", GeomAbs_BezierSurface: "Bezier", GeomAbs_SurfaceOfRevolution: "Revolution", GeomAbs_SurfaceOfExtrusion: "Extrusion", GeomAbs_OtherSurface: "Other"}

fexp = TopExp_Explorer(solid, TopAbs_FACE)
faces = []
idx = 0
while fexp.More():
    idx += 1
    face = TopoDS.Face(fexp.Current())
    surf = BRepAdaptor_Surface(face, True)
    t = surf.GetType()
    tname = type_names.get(t, str(t))
    props = GProp_GProps(); BRepGProp.SurfaceProperties_s(face, props)
    area = props.Mass()
    bb = Bnd_Box(); BRepBndLib.Add_s(face, bb)
    cmin, cmax = bb.CornerMin(), bb.CornerMax()
    bbv = (cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z())
    info = {"idx": idx, "type": tname, "area": round(area, 2), "bbox": bbv}
    try:
        if t == GeomAbs_Plane:
            pl = surf.Plane(); n = pl.Axis().Direction(); loc = pl.Location()
            info.update({"normal": (round(n.X(), 3), round(n.Y(), 3), round(n.Z(), 3)), "origin": (round(loc.X(), 2), round(loc.Y(), 2), round(loc.Z(), 2))})
        elif t == GeomAbs_Cylinder:
            cy = surf.Cylinder(); ax = cy.Axis(); loc = ax.Location(); d = ax.Direction()
            info.update({"radius": round(cy.Radius(), 3), "axis": (round(d.X(), 3), round(d.Y(), 3), round(d.Z(), 3)), "loc": (round(loc.X(), 2), round(loc.Y(), 2), round(loc.Z(), 2))})
        elif t == GeomAbs_Cone:
            co = surf.Cone(); ax = co.Axis(); d = ax.Direction()
            info.update({"semi_angle": round(co.SemiAngle(), 3), "ref_radius": round(co.RefRadius(), 3), "axis": (round(d.X(), 3), round(d.Y(), 3), round(d.Z(), 3))})
    except Exception as ex:
        info["err"] = str(ex)
    faces.append(info)
    fexp.Next()

print("faces:", len(faces), Counter(f["type"] for f in faces))
print("\n=== cylinder faces ===")
for f in faces:
    if f["type"] == "Cylinder":
        bb = f["bbox"]
        print(f"#{f['idx']:03d} r={f['radius']} axis={f['axis']} area={f['area']} bbox=({bb[0]:.1f},{bb[1]:.1f},{bb[2]:.1f})-({bb[3]:.1f},{bb[4]:.1f},{bb[5]:.1f})")
print("\n=== cone faces ===")
for f in faces:
    if f["type"] == "Cone":
        bb = f["bbox"]
        print(f"#{f['idx']:03d} semi={f.get('semi_angle')} r={f.get('ref_radius')} axis={f.get('axis')} area={f['area']} bbox=({bb[0]:.1f},{bb[1]:.1f},{bb[2]:.1f})-({bb[3]:.1f},{bb[4]:.1f},{bb[5]:.1f})")
print("\n=== other surface types ===")
for f in faces:
    if f["type"] not in ("Plane", "Cylinder", "Cone"):
        bb = f["bbox"]
        print(f"#{f['idx']:03d} type={f['type']} area={f['area']} bbox=({bb[0]:.1f},{bb[1]:.1f},{bb[2]:.1f})-({bb[3]:.1f},{bb[4]:.1f},{bb[5]:.1f})")

print("\n=== planar faces grouped by normal ===")
groups = defaultdict(list)
for f in faces:
    if f["type"] == "Plane":
        n = f["normal"]
        # cardinal rounding
        n2 = tuple(round(v, 1) for v in n)
        groups[n2].append(f)
for n2, lst in sorted(groups.items(), key=lambda kv: -sum(x["area"] for x in kv[1])):
    tot = sum(x["area"] for x in lst)
    print(f"normal={n2} count={len(lst)} area={tot:.1f}")
    if abs(n2[0]) > 0.9 or abs(n2[1]) > 0.5 and abs(n2[2]) < 0.5:
        for f in sorted(lst, key=lambda x: -x["area"])[:25]:
            bb = f["bbox"]
            print(f"   #{f['idx']:03d} n={f['normal']} area={f['area']} bbox=({bb[0]:.2f},{bb[1]:.2f},{bb[2]:.2f})-({bb[3]:.2f},{bb[4]:.2f},{bb[5]:.2f})")
