import json, os, math
from shapely.geometry import Polygon, LineString, Point
from shapely.ops import unary_union
base=r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
XMIN,YMIN=-403.496164559,-260.699378985
regs=json.load(open(os.path.join(base,"s1_wall_regions.json"),encoding="utf-8"))["polygons"]
polys=[Polygon([(x-XMIN,y-YMIN) for x,y in r["outer"]],[ [(x-XMIN,y-YMIN) for x,y in h] for h in r.get("holes",[])] ) for r in regs]
polys.sort(key=lambda g:g.bounds[0])
plan=json.load(open(os.path.join(base,"nc","S1_plan.json"),encoding="utf-8"))
radius={o["id"]:o["tool_diameter"]/2 for o in plan["operations"]}
shapes=[]
for s in plan["toolpath_segments"]:
    if s["kind"]=="rapid": continue
    r=radius[s["op_id"]]
    if math.hypot(s["x2"]-s["x1"],s["y2"]-s["y1"])<1e-9:
        shapes.append(Point(s["x1"],s["y1"]).buffer(r,quad_segs=8))
    else:
        shapes.append(LineString([(s["x1"],s["y1"]),(s["x2"],s["y2"])]).buffer(r,quad_segs=8))
sw=unary_union(shapes)
tgt_all=unary_union(polys)
print("global: target",round(tgt_all.area,2),"covered",round(tgt_all.intersection(sw).area,2),"uncovered",round(tgt_all.difference(sw).area,3),"overcut outside target(>0.05mm)",round(sw.difference(tgt_all.buffer(0.05)).area,3))
for i,t in enumerate(polys):
    u=t.difference(sw)
    print(i,"area",round(t.area,2),"uncovered",round(u.area,3),"parts",[(round(g.area,3),[round(v,2) for v in g.bounds]) for g in (list(u.geoms) if hasattr(u,'geoms') else ([u] if not u.is_empty else []))][:5])
