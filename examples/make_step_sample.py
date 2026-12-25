"""Generate a sample STEP for the FreeCAD worker tests via AICNC's OCCT export."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AICNC_BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, AICNC_BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.models.schemas import PartModel, FeatureItem
from app.services.step_parser import build_step_bytes_from_part

part = PartModel(
    id="al_plate_6061", name="6061 铝板测试件 80x60x20", source="preset",
    length_x=80.0, width_y=60.0, thickness_z=20.0,
    stock_x=84.0, stock_y=64.0, stock_z=21.0, stock_top_allowance=1.0,
    material_id="al_6061", dimensions_verified=True,
    features=[
        FeatureItem(id="f_pocket", name="中央型腔", type="pocket", x=40.0, y=30.0, length=40.0, width=30.0, depth=8.0, corner_radius=4.0),
        FeatureItem(id="f_hole1", name="孔1", type="hole", x=12.0, y=12.0, diameter=8.0, depth=21.0, through=True),
        FeatureItem(id="f_hole2", name="孔2", type="hole", x=68.0, y=48.0, diameter=8.0, depth=21.0, through=True),
    ],
)
data = build_step_bytes_from_part(part)
print("step bytes:", len(data) if data else None)
if data:
    out = os.path.join(ROOT, "examples", "aluminum_plate_6061.step")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "wb").write(data)
    print("saved", out)
