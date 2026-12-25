"""Built-in demo cases used by the web console and sample API clients."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parent.parent
_EXAMPLES = _REPO / "examples"


def _load(name: str) -> dict[str, Any]:
    with open(_EXAMPLES / name, encoding="utf-8") as f:
        return json.load(f)


def _part(pid: str, name: str, dims, stock, allowance: float, features=None, material: str = "al_6061") -> dict:
    return {
        "id": pid,
        "name": name,
        "source": "preset",
        "length_x": dims[0], "width_y": dims[1], "thickness_z": dims[2],
        "stock_x": stock[0], "stock_y": stock[1], "stock_z": stock[2],
        "stock_top_allowance": allowance,
        "material_id": material,
        "dimensions_verified": True,
        "features": list(features or []),
    }


def _plan(part: dict, machine_id: str = "mitsubishi_m70_manual", tools=None) -> dict:
    return {
        "part": part,
        "machine_id": machine_id,
        "tool_change_mode": "split_by_tool",
        "tools": list(tools or []),
    }


def _top_face(cx: float, cy: float, length: float, width: float) -> dict:
    return {
        "id": "f_top", "name": "顶面飞面找平", "type": "top_face",
        "x": cx, "y": cy, "length": length, "width": width, "depth": 0.0,
    }


def _ocl_part() -> dict:
    return _part("ocl_curved_cover", "6061 曲面盖板 60x40x12", (60, 40, 12), (60, 40, 12), 0.0)


def _freecad_part(features=None) -> dict:
    return _part("al_plate_6061", "6061 铝板测试件 80x60x20", (80, 60, 20), (84, 64, 21), 1.0, features=features)


def builtin_case() -> dict[str, Any]:
    features = [
        _top_face(40.0, 30.0, 80.0, 60.0),
        {"id": "f_pocket", "name": "中央型腔 40x30x8", "type": "pocket", "x": 40.0, "y": 30.0, "length": 40.0, "width": 30.0, "depth": 8.0, "corner_radius": 4.0},
        {"id": "f_hole1", "name": "D8 通孔 1", "type": "hole", "x": 12.0, "y": 12.0, "diameter": 8.0, "depth": 21.0, "through": True},
        {"id": "f_hole2", "name": "D8 通孔 2", "type": "hole", "x": 68.0, "y": 48.0, "diameter": 8.0, "depth": 21.0, "through": True},
    ]
    return {
        "id": "builtin",
        "title": "原生 · AICNC Studio（顶面+型腔+2孔）",
        "description": "不经过 FreeCAD/OCL，直接用 AICNC 原生引擎生成 6061 铝板工序、G 代码与仿真段。",
        "mode": "builtin",
        "spec": None,
        "plan_request": _plan(_freecad_part(features=features)),
    }


def cases() -> list[dict[str, Any]]:
    return [
        {
            "id": "ocl_parallel",
            "title": "OCL · 曲面平行行切",
            "description": "OpenCAMLib Drop-Cutter 对 60×40 余弦凸面做平行精加工（行距 0.8 mm）。",
            "mode": "opencamlib",
            "spec": _load("ocl_parallel_6061.json"),
            "plan_request": _plan(_ocl_part()),
        },
        {
            "id": "ocl_waterline",
            "title": "OCL · 曲面等高水线",
            "description": "OpenCAMLib Waterline 对同一曲面按 0.5 mm 层距生成等高环。",
            "mode": "opencamlib",
            "spec": _load("ocl_waterline_6061.json"),
            "plan_request": _plan(_ocl_part()),
        },
        {
            "id": "freecad_profile",
            "title": "FreeCAD CAM · 外轮廓 Profile",
            "description": "FreeCAD Profile 对 80×60×20 铝板做 5 层外轮廓加工（留量 0.3 mm，D10 三刃铝刀）。",
            "mode": "freecad",
            "spec": _load("freecad_profile_6061.json"),
            "plan_request": _plan(_freecad_part()),
        },
        {
            "id": "freecad_adaptive_pocket",
            "title": "FreeCAD CAM · 自适应 + 型腔",
            "description": "FreeCAD Adaptive 开粗 + Pocket 清角（样例型腔底面 Face45，需 FreeCAD）。",
            "mode": "freecad",
            "spec": _load("freecad_adaptive_pocket_6061.json"),
            "plan_request": _plan(_freecad_part()),
        },
        {
            "id": "hybrid_ocl",
            "title": "混合 · AICNC 顶面 + OCL 曲面精加工",
            "description": "原生引擎生成顶面飞面，随后 OCL 做曲面平行精加工，合并后统一安检。",
            "mode": "hybrid_ocl",
            "spec": _load("ocl_parallel_6061.json"),
            "plan_request": _plan(_part("hybrid_curved_cover", "6061 曲面盖板 60x40x12", (60, 40, 12), (60, 40, 12), 0.0, [_top_face(30.0, 20.0, 60.0, 40.0)])),
        },
        {
            "id": "hybrid_freecad",
            "title": "混合 · AICNC 顶面 + FreeCAD 外轮廓",
            "description": "原生引擎做 6061 铝板顶面，FreeCAD Profile 做外轮廓，合并后统一安检。",
            "mode": "hybrid_freecad",
            "spec": _load("freecad_profile_6061.json"),
            "plan_request": _plan(_freecad_part(features=[_top_face(40.0, 30.0, 80.0, 60.0)])),
        },
        builtin_case(),
    ]


def get_cases() -> list[dict[str, Any]]:
    return cases()
