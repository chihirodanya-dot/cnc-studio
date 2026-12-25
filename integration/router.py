"""FastAPI router exposing the FreeCAD CAM / OpenCAMLib integration.

Mounted by the integrated entrypoint ``app.main_integrated:app``.  It leaves
every upstream AICNC Studio route untouched.
"""
from __future__ import annotations

import functools
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.models.schemas import PlanRequest, PlanResponse

from .bridge import find_freecad_cmd, find_ocl_python, run_freecad_worker, run_ocl_worker
from .examples import get_cases
from .model import EngineResult
from .service import build_hybrid_plan_response, build_plan_response

router = APIRouter(prefix="/api/integration", tags=["cnc-integration"])
_REPO_ROOT = Path(__file__).resolve().parent.parent
_ALLOWED_UPLOADS = {".step", ".stp", ".stl", ".igs", ".iges"}
_MAX_UPLOAD_BYTES = 60 * 1024 * 1024


class ExternalPlanRequest(BaseModel):
    engine: Literal["freecad", "opencamlib"]
    spec: dict[str, Any] = Field(..., description="worker job spec for the selected external engine")
    plan_request: PlanRequest = Field(..., description="AICNC machine/material/post settings (and part metadata)")


class HybridPlanRequest(BaseModel):
    external_engine: Literal["freecad", "opencamlib"] = "opencamlib"
    spec: dict[str, Any] = Field(..., description="worker job spec for the external engine")
    plan_request: PlanRequest = Field(..., description="PlanRequest whose part supplies the native AICNC operations")


class ProbeRequest(BaseModel):
    model_path: str = Field(..., description="server-side path to a STEP/IGES model (upload via /upload or use examples/…)")


def _resolve_server_path(path: str) -> str:
    p = Path(path)
    if not p.is_absolute():
        cand = _REPO_ROOT / p
        p = cand if cand.exists() else Path.cwd() / p
    return str(p.resolve())


@router.get("/examples")
def list_examples() -> dict[str, Any]:
    """Built-in demo cases (spec + plan_request + mode) consumed by the web console."""
    return {"examples": get_cases()}


@router.post("/upload")
async def upload_model(file: UploadFile = File(...)) -> dict[str, Any]:
    """Store a STEP/STL/IGES model on the server and return its server-side path."""
    original = os.path.basename(file.filename or "model.step")
    ext = os.path.splitext(original)[1].lower()
    if ext not in _ALLOWED_UPLOADS:
        raise HTTPException(status_code=400, detail=f"unsupported file type {ext!r}; allowed: {sorted(_ALLOWED_UPLOADS)}")
    data = await file.read()
    if len(data) == 0:
        raise HTTPException(status_code=400, detail="empty upload")
    if len(data) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"file too large ({len(data)} bytes > {_MAX_UPLOAD_BYTES})")
    uploads = _REPO_ROOT / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", os.path.splitext(original)[0]).strip("_")[:40] or "model"
    stored = uploads / f"{uuid.uuid4().hex[:10]}_{stem}{ext}"
    stored.write_bytes(data)
    return {
        "ok": True,
        "filename": original,
        "stored_path": str(stored.resolve()),
        "kind": "stl" if ext == ".stl" else "step",
        "size": len(data),
    }


@router.post("/probe")
def probe_model(req: ProbeRequest) -> dict[str, Any]:
    """Run the FreeCAD worker in probe mode to list FaceN ids, normals, area, bbox."""
    if not find_freecad_cmd():
        raise HTTPException(status_code=503, detail="FreeCADCmd not configured (set CNC_FREECAD_CMD)")
    path = _resolve_server_path(req.model_path)
    if not os.path.exists(path):
        raise HTTPException(status_code=400, detail=f"model_path not found: {req.model_path}")
    res = run_freecad_worker({"action": "probe", "model": {"path": path}}, timeout=180)
    if not res.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "FreeCAD probe failed",
                "error": res.error,
                "meta": {k: res.meta.get(k) for k in ("stderr_tail", "log")},
            },
        )
    return {
        "ok": True,
        "probe": res.meta.get("probe"),
        "freecad_version": res.meta.get("freecad_version"),
        "log": res.meta.get("log"),
    }


