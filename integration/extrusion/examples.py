"""Extrusion demo jobs exposed by GET /api/extrusion/examples (web console)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parent.parent.parent
_EX = _REPO / "examples"

_EXAMPLE_FILES = [
    (
        "extrusion_4040",
        "extrusion_4040_top_side.json",
        "型材 · 4040 顶面 + 两侧铣槽/钻孔（3 次装夹）",
        "挤出型材平放先加工顶面，再绕 X 轴翻转 ±90° 分别加工 +Y / -Y 侧面：平台精铣、槽、侧孔；每序独立坐标系、独立 NC 与作业单，并做体素材料去除仿真。",
    ),
]

if (_EX / "extrusion_2020_end_face.json").exists():
    _EXAMPLE_FILES.append(
        (
            "extrusion_2020_end",
            "extrusion_2020_end_face.json",
            "型材 · 2020 端面加工（立起装夹）",
            "把型材立起使端面朝上（局部 X/Y 为截面方向），在端面铣槽钻孔，检验任意面装夹的坐标变换。",
        )
    )


def get_extrusion_examples() -> list[dict[str, Any]]:
    out = []
    for eid, filename, title, desc in _EXAMPLE_FILES:
        path = _EX / filename
        if not path.exists():
            continue
        with open(path, encoding="utf-8") as f:
            spec = json.load(f)
        out.append(
            {
                "id": eid,
                "title": title,
                "description": desc,
                "mode": "extrusion",
                "spec": spec,
                "plan_request": None,
            }
        )
    return out
