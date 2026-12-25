import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MplPoly
from shapely.geometry import LineString
from shapely.ops import unary_union, polygonize
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
r = STEPControl_Reader(); r.ReadFile(os.path.join(base, "lower_finished.step")); r.TransferRoots(); sh = r.OneShape()
e = TopExp_Explorer(sh, TopAbs_SOLID); solid = e.Current()

def secX(x0):
    sec = BRepAlgoAPI_Section(solid, gp_Pln(gp_Pnt(x0, 0, 0), gp_Dir(1, 0, 0))); sec.Build()
    lines = []; ex = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
    while ex.More():
        c = BRepAdaptor_Curve(TopoDS.Edge(ex.Current())); u1, u2 = c.FirstParameter(), c.LastParameter()
        n = 2 if c.GetType() == 0 else 40
        pts = []
        for i in range(n + 1):
            q = c.Value(u1 + (u2 - u1) * i / n); pts.append((round(q.Y(), 4), round(q.Z(), 4)))
        clean = [pts[0]]
        for p in pts[1:]:
            if p != clean[-1]: clean.append(p)
        if len(clean) >= 2: lines.append(LineString(clean))
        ex.Next()
    return sorted([g for g in polygonize(unary_union(lines)) if g.area > 0.02], key=lambda g: -g.area)

xs = [-403.49, -402, -400, -398, -396, -392, -390, -388.5, -386.25, -384, -380, 0]
fig, axs = plt.subplots(3, 4, figsize=(22, 13), dpi=150)
for ax, x0 in zip(axs.ravel(), xs):
    ps = secX(x0)
    for g in ps:
        ax.add_patch(MplPoly(list(g.exterior.coords), closed=True, facecolor="#8fb3cc", edgecolor="#154360", lw=0.8))
        for ring in g.interiors:
            ax.add_patch(MplPoly(list(ring.coords), closed=True, facecolor="white", edgecolor="#c0392b", lw=0.8))
    ax.set_xlim(-262, -218); ax.set_ylim(-11, 6); ax.set_aspect("equal"); ax.grid(True, alpha=0.25)
    ax.set_title(f"X={x0}  area={sum(p.area for p in ps):.2f}", fontsize=9)
fig.tight_layout(); out = os.path.join(base, "end_sections.png")
fig.savefig(out, dpi=150, facecolor="white"); print("saved", out)
