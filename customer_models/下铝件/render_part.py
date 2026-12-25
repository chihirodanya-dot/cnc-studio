import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.TopLoc import TopLoc_Location

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
reader = STEPControl_Reader(); assert reader.ReadFile(os.path.join(base, "lower_finished.step")) == IFSelect_RetDone
reader.TransferRoots(); shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID); solid = exp.Current()
BRepMesh_IncrementalMesh(solid, 0.15, False, 0.2, True)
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
tris = np.array(tris)
print("tris", tris.shape)

fig = plt.figure(figsize=(20, 12), dpi=130, facecolor="white")
# ortho helper
def ortho(ax, ia, ib, title, seta, setb):
    polys = tris[:, :, [ia, ib]]
    from matplotlib.collections import PolyCollection
    pc = PolyCollection(polys, facecolors="#b7c9d6", edgecolors="none", alpha=0.95)
    ax.add_collection(pc)
    ax.autoscale(); ax.set_aspect("equal"); ax.set_title(title, fontsize=11); ax.grid(True, alpha=0.25)
    ax.set_xlabel(seta); ax.set_ylabel(setb)

ax1 = fig.add_subplot(2, 2, 1); ortho(ax1, 0, 2, "Front view (X-Z) looking along +Y", "X (length)", "Z")
ax2 = fig.add_subplot(2, 2, 2); ortho(ax2, 0, 1, "Top view (X-Y) looking along +Z", "X (length)", "Y")
ax3 = fig.add_subplot(2, 2, 3); ortho(ax3, 1, 2, "End view (Y-Z) looking along X", "Y (profile height)", "Z (profile depth)")
ax4 = fig.add_subplot(2, 2, 4, projection="3d")
# downsampled 3D
step = max(1, len(tris) // 4000)
polys3 = tris[::step]
# lighting by normal
v1 = tris[:, 1] - tris[:, 0]; v2 = tris[:, 2] - tris[:, 0]
nrm = np.cross(v1, v2); nrm /= (np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12)
light = np.array([0.4, -0.6, 0.7]); light = light / np.linalg.norm(light)
shade = 0.45 + 0.55 * np.clip(nrm @ light, 0, 1)
colors = np.zeros((len(tris), 4)); colors[:, 0] = 0.55 * shade; colors[:, 1] = 0.68 * shade; colors[:, 2] = 0.78 * shade; colors[:, 3] = 1.0
pc3 = Poly3DCollection(polys3, facecolors=colors[::step], edgecolors="none")
ax4.add_collection3d(pc3)
ax4.set_xlim(-405, 405); ax4.set_ylim(-262, -218); ax4.set_zlim(-11, 5)
ax4.set_box_aspect((810, 44, 16)); ax4.view_init(elev=22, azim=-70); ax4.set_title("Isometric")
fig.tight_layout()
out = os.path.join(base, "lower_views.png")
fig.savefig(out, dpi=140, facecolor="white")
print("saved", out)
