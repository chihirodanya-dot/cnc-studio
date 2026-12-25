import os
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Torus
base=r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
r=STEPControl_Reader(); r.ReadFile(os.path.join(base,"lower_finished.step")); r.TransferRoots(); sh=r.OneShape(); e=TopExp_Explorer(sh,TopAbs_SOLID); solid=e.Current()
fexp=TopExp_Explorer(solid,TopAbs_FACE); idx=0; rows=[]
while fexp.More():
    idx+=1; f=TopoDS.Face(fexp.Current()); s=BRepAdaptor_Surface(f,True); bb=Bnd_Box(); BRepBndLib.Add_s(f,bb); cmin,cmax=bb.CornerMin(),bb.CornerMax()
    x0,y0,z0,x1,y1,z1=cmin.X(),cmin.Y(),cmin.Z(),cmax.X(),cmax.Y(),cmax.Z()
    # faces confined to left end region x in [-403.6, -380]
    if x1 <= -379.5 and x0 >= -403.6:
        p=GProp_GProps(); BRepGProp.SurfaceProperties_s(f,p); area=p.Mass(); t=s.GetType()
        info=""
        if t==GeomAbs_Plane:
            pl=s.Plane(); n=pl.Axis().Direction(); loc=pl.Location(); info=f"Plane n=({n.X():.2f},{n.Y():.2f},{n.Z():.2f}) at=({loc.X():.2f},{loc.Y():.2f},{loc.Z():.2f})"
        elif t==GeomAbs_Cylinder:
            cy=s.Cylinder(); ax=cy.Axis(); d=ax.Direction(); loc=ax.Location(); info=f"Cyl r={cy.Radius():.2f} axis=({d.X():.2f},{d.Y():.2f},{d.Z():.2f}) loc=({loc.X():.2f},{loc.Y():.2f},{loc.Z():.2f})"
        elif t==GeomAbs_Cone:
            co=s.Cone(); ax=co.Axis(); d=ax.Direction(); loc=ax.Location(); info=f"Cone semi={co.SemiAngle():.3f} r={co.RefRadius():.2f} axis=({d.X():.2f},{d.Y():.2f},{d.Z():.2f}) loc=({loc.X():.2f},{loc.Y():.2f},{loc.Z():.2f})"
        else:
            info=f"type={t}"
        rows.append((x0,x1,idx,area,(x0,y0,z0,x1,y1,z1),info))
    fexp.Next()
for x0,x1,idx,area,bb,info in sorted(rows,key=lambda t:-(t[0])):
    print(f"#{idx:03d} x=[{bb[0]:.2f},{bb[3]:.2f}] y=[{bb[1]:.2f},{bb[4]:.2f}] z=[{bb[2]:.2f},{bb[5]:.2f}] area={area:.2f} {info}")
print("count",len(rows))