@functools.lru_cache(maxsize=4)
def _ocl_version(python: str) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [python, "-c", "from opencamlib import ocl; print(ocl.version())"],
            capture_output=True, text=True, timeout=20,
        )
        if proc.returncode == 0:
            return True, (proc.stdout or "").strip().splitlines()[-1] if proc.stdout else "unknown"
        return False, (proc.stderr or "")[-500:]
    except Exception as exc:
        return False, str(exc)


@functools.lru_cache(maxsize=4)
def _freecad_version(cmd: str) -> tuple[bool, str]:
    """Best-effort version probe: FreeCADCmd -c/--version may differ per build."""
    try:
        proc = subprocess.run([cmd, "--version"], capture_output=True, text=True, timeout=25)
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return True, out.splitlines()[0] if out else "available"
    except Exception:
        # Still report available if the executable exists; some builds open a GUI-less loop for --version.
        return os.path.exists(cmd), "available" if os.path.exists(cmd) else "not found"


@router.get("/engines")
def list_engines() -> dict[str, Any]:
    freecad_cmd = find_freecad_cmd()
    ocl_py = find_ocl_python()
    ocl_ok, ocl_info = _ocl_version(ocl_py)
    fc_ok, fc_info = _freecad_version(freecad_cmd) if freecad_cmd else (False, "FreeCADCmd not configured")
    return {
        "engines": {
            "builtin": {
                "available": True,
                "description": "AICNC Studio 原生三轴 CAM/仿真（MIT）",
            },
            "freecad": {
                "available": bool(freecad_cmd),
                "command": freecad_cmd,
                "info": fc_info,
                "license": "LGPL-2.1-or-later (FreeCAD)",
                "description": "FreeCAD CAM 2.5D 工序（Profile / Adaptive / Pocket / MillFace），隔离进程运行，输出进入 AICNC 后处理与安检",
            },
            "opencamlib": {
                "available": bool(ocl_ok),
                "python": ocl_py,
                "info": ocl_info,
                "license": "LGPL-2.1-or-later (OpenCAMLib)",
                "description": "OpenCAMLib 3D 曲面策略（平行行切 / 水线），隔离进程运行，输出进入 AICNC 后处理与安检",
            },
            "hybrid": {
                "available": True,
                "description": "AICNC 原生 2.5D 工序 + FreeCAD 或 OpenCAMLib 外部工序，合并后统一后处理、安检与仿真",
            },
        },
        "env": {
            "CNC_FREECAD_CMD": os.environ.get("CNC_FREECAD_CMD", ""),
            "CNC_OCL_PYTHON": os.environ.get("CNC_OCL_PYTHON", ""),
        },
    }


def _run_external(engine: str, spec: dict[str, Any]) -> EngineResult:
    if engine == "freecad":
        return run_freecad_worker(spec)
    if engine == "opencamlib":
        return run_ocl_worker(spec)
    raise HTTPException(status_code=400, detail=f"unsupported external engine: {engine}")


@router.post("/plan", response_model=PlanResponse)
def plan_external(req: ExternalPlanRequest) -> PlanResponse:
    """Plan with a single external engine (FreeCAD CAM or OpenCAMLib)."""
    result = _run_external(req.engine, req.spec)
    if not result.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"{req.engine} worker failed",
                "error": result.error,
                "warnings": result.warnings,
                "meta": {k: v for k, v in result.meta.items() if k in ("elapsed_seconds", "log", "stderr_tail")},
            },
        )
    try:
        return build_plan_response(req.plan_request, result)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/hybrid/plan", response_model=PlanResponse)
def plan_hybrid(req: HybridPlanRequest) -> PlanResponse:
    """Run AICNC native 2.5D operations and append FreeCAD CAM / OCL operations."""
    result = _run_external(req.external_engine, req.spec)
    if not result.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"{req.external_engine} worker failed",
                "error": result.error,
                "warnings": result.warnings,
                "meta": {k: v for k, v in result.meta.items() if k in ("elapsed_seconds", "log", "stderr_tail")},
            },
        )
    try:
        return build_hybrid_plan_response(req.plan_request, result)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
