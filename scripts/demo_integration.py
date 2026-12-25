#!/usr/bin/env python
"""Run an end-to-end demo through the integrated API and write plan.json + NC files.

Usage (from the cnc-studio directory):
    .venv\\Scripts\\python.exe scripts\\demo_integration.py ocl
    .venv\\Scripts\\python.exe scripts\\demo_integration.py freecad
    .venv\\Scripts\\python.exe scripts\\demo_integration.py hybrid
    .venv\\Scripts\\python.exe scripts\\demo_integration.py all

It uses FastAPI TestClient (no server needed) against `app.main_integrated:app`.
Requires FreeCADCmd for the freecad/hybrid modes (CNC_FREECAD_CMD or auto-detect)
and opencamlib in the current Python for the ocl/hybrid modes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AICNC_BACKEND = ROOT / "third_party" / "aicnc-studio" / "backend"
for p in (str(ROOT), str(AICNC_BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)


def load_spec(name: str) -> dict:
    with open(ROOT / "examples" / name, encoding="utf-8") as f:
        return json.load(f)


def base_plan_request(name: str, dims, stock, allowance: float, features=None, material="al_6061") -> dict:
    return {
        "part": {
            "id": name, "name": name, "source": "preset",
            "length_x": dims[0], "width_y": dims[1], "thickness_z": dims[2],
            "stock_x": stock[0], "stock_y": stock[1], "stock_z": stock[2],
            "stock_top_allowance": allowance,
            "material_id": material, "dimensions_verified": True,
            "features": features or [],
        },
        "machine_id": "mitsubishi_m70_manual",
        "tool_change_mode": "split_by_tool",
        "tools": [],
    }


def run_mode(mode: str) -> None:
    from fastapi.testclient import TestClient
    from app.main_integrated import app

    client = TestClient(app)
    if mode == "ocl":
        spec = load_spec("ocl_parallel_6061.json")
        body = {
            "engine": "opencamlib",
            "spec": spec,
            "plan_request": base_plan_request("6061 曲面盖板 60x40x12", (60, 40, 12), (60, 40, 12), 0.0),
        }
        url = "/api/integration/plan"
    elif mode == "freecad":
        spec = load_spec("freecad_profile_6061.json")
        body = {
            "engine": "freecad",
            "spec": spec,
            "plan_request": base_plan_request("6061 铝板 80x60x20", (80, 60, 20), (84, 64, 21), 1.0),
        }
        url = "/api/integration/plan"
    elif mode == "hybrid":
        spec = load_spec("ocl_parallel_6061.json")
        features = [{
            "id": "f_top", "name": "顶面飞面找平", "type": "top_face",
            "x": 30.0, "y": 20.0, "length": 60.0, "width": 40.0, "depth": 0.0,
        }]
        body = {
            "external_engine": "opencamlib",
            "spec": spec,
            "plan_request": base_plan_request("6061 曲面盖板 60x40x12", (60, 40, 12), (60, 40, 12), 0.0, features),
        }
        url = "/api/integration/hybrid/plan"
    else:
        raise ValueError(mode)

    r = client.post(url, json=body)
    if r.status_code != 200:
        print(f"[{mode}] HTTP {r.status_code}: {r.text[:1500]}")
        raise SystemExit(1)
    plan = r.json()
    outdir = ROOT / "output" / mode
    outdir.mkdir(parents=True, exist_ok=True)
    with open(outdir / "plan.json", "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    for g in plan.get("gcode_files", []):
        with open(outdir / g["filename"], "w", encoding="utf-8", newline="\n") as f:
            f.write(g["content"])
    print(f"[{mode}] OK  ops={len(plan['operations'])}  segments={len(plan['toolpath_segments'])}  "
          f"gcode={[ (g['filename'], g['line_count']) for g in plan['gcode_files'] ]}")
    print(f"        can_export={plan['can_export']}  est={plan['total_estimated_seconds']}s  "
          f"tool_changes={plan['tool_changes_count']}  safety={[ (s['id'], s['status']) for s in plan['safety_checks'] ]}")
    print(f"        output: {outdir}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["ocl", "freecad", "hybrid", "all"])
    args = ap.parse_args()
    modes = ["ocl", "freecad", "hybrid"] if args.mode == "all" else [args.mode]
    for m in modes:
        run_mode(m)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
