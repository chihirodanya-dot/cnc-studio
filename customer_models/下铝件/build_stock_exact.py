import os
import time
from OCP.STEPControl import STEPControl_Reader, STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_WIRE, TopAbs_FACE, TopAbs_EDGE, TopAbs_SHELL
from OCP.TopoDS import TopoDS
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section, BRepAlgoAPI_Cut, BRepAlgoAPI_Common
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir, gp_Vec, gp_Trsf
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.collections import HSequence_TopoDS_Shape

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"

def props(sh):
    bb = Bnd_Box(); BRepBndLib.Add_s(sh, bb)
    cmin, cmax = bb.CornerMin(), bb.CornerMax()
    p = GProp_GProps(); BRepGProp.VolumeProperties_s(sh, p)
    return p.Mass(), (cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z())

def surface_area(sh):
    p = GProp_GProps(); BRepGProp.SurfaceProperties_s(sh, p); return p.Mass()

def count(sh, typ):
    ex = TopExp_Explorer(sh, typ); n = 0
    while ex.More(): n += 1; ex.Next()
    return n

r = STEPControl_Reader(); assert r.ReadFile(os.path.join(base, "lower_finished.step")) == IFSelect_RetDone
r.TransferRoots(); part = r.OneShape()
pvol, pb = props(part)
print("part volume cm3", round(pvol / 1000, 3), "solids", count(part, TopAbs_SOLID), "faces", count(part, TopAbs_FACE))

# Exact section at X=40 (confirmed unmachined full profile, area 86.727 mm2)
xsec = 40.0
sec = BRepAlgoAPI_Section(part, gp_Pln(gp_Pnt(xsec, 0, 0), gp_Dir(1, 0, 0)))
sec.Build()
print("section done:", sec.IsDone())
edges = sec.Shape()
print("section edges:", count(edges, TopAbs_EDGE))
edges_seq = HSequence_TopoDS_Shape()
ee = TopExp_Explorer(edges, TopAbs_EDGE)
while ee.More():
    edges_seq.Append(ee.Current()); ee.Next()
wires_seq = HSequence_TopoDS_Shape()
ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(edges_seq, 1e-3, False, wires_seq)
wires = []
for i in range(1, wires_seq.Length() + 1):
    wires.append(TopoDS.Wire(wires_seq.Value(i)))
print("wires:", len(wires))
for i, w in enumerate(wires):
    try:
        mf = BRepBuilderAPI_MakeFace(w, True)
        f = mf.Face()
        print(" wire", i, "face area", round(surface_area(f), 3), "valid", mf.IsDone())
    except Exception as ex:
        print(" wire", i, "face err", ex)

# choose the wire(s) forming the section face. Expect 1 outer wire (no holes) with area 86.727
best = None
for w in wires:
    try:
        mf = BRepBuilderAPI_MakeFace(w, True)
        if not mf.IsDone(): continue
        a = surface_area(mf.Face())
        if best is None or a > best[0]:
            best = (a, mf.Face())
    except Exception:
        pass
assert best is not None and best[0] > 80, f"no valid section face found: {best}"
print("chosen face area", round(best[0], 3))
face = best[1]
# Move face from X=40 to X=xmin and extrude through part length
xmin, xmax = pb[0], pb[3]
dx = xmax - xmin
trsf = gp_Trsf(); trsf.SetTranslation(gp_Vec(xmin - xsec, 0, 0))
face_t = BRepBuilderAPI_Transform(face, trsf, True).Shape()
stock = BRepPrimAPI_MakePrism(face_t, gp_Vec(dx, 0, 0)).Shape()
try:
    u = ShapeUpgrade_UnifySameDomain(stock, True, True, True); u.Build(); stock = u.Shape()
except Exception as ex:
    print("unify err", ex)
svol, sb = props(stock)
print("stock volume cm3", round(svol / 1000, 4), "expected", round(best[0] * dx / 1000, 4), "solids", count(stock, TopAbs_SOLID), "faces", count(stock, TopAbs_FACE), "bbox", [round(v, 3) for v in sb])
w = STEPControl_Writer(); w.Transfer(stock, STEPControl_AsIs); print("write stock", w.Write(os.path.join(base, "lower_stock.step")))

# Try boolean cut with fuzzy values
def try_cut(fuzzy):
    t0 = time.time()
    cut = BRepAlgoAPI_Cut(stock, part)
    if fuzzy:
        cut.SetFuzzyValue(fuzzy)
    cut.Build()
    sh = cut.Shape()
    rv, rb = props(sh)
    ns = count(sh, TopAbs_SOLID)
    try:
        com = BRepAlgoAPI_Common(stock, part); com.Build()
        cv, cb = props(com.Shape())
        nc = count(com.Shape(), TopAbs_SOLID)
    except Exception as ex:
        cv = -1; nc = -1
    print(f"fuzzy={fuzzy} done={cut.IsDone()} t={time.time()-t0:.1f}s removed={rv/1000:.4f}cm3 solids={ns} bbox={[round(v,2) for v in rb]} | common={cv/1000:.4f}cm3 solids={nc} (missing mm3={pvol-cv:.1f})")
    return cut, sh, rv, ns

for fz in (0.0, 0.01, 0.05):
    try:
        cut, rem, rv, ns = try_cut(fz)
        exp = svol - pvol
        if abs(rv - exp) < max(5.0, exp * 0.02):
            print("GOOD cut at fuzzy", fz, "expected removed cm3", round(exp/1000, 4))
            try:
                u2 = ShapeUpgrade_UnifySameDomain(rem, True, True, True); u2.Build(); rem2 = u2.Shape()
                if count(rem2, TopAbs_SOLID) >= 1 and props(rem2)[0] > 0:
                    rem = rem2
            except Exception as ex:
                print("unify rem err", ex)
            w2 = STEPControl_Writer(); w2.Transfer(rem, STEPControl_AsIs); print("write removed", w2.Write(os.path.join(base, "lower_removed.step")))
            # list solids
            ex = TopExp_Explorer(rem, TopAbs_SOLID); idx = 0; rows = []
            while ex.More():
                sol = ex.Current(); v, b = props(sol)
                if v > 0.01:
                    rows.append((v, b))
                ex.Next()
            rows.sort(key=lambda t: -t[0])
            print("removed solids:", len(rows))
            for i, (v, b) in enumerate(rows):
                print(f"  #{i:02d} vol={v:.2f}mm3 size=({b[3]-b[0]:.2f},{b[4]-b[1]:.2f},{b[5]-b[2]:.2f}) x=[{b[0]:.2f},{b[3]:.2f}] y=[{b[1]:.2f},{b[4]:.2f}] z=[{b[2]:.2f},{b[5]:.2f}]")
            break
    except Exception as ex:
        print("fuzzy", fz, "ERR", repr(ex)[:300])
