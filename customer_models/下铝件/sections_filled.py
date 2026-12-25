import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MplPoly
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union, polygonize

from OCP.STEPControl import STEPControl_Reader, STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire
from OCP.ShapeFix import ShapeFix_Wire
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
reader = STEPControl_Reader(); assert reader.ReadFile(os.path.join(base, "lower_finished.step")) == IFSelect_RetDone
reader.TransferRoots(); shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID); solid = exp.Current()

def section_segments(normal, value, nseg_curve=64):
    n = gp_Dir(*normal); p = gp_Pnt(normal[0] * value, normal[1] * value, normal[2] * value)
    sec = BRepAlgoAPI_Section(solid, gp_Pln(p, n)); sec.Build()
    segs = []
    if not sec.IsDone():
        return segs
    eexp = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
    while eexp.More():
        edge = TopoDS.Edge(eexp.Current())
        try:
            c = BRepAdaptor_Curve(edge)
            u1, u2 = c.FirstParameter(), c.LastParameter()
            nseg = 2 if c.GetType() == 0 else nseg_curve
            pts = []
            for i in range(nseg + 1):
                u = u1 + (u2 - u1) * i / nseg
                q = c.Value(u)
                pts.append((q.X(), q.Y(), q.Z()))
            segs.append(pts)
        except Exception:
            pass
        eexp.Next()
    return segs

def section_polys(normal, value, ia, ib):
    segs = section_segments(normal, value)
    # use the two in-plane coordinates, quantize in drawing coordinate to heal tiny gaps
    lines = []
    for pts in segs:
        xy = [(round(p[ia], 4), round(p[ib], 4)) for p in pts]
        clean = [xy[0]]
        for q in xy[1:]:
            if q != clean[-1]:
                clean.append(q)
        if len(clean) >= 2:
            lines.append(LineString(clean))
    if not lines:
        return []
    u = unary_union(lines)
    polys = [g for g in polygonize(u) if g.area > 0.01]
    return sorted(polys, key=lambda g: -g.area), segs

def draw_section(ax, normal, value, ia, ib, title, lim_a=None, lim_b=None):
    res = section_polys(normal, value, ia, ib)
    if not res:
        ax.set_title(title + " (no polys)", fontsize=8); return
    polys, segs = res
    for g in polys:
        ext = list(g.exterior.coords)
        ax.add_patch(MplPoly(ext, closed=True, facecolor="#9fc0d8", edgecolor="#1f4e79", lw=0.7, alpha=0.9))
        for ring in g.interiors:
            ax.add_patch(MplPoly(list(ring.coords), closed=True, facecolor="white", edgecolor="#c0392b", lw=0.8))
    for pts in segs:
        xs = [p[ia] for p in pts]; ys = [p[ib] for p in pts]
        # ax.plot(xs, ys, color='#888', lw=0.25)
    ax.set_aspect("equal")
    if lim_a: ax.set_xlim(*lim_a)
    if lim_b: ax.set_ylim(*lim_b)
    ax.autoscale_view() if not (lim_a and lim_b) else None
    ax.grid(True, alpha=0.25); ax.set_title(title, fontsize=9)
    print(title, "polys:", [(round(g.area, 2), len(g.interiors), [round(v, 2) for v in g.bounds]) for g in polys[:4]])

fig, axs = plt.subplots(3, 2, figsize=(22, 15), dpi=150)
draw_section(axs[0, 0], (0, 0, 1), 3.2, 0, 1, "Z=3.20 top cap region (X-Y)")
draw_section(axs[0, 1], (0, 0, 1), -2.5, 0, 1, "Z=-2.50 hole axis (X-Y)")
draw_section(axs[1, 0], (0, 0, 1), -8.8, 0, 1, "Z=-8.80 bottom foot (X-Y)")
draw_section(axs[1, 1], (0, 1, 0), -234.6, 0, 2, "Y=-234.60 vertical wall (X-Z)")
draw_section(axs[2, 0], (0, 1, 0), -248.05, 0, 2, "Y=-248.05 top cap (X-Z)")
draw_section(axs[2, 1], (0, 1, 0), -238.0, 0, 2, "Y=-238.00 (X-Z)")
fig.tight_layout(); fig.savefig(os.path.join(base, "sections_filled.png"), dpi=160, facecolor="white")

# end zooms
fig2, axs2 = plt.subplots(2, 2, figsize=(20, 13), dpi=150)
draw_section(axs2[0, 0], (0, 0, 1), 3.2, 0, 1, "Z=3.20 left end zoom (X-Y)", (-405, -370), (-262, -218))
draw_section(axs2[0, 1], (0, 1, 0), -234.6, 0, 2, "Y=-234.60 left end zoom (X-Z)", (-405, -370), (-11, 6))
draw_section(axs2[1, 0], (1, 0, 0), -390, 1, 2, "X=-390 (Y-Z)")
draw_section(axs2[1, 1], (1, 0, 0), -403.2, 1, 2, "X=-403.2 (Y-Z)")
fig2.tight_layout(); fig2.savefig(os.path.join(base, "sections_filled_end.png"), dpi=160, facecolor="white")
print("saved sections_filled.png / sections_filled_end.png")
