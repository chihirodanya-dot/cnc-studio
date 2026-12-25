import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import ezdxf
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy

src = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件\下铝件.dxf"
xmin, xmax, ymin, ymax = map(float, sys.argv[1:5])
out = sys.argv[5]
dpi = int(sys.argv[6]) if len(sys.argv) > 6 else 180
w_in = 12.0
h_in = max(2.0, w_in * (ymax - ymin) / max(1e-6, (xmax - xmin)))
fig = plt.figure(figsize=(w_in, h_in), dpi=dpi)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_facecolor("white")
doc = ezdxf.readfile(src)
msp = doc.modelspace()
ctx = RenderContext(doc)
backend = MatplotlibBackend(ax)
cfg = Configuration(background_policy=BackgroundPolicy.WHITE)
Frontend(ctx, backend, config=cfg).draw_layout(msp, finalize=True)
ax.set_xlim(xmin, xmax)
ax.set_ylim(ymin, ymax)
ax.set_axis_off()
fig.savefig(out, dpi=dpi, facecolor="white")
print("saved", out)
