import json, os, math
from shapely.geometry import Polygon, LineString, Point, box
from shapely.ops import unary_union
base=r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
XMIN,XMAX,YMAX,ZMAX=-403.496164559,403.496164559,-219.999330617,4.1250001
LEN=XMAX-XMIN
plan=json.load(open(os.path.join(base,"nc","S2_plan.json"),encoding="utf-8"))
radius={o["id"]:o["tool_diameter"]/2 for o in plan["operations"]}
shape={o["id"]:o["tool_diameter"] for o in plan["operations"]}
def swept(oid):
    sh=[]; r=radius[oid]
    for s in plan["toolpath_segments"]:
        if s["op_id"]!=oid or s["kind"]=="rapid": continue
        if math.hypot(s["x2"]-s["x1"],s["y2"]-s["y1"])<1e-9: sh.append(Point(s["x1"],s["y1"]).buffer(r,quad_segs=12))
        else: sh.append(LineString([(s["x1"],s["y1"]),(s["x2"],s["y2"])]).buffer(r,quad_segs=12))
    return unary_union(sh)
centers=[-320,-240,-160,-80,0,80,160,240,320]
y0,y1=ZMAX-(-1.07),ZMAX-(-1.88)
print("arm y range",y0,y1)
tot_unc=0
for i,c in enumerate(centers,1):
    oid=f"s2_arm_gap_{i:02d}"; sw=swept(oid); cx=c-XMIN
    tgt=box(cx-6,y0,cx+6,y1)
    cov=tgt.intersection(sw).area; over_arm=sw.intersection(box(cx-20,y0,cx+20,y1)).difference(tgt.buffer(0.03)).area
    print(f"{oid}: target {tgt.area:.2f} covered {cov/tgt.area*100:.1f}% overcut_in_arm {over_arm:.3f} bboxX [{sw.bounds[0]-cx:.2f},{sw.bounds[2]-cx:.2f}]")
    tot_unc+=tgt.area-cov
# end trims
for oid,xe in [("s2_arm_end_left", -397.62-XMIN),("s2_arm_end_right", 397.62-XMIN)]:
    sw=swept(oid)
    if "left" in oid: tgt=box(0,y0,xe,y1)
    else: tgt=box(xe,y0,LEN,y1)
    cov=tgt.intersection(sw).area
    print(f"{oid}: target {tgt.area:.2f} covered {cov/tgt.area*100:.1f}% bbox {[round(v,2) for v in sw.bounds]}")
# holes
for i,c in enumerate(centers,1):
    oid=f"s2_wall_hole_{i:02d}"; sw=swept(oid); cx=c-XMIN; tgt=Point(cx,6.625).buffer(4.0)
    print(f"{oid}: hole area {tgt.area:.2f} covered {tgt.intersection(sw).area/tgt.area*100:.1f}%")
# foot reliefs
for oid,x0,x1 in [("s2_foot_relief_left",0.0,-391.896-XMIN),("s2_foot_relief_right",391.896-XMIN,LEN)]:
    sw=swept(oid); tgt=box(x0,11.505,x1,13.170)
    u=tgt.difference(sw)
    print(f"{oid}: target {tgt.area:.2f} covered {tgt.intersection(sw).area/tgt.area*100:.2f}% uncovered {u.area:.3f} bbox {[round(v,2) for v in sw.bounds]} targetx [{x0:.2f},{x1:.2f}]")
