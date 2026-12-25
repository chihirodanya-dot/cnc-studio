import json
import math

import ezdxf
import numpy as np
from ezdxf import bbox
from ezdxf import path as ezpath
from shapely.geometry import LineString, Polygon, Point, MultiLineString
from shapely.ops import unary_union, polygonize, snap, linemerge

path = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件\下铝件.dxf"
doc = ezdxf.readfile(path)
msp = doc.modelspace()
geoms = [e for e in msp if e.dxftype() in {"LINE", "ARC", "ELLIPSE", "SPLINE", "LWPOLYLINE", "CIRCLE"} and e.dxf.layer == "0"]

def entity_points(e, tol=0.02):
    t = e.dxftype()
    try:
        if t == "LINE":
            s, q = e.dxf.start, e.dxf.end
            return [(float(s.x), float(s.y)), (float(q.x), float(q.y))]
        if t in ("ARC", "ELLIPSE", "SPLINE", "LWPOLYLINE"):
            p = ezpath.make_path(e)
            pts = [(float(v.x), float(v.y)) for v in p.flattening(tol, segments=4)]
            if len(pts) < 2:
                pts = [(float(v.x), float(v.y)) for v in e.flattening(tol, segments=4)]
            if t == "LWPOLYLINE" and getattr(e, "closed", False) and pts and pts[0] != pts[-1]:
                pts.append(pts[0])
            return pts
        if t == "CIRCLE":
            cx, cy, r = float(e.dxf.center.x), float(e.dxf.center.y), float(e.dxf.radius)
            return [(cx + r * math.cos(2 * math.pi * i / 64), cy + r * math.sin(2 * math.pi * i / 64)) for i in range(65)]
    except Exception as ex:
        print("point extract err", t, ex)
        return []
    return []

sec = []
for e in geoms:
    try:
        eb = bbox.extents([e], fast=False)
        if not eb.has_data:
            continue
        cx = (eb.extmin.x + eb.extmax.x) / 2; cy = (eb.extmin.y + eb.extmax.y) / 2
        if 360 <= cx <= 470 and 1150 <= cy <= 1340:
            sec.append((e, eb))
    except Exception:
        pass
print("section entities:", len(sec))
all_pts = []
lines_mm = []
for e, eb in sec:
    pts = [(round(x, 2), round(y, 2)) for x, y in entity_points(e)]
    if len(pts) < 2:
        continue
    # drop consecutive duplicates created by rounding
    clean = [pts[0]]
    for p in pts[1:]:
        if p != clean[-1]:
            clean.append(p)
    pts = clean
    if len(pts) < 2:
        continue
    all_pts.extend(pts)
    lines_mm.append(LineString(pts))
xs = [p[0] for p in all_pts]; ys = [p[1] for p in all_pts]
minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
print("section bbox drawing units:", round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3), "size", round(maxx - minx, 3), round(maxy - miny, 3))
scale = 0.25
print("actual mm size:", round((maxx - minx) * scale, 3), round((maxy - miny) * scale, 3))

# Convert to mm, flip? keep X right, Y up, normalize min to 0
mm_lines = []
for ls in lines_mm:
    coords = [((x - minx) * scale, (y - miny) * scale) for x, y in ls.coords]
    mm_lines.append(LineString(coords))

# Snap endpoints to each other using a small grid tolerance to heal tiny gaps
px = unary_union(mm_lines)
print("unary_union type:", px.geom_type)
polys = list(polygonize(px))
print("polygonize faces:", len(polys))
polys.sort(key=lambda p: p.area, reverse=True)
for i, p in enumerate(polys[:30]):
    b = p.bounds
    print(i, "area", round(p.area, 2), "holes", len(p.interiors), "bbox", [round(v, 2) for v in b], "ext_pts", len(p.exterior.coords))
print("total face area", round(sum(p.area for p in polys), 2))

out = {
    "scale": scale, "bbox_units": [minx, miny, maxx, maxy],
    "size_mm": [(maxx - minx) * scale, (maxy - miny) * scale],
    "faces": [
        {"area": round(p.area, 3), "bounds": [round(v, 3) for v in p.bounds], "holes": len(p.interiors),
         "exterior": [[round(x, 3), round(y, 3)] for x, y in p.exterior.coords][:-1],
         "interiors": [[[round(x, 3), round(y, 3)] for x, y in ring.coords][:-1] for ring in p.interiors]}
        for p in polys
    ],
}
with open(r"D:\deepseek工作区\cnc-studio\customer_models\下铝件\section_faces.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("saved section_faces.json")
