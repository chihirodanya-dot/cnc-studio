"""FastAPI routes for aluminium extrusion multi-setup planning."""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .engine import plan_extrusion_job
from .examples import get_extrusion_examples
from .profiles import profile_from_dxf

router = APIRouter(prefix="/api/extrusion", tags=["extrusion-multisetup"])


class ExtrusionPlanRequest(BaseModel):
    job: dict[str, Any] = Field(..., description="extrusion multi-setup job spec (profile, length, tools, setups[operations])")


@router.get("/examples")
def extrusion_examples() -> dict[str, Any]:
    return {"examples": get_extrusion_examples()}


@router.post("/plan")
def extrusion_plan(req: ExtrusionPlanRequest) -> dict[str, Any]:
    """Run CAM + AICNC post/lint + voxel simulation for each setup.

    Returns a multi-setup response: each setup has its own AICNC-compatible
    PlanResponse (own G54 zero / NC files / setup sheet) and a setup-local
    voxel stock snapshot after that setup's material removal.
    """
    try:
        return plan_extrusion_job(req.job)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"extrusion planning failed: {type(exc).__name__}: {exc}")


@router.post("/profile-from-dxf")
async def extrusion_profile_from_dxf(file: UploadFile = File(...)) -> dict[str, Any]:
    """Extract outer contour + holes from an uploaded DXF cross-section (mm)."""
    name = os.path.basename(file.filename or "profile.dxf")
    if not name.lower().endswith(".dxf"):
        raise HTTPException(status_code=400, detail="请上传 .dxf 截面文件（DXF R12–R2018，单位 mm）")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty DXF upload")
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="DXF file too large (>20 MB)")
    try:
        profile = profile_from_dxf(data, name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DXF parse failed: {type(exc).__name__}: {exc}")
    return {"ok": True, "filename": name, "profile": profile}
