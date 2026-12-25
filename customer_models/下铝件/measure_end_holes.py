import os
from shapely.geometry import LineString
from shapely.ops import unary_union, polygonize
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID, TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopLoc import TopLoc_Location
base=r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
r=STEPControl_Reader(); r.ReadFile(os.path.join(base,"lower_finished.step")); r.TransferRoots(); sh=r.OneShape(); e=TopExp_Explorer(sh,TopAbs_SOLID); solid=e.Current()
# section Z=3.2 hole polygons
sec=BRepAlgoAPI_Section(solid,gp_Pln(gp_Pnt(0,0,3.2),gp_Dir(0,0,1))); sec.Build()
lines=[]; ex=TopExp_Explorer(sec.Shape(),TopAbs_EDGE)
while ex.More():
    c=BRepAdaptor_Curve(TopoDS.Edge(ex.Current())); u1,u2=c.FirstParameter(),c.LastParameter(); n=2 if c.GetType()==0 else 120
    pts=[(round(c.Value(u1+(u2-u1)*i/n).X(),4),round(c.Value(u1+(u2-u1)*i/n).Y(),4)) for i in range(n+1)]
    clean=[pts[0]]
    for p in pts[1:]:
        if p!=clean[-1]: clean.append(p)
    if len(clean)>=2: lines.append(LineString(clean))
    ex.Next()
polys=sorted([g for g in polygonize(unary_union(lines)) if g.area>0.1],key=lambda g:-g.area)
for i,p in enumerate(polys):
    print("Z=3.2 poly",i,"area",round(p.area,3),"holes",len(p.interiors),"bounds",[round(v,3) for v in p.bounds])
    for h in p.interiors:
        hp=__import__('shapely.geometry',fromlist=['Polygon']).Polygon(h)
        print("   hole area",round(hp.area,3),"equiv dia",round(2*(hp.area/3.14159265)**0.5,3),"bounds",[round(v,3) for v in hp.bounds],"centroid",(round(hp.centroid.x,3),round(hp.centroid.y,3)))
# cylinder faces near ends r=2.0: print surface axis location
fexp=TopExp_Explorer(solid,TopAbs_FACE)
while fexp.More():
    f=TopoDS.Face(fexp.Current()); s=BRepAdaptor_Surface(f,True)
    if s.GetType()==GeomAbs_Cylinder:
        cy=s.Cylinder(); rad=cy.Radius(); ax=cy.Axis(); loc=ax.Location(); d=ax.Direction()
        if abs(rad-2.0)<1e-3:
            # bbox via mesh nodes of face
            loc2=TopLoc_Location(); tri=BRep_Tool.Triangulation_s(f,loc2)
            xs=[];ys=[];zs=[]
            if tri is not None:
                trsf=loc2.Transformation()
                for i in range(1,tri.NbNodes()+1):
                    q=tri.Node(i).Transformed(trsf); xs.append(q.X());ys.append(q.Y());zs.append(q.Z())
            print("CYL r",round(rad,3),"axis loc",(round(loc.X(),3),round(loc.Y(),3),round(loc.Z(),3)),"dir",(round(d.X(),2),round(d.Y(),2),round(d.Z(),2)),"bbox",(round(min(xs),2),round(min(ys),2),round(min(zs),2),round(max(xs),2),round(max(ys),2),round(max(zs),2)))
    fexp.Next()
