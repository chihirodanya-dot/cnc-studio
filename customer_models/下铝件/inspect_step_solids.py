import sys

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp

for path in sys.argv[1:]:
    print("====", path)
    reader = STEPControl_Reader()
    status = reader.ReadFile(path)
    print("read status", status, status == IFSelect_RetDone)
    if status != IFSelect_RetDone:
        continue
    reader.TransferRoots()
    shape = reader.OneShape()
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    n = 0
    rows = []
    while exp.More():
        sol = exp.Current()
        n += 1
        bb = Bnd_Box()
        BRepBndLib.Add_s(sol, bb)
        cmin, cmax = bb.CornerMin(), bb.CornerMax()
        xmin, ymin, zmin, xmax, ymax, zmax = cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z()
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(sol, props)
        vol = props.Mass()
        fexp = TopExp_Explorer(sol, TopAbs_FACE)
        nf = 0
        while fexp.More():
            nf += 1
            fexp.Next()
        rows.append((vol, xmax - xmin, ymax - ymin, zmax - zmin, xmin, ymin, zmin, xmax, ymax, zmax, nf))
        exp.Next()
    print("solids:", n)
    for i, r in enumerate(sorted(rows, key=lambda t: -t[0])):
        vol, dx, dy, dz, xmin, ymin, zmin, xmax, ymax, zmax, nf = r
        print(f"solid#{i}: vol={vol/1000:.1f}cm3 size=({dx:.2f},{dy:.2f},{dz:.2f}) min=({xmin:.2f},{ymin:.2f},{zmin:.2f}) max=({xmax:.2f},{ymax:.2f},{zmax:.2f}) faces={nf}")
