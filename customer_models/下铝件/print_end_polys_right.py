import os
from shapely.geometry import LineString
from shapely.ops import unary_union, polygonize
from OCP.STEPControl import STEPControl_Reader
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
base=r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
r=STEPControl_Reader(); r.ReadFile(os.path.join(base,"lower_finished.step")); r.TransferRoots(); sh=r.OneShape(); e=TopExp_Explorer(sh,TopAbs_SOLID); solid=e.Current()
def secX(x0):
    sec=BRepAlgoAPI_Section(solid,gp_Pln(gp_Pnt(x0,0,0),gp_Dir(1,0,0))); sec.Build()
    lines=[]; ex=TopExp_Explorer(sec.Shape(),TopAbs_EDGE)
    while ex.More():
        c=BRepAdaptor_Curve(TopoDS.Edge(ex.Current())); u1,u2=c.FirstParameter(),c.LastParameter(); n=2 if c.GetType()==0 else 40
        pts=[(round(c.Value(u1+(u2-u1)*i/n).Y(),3), round(c.Value(u1+(u2-u1)*i/n).Z(),3)) for i in range(n+1)]
        clean=[pts[0]]
        for p in pts[1:]:
            if p!=clean[-1]: clean.append(p)
        if len(clean)>=2: lines.append(LineString(clean))
        ex.Next()
    return sorted([g for g in polygonize(unary_union(lines)) if g.area>0.02],key=lambda g:-g.area)
for x0 in [403.49,402.5,402,400,398,396,394,392,390,388.5,386.25,384]:
    ps=secX(x0)
    print("=== X",x0,"area",round(sum(p.area for p in ps),3))
    for p in ps:
        # simplify for readability
        s=p.simplify(0.08,preserve_topology=True)
        print("  poly area",round(p.area,2),"bounds",[round(v,2) for v in p.bounds],"simplified:",[(round(x,2),round(y,2)) for x,y in list(s.exterior.coords)[:-1]])
