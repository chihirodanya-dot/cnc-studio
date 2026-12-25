import math
from collections import Counter, defaultdict

import ezdxf
from ezdxf import bbox

path = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件\下铝件.dxf"
doc = ezdxf.readfile(path)
msp = doc.modelspace()
geom_types = {"LINE", "ARC", "ELLIPSE", "SPLINE", "LWPOLYLINE", "CIRCLE"}
geoms = [e for e in msp if e.dxftype() in geom_types and e.dxf.layer == "0"]
print("geometry entities on layer 0:", len(geoms), Counter(e.dxftype() for e in geoms))

print("\n=== LWPOLYLINE ===")
for i, e in enumerate(geoms):
    if e.dxftype() == "LWPOLYLINE":
        pts = [(round(p[0], 2), round(p[1], 2)) for p in e.get_points("xy")]
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        print(i, "closed=", e.closed, "n=", len(pts), "bbox=", (min(xs), min(ys), max(xs), max(ys)), "pts=", pts[:12], "..." if len(pts) > 12 else "")

print("\n=== CIRCLE ===")
for e in geoms:
    if e.dxftype() == "CIRCLE":
        print("center", tuple(round(v, 3) for v in e.dxf.center), "r", round(e.dxf.radius, 3), "layer", e.dxf.layer)

print("\n=== section region bbox (x 330..520, y 1000..1400) ===")
reg = []
for e in geoms:
    try:
        eb = bbox.extents([e], fast=False)
        if not eb.has_data:
            continue
        cx = (eb.extmin.x + eb.extmax.x) / 2; cy = (eb.extmin.y + eb.extmax.y) / 2
        if 300 <= cx <= 560 and 1000 <= cy <= 1450:
            reg.append((e, eb))
    except Exception:
        pass
if reg:
    xs0 = min(b.extmin.x for _, b in reg); xs1 = max(b.extmax.x for _, b in reg)
    ys0 = min(b.extmin.y for _, b in reg); ys1 = max(b.extmax.y for _, b in reg)
    print("n=", len(reg), "extents", round(xs0, 2), round(ys0, 2), round(xs1, 2), round(ys1, 2), "size", round(xs1 - xs0, 2), "x", round(ys1 - ys0, 2))
    print("types", Counter(e.dxftype() for e, _ in reg))
    for e, b in reg[:30]:
        print("  ", e.dxftype(), "bbox", [round(v, 2) for v in (b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y)])

# y-row clustering of horizontal LINE entities with length > 400 to locate long views
print("\n=== long horizontal lines (len > 300) ===")
rows = []
for e in geoms:
    if e.dxftype() == "LINE":
        s, t = e.dxf.start, e.dxf.end
        if abs(s.y - t.y) < 0.05 and abs(s.x - t.x) > 300:
            rows.append((round(s.y, 2), round(min(s.x, t.x), 1), round(max(s.x, t.x), 1)))
rows.sort()
# aggregate unique y
for y, grp in __import__("itertools").groupby(rows, key=lambda r: r[0]):
    g = list(grp)
    xmin = min(r[1] for r in g); xmax = max(r[2] for r in g)
    print("y=", y, "count=", len(g), "x range=", (xmin, xmax), "len=", round(xmax - xmin, 2))
