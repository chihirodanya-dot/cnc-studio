import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
reader = STEPControl_Reader(); assert reader.ReadFile(os.path.join(base, "lower_finished.step")) == IFSelect_RetDone
reader.TransferRoots(); shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID); solid = exp.Current()

def section_plane(normal, value):
    n = gp_Dir(*normal)
    # point on plane: normal*value (for axis-aligned planes)
    p = gp_Pnt(normal[0] * value, normal[1] * value, normal[2] * value)
    sec = BRepAlgoAPI_Section(solid, gp_Pln(p, n))
    sec.Build()
    pts = []
    if not sec.IsDone():
        return pts
    eexp = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
    while eexp.More():
        edge = TopoDS.Edge(eexp.Current())
        try:
            c = BRepAdaptor_Curve(edge)
            u1, u2 = c.FirstParameter(), c.LastParameter()
            nseg = 2 if c.GetType() == 0 else 48
            poly = []
            for i in range(nseg + 1):
                u = u1 + (u2 - u1) * i / nseg
                q = c.Value(u)
                poly.append((q.X(), q.Y(), q.Z()))
            pts.append(poly)
        except Exception:
            pass
        eexp.Next()
    return pts

def plot_section(ax, normal, value, ia, ib, title, xlim=None, ylim=None, color="#1f4e79"):
    polys = section_plane(normal, value)
    for poly in polys:
        xs = [p[ia] for p in poly]; ys = [p[ib] for p in poly]
        ax.plot(xs, ys, color=color, lw=0.8)
    ax.set_aspect("equal"); ax.set_title(title, fontsize=9); ax.grid(True, alpha=0.25)
    if xlim: ax.set_xlim(*xlim)
    if ylim: ax.set_ylim(*ylim)

fig, axs = plt.subplots(2, 3, figsize=(22, 11), dpi=150)
# X-Z sections at different Y
plot_section(axs[0, 0], (0, 1, 0), -248.05, 0, 2, "Section Y=-248.05 (X-Z)", (-405, 405), (-11, 6))
plot_section(axs[0, 1], (0, 1, 0), -234.6, 0, 2, "Section Y=-234.60 (X-Z): wall & arm", (-405, 405), (-11, 6))
plot_section(axs[0, 2], (0, 0, 1), -2.5, 0, 1, "Section Z=-2.50 (X-Y): hole axis", (-405, 405), (-262, -218))
# end zoom X-Z at Y=-234.6
plot_section(axs[1, 0], (0, 1, 0), -234.6, 0, 2, "Zoom left: Y=-234.60 (X-Z)", (-404, -370), (-11, 6))
plot_section(axs[1, 1], (0, 0, 1), 3.2, 0, 1, "Section Z=3.20 (X-Y): top cap", (-405, 405), (-262, -218))
# end view cross-sections
for i, (x0, ax) in enumerate([(-386, axs[1, 2])]):
    plot_section(ax, (1, 0, 0), x0, 1, 2, f"Section X={x0} (Y-Z)", (-262, -218), (-11, 6))
fig.tight_layout()
out = os.path.join(base, "sections.png")
fig.savefig(out, dpi=160, facecolor="white")
print("saved", out)

# dedicated end-region zoom figure
fig2, axs2 = plt.subplots(2, 2, figsize=(18, 12), dpi=150)
plot_section(axs2[0, 0], (0, 1, 0), -248.05, 0, 2, "Section Y=-248.05, left end (X-Z)", (-404.5, -375), (-11, 6))
plot_section(axs2[0, 1], (0, 0, 1), 3.2, 0, 1, "Section Z=3.20, left end (X-Y)", (-404.5, -375), (-258, -218))
plot_section(axs2[1, 0], (1, 0, 0), -386, 1, 2, "Section X=-386 (Y-Z)", (-262, -218), (-11, 6))
plot_section(axs2[1, 1], (1, 0, 0), -403.2, 1, 2, "Section X=-403.2 (Y-Z)", (-262, -218), (-11, 6))
fig2.tight_layout()
out2 = os.path.join(base, "sections_end.png")
fig2.savefig(out2, dpi=160, facecolor="white")
print("saved", out2)
