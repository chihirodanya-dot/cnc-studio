import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import ezdxf
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy

src = sys.argv[1] if len(sys.argv) > 1 else r"D:\deepseek工作区\cnc-studio\customer_models\下铝件\下铝件.dxf"
out = sys.argv[2] if len(sys.argv) > 2 else r"D:\deepseek工作区\cnc-studio\customer_models\下铝件\下铝件_full.png"
doc = ezdxf.readfile(src)
msp = doc.modelspace()
fig = plt.figure(figsize=(22, 18), dpi=120)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_facecolor("white")
ctx = RenderContext(doc)
backend = MatplotlibBackend(ax)
cfg = Configuration(background_policy=BackgroundPolicy.WHITE)
Frontend(ctx, backend, config=cfg).draw_layout(msp, finalize=True)
fig.savefig(out, dpi=200, facecolor="white")
print("saved", out)
