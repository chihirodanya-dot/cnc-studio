import os
import sys

from OCP.STEPControl import STEPControl_Reader, STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
src = os.path.join(base, "HE3537_aluminum_assembly.STEP")
out = os.path.join(base, "lower_finished.step")
reader = STEPControl_Reader()
assert reader.ReadFile(src) == IFSelect_RetDone
reader.TransferRoots()
shape = reader.OneShape()
exp = TopExp_Explorer(shape, TopAbs_SOLID)
best = None
while exp.More():
    sol = exp.Current()
    bb = Bnd_Box(); BRepBndLib.Add_s(sol, bb)
    cmin, cmax = bb.CornerMin(), bb.CornerMax()
    sx, sy, sz = cmax.X() - cmin.X(), cmax.Y() - cmin.Y(), cmax.Z() - cmin.Z()
    if abs(sx - 806.99) < 1 and abs(sy - 40.70) < 0.5 and abs(sz - 13.67) < 0.5:
        best = sol
        print("matched solid bbox", (round(sx, 2), round(sy, 2), round(sz, 2)), "at", (round(cmin.X(), 2), round(cmin.Y(), 2), round(cmin.Z(), 2)))
    exp.Next()
assert best is not None, "matching solid not found"
writer = STEPControl_Writer()
writer.Transfer(best, STEPControl_AsIs)
st = writer.Write(out)
print("write status", st, "size", os.path.getsize(out))
print("saved", out)
