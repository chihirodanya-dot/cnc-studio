"""API for real-part auto-programming cases (currently: 下铝件 AL6063-T5)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/autocam", tags=["autocam-real-case"])

_ROOT = Path(__file__).resolve().parents[2]
_CASE_DIR = _ROOT / "customer_models" / "下铝件"
_NC_DIR = _CASE_DIR / "nc"
_CASE_ID = "lower_aluminum"


def _read_json(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _build_case() -> dict[str, Any]:
    diff = _read_json(_CASE_DIR / "diff_summary.json")
    summary = _read_json(_NC_DIR / "program_summary.json")
    plan1 = _read_json(_NC_DIR / "S1_plan.json")
    plan2 = _read_json(_NC_DIR / "S2_plan.json")
    mesh_s1 = _read_json(_NC_DIR / "finished_mesh_s1.json")
    mesh_s2 = _read_json(_NC_DIR / "finished_mesh_s2.json")
    setups_meta = {s["id"]: s for s in summary.get("setups", [])}

    def setup_entry(sid: str, extra: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
        m = setups_meta.get(sid, {})
        est_min = round(float(m.get("total_estimated_seconds", 0.0)) / 60.0, 1)
        return {**extra, "estimated_min": est_min, "plan": plan}

    s1 = setup_entry("S1", {
        "id": "S1",
        "label": "① 先干完顶面（+Z 朝上）· 单把 M3 平底刀",
        "face_name": "顶面 +Z",
        "program_no": "O1001",
        "program_file": "S1_M80_ATC_ALL_OPS.nc",
        "rotation_desc": "不调转：型材平放，顶盖（模型 +Z 面）朝上",
        "wcs_origin": "X0 = 毛坯左端（模型 X=-403.496）；Y0 = 型材前侧（模型 Y=-260.699）；Z0 = 顶盖上表面（模型 Z=+4.125）",
        "coordinate_note": "本序直接使用模型坐标平移：X_local = X_model + 403.496；Y_local = Y_model + 260.699；Z_local = Z_model − 4.125",
        "tool_summary": "单把 M3（Ø3.0）3F 铝用平底立铣刀（T3/H03，S10000，F550/120）：左端 U 形通槽 + 端部退让（Ø3 可达部分）、左右 2 个 4.5×4.5 R2 圆角方孔；不做窄边清角",
        "coverage_note": "Ø3 单刀 2D 覆盖：全顶盖目标 132.82 mm² 中已覆盖 94.71 mm²（71.3%）；其中左右方孔各覆盖 99.7%，左端 U 槽/退让主区 86.3%；两端顶盖边缘小缺口（各 6.26 mm²，宽 1.85 mm）、右端端部退让窄条（15.20 mm²，宽 1~2 mm）及 U 槽 1mm 窄边因 Ø3 进不去未加工，按要求不清边；已加工范围越出目标区 0.000 mm²",
        "extents": {"x": 806.9923, "y": 40.7000, "z": 13.6700},
        "notes": [
            "装夹：型材底部垫平/多点支撑；夹持两端或非顶盖加工区，禁止压住顶盖加工范围。",
            "第一序：必须先把本序全部 3 道工序干完并检查，合格后才允许翻面做 S2。共 500 行 G 代码 / 464 段，纯切削估算约 0.9 min（51.8 s）；全程只用同一把 M3（T03/H03），无换刀。",
            "按用户要求只用一把 M3 平底铣刀、不用清边：Ø3 进不去的两端边缘小缺口、右端 1mm 端部退让窄条、U 槽 1mm 窄边、方孔 R2 角部残余均未编入，留给钳工或后续小刀/电加工处理。",
            "切深每层 0.50 mm、总深 1.75 mm；采用行切/轮廓链式连续走刀 + 分层增量下刀（每层快速只下到上一层已切面以上 0.2 mm 再进给下刀，不再每层从 0.8 mm 安全面慢速下到底）。",
            "顶盖薄壁，Ø3 单刀请确认夹持稳固、底刃中心切削能力与排屑/冷却；首件后检查毛刺与未加工边。",
        ],
        "model_mesh": mesh_s1,
    }, plan1)

    s2 = setup_entry("S2", {
        "id": "S2",
        "label": "② 翻面后干（+Y 侧朝上，绕 X 翻转 90°）· 同一把 M3 平底刀",
        "face_name": "+Y 侧面（翻转后朝上）",
        "program_no": "O1002",
        "program_file": "S2_M80_ATC_ALL_OPS.nc",
        "rotation_desc": "第二序：必须等 S1 顶面全部工序完成并检查后再装夹；绕 X 轴翻转 90°，使模型 +Y 侧朝上（原顶盖转到侧面），重新找正 G54",
        "wcs_origin": "X0 = 原毛坯左端（模型 X=-403.496）；Y0 = 翻转后最外侧（模型 Z=+4.125 顶盖边）；Z0 = 旋转后最高面（模型 Y=-220）",
        "coordinate_note": "X_local = X_model + 403.496；Y_local = 4.125 − Z_model；Z_local = Y_model + 219.999（向下为负）",
        "tool_summary": "同一把 M3（Ø3.0）平底立铣刀（T3/H03，S10000，F550/120）：9 处中臂缺口 + 两端臂端修短 → 9× Ø8 通孔（Ø3 中心扎下清芯 + 圆周插补 R2.5，每层 0.6，到 Z-15.70 穿壁）；不做底脚窄台阶清边",
        "coverage_note": "中臂缺口 9/9 覆盖 100.0%、过切 0.000 mm²；臂端修短 100.0%；Ø8 孔覆盖 99.8%（中心芯部 100%）；两端底脚端部台阶宽约 1.67 mm（深窄槽），Ø3 进不去，未加工",
        "extents": {"x": 806.9923, "y": 13.6700, "z": 40.7000},
        "notes": [
            "第二序：只有 S1 顶面全部工序干完、检查合格并翻面找正后，才开始本序；两序之间不交叉加工。",
            "本序全部 20 道工序、2360 行 G 代码 / 2239 段，纯切削估算约 7.9 min（472.7 s）；仍只用同一把 M3（T03/H03），无换刀。",
            "按用户要求只用一把 M3、不用清边：两端底脚端部台阶（局部 Y 向宽约 1.67 mm 的深窄槽、深约 10 mm，Ø3 进不去）未编入，留给钳工/后续专用小刀或电加工；C1 中臂尖角倒角、C0.3 端面倒角、F8 端部小缺口亦未编入。",
            "顺序原因：中臂与 Ø8 孔投影重叠，必须先切完 9 处中臂缺口与两端臂端，再清 9× Ø8 孔；全部同一把刀连续加工。",
            "刀柄间隙：Ø8 孔中心局部 Y=6.625，顶盖在局部 Y≈0~1.7（相距约 4.9 mm）；本序用 M3 刀加工深约 15.7 mm，需使用长刃/足够悬伸的 Ø3 刀（建议刃长≥18 mm、悬伸≥25 mm、柄径按实际夹头核对），并实测刀柄/夹头不碰顶盖。",
            "参数：臂缺口/臂端每层 0.80 mm；Ø8 孔每层 0.60 mm；均采用分层增量下刀（快速只下到上一层已切面以上 0.2 mm 再进给下刀）。深孔/深槽排屑与冷却务必充分，先空运行、低倍率试切。",
        ],
        "model_mesh": mesh_s2,
    }, plan2)

    validation = {
        "stock_volume_cm3": diff["raw_stock"]["volume_cm3"],
        "finished_volume_cm3": diff["finished_part"]["volume_cm3"],
        "removed_volume_cm3": diff["removed"]["volume_cm3"],
        "removed_mm3": diff["removed"]["volume_mm3"],
        "removed_solid_count": diff["removed"]["solid_count"],
        "balance_mm3": diff["removed"]["balance_check_mm3"],
        "tool_count": 1,
        "tools_used": [3],
        "tool_changes": 0,
        "s1_coverage_pct": 71.3,
        "s1_covered_mm2": 94.71,
        "s1_uncovered_mm2": 38.10,
        "s1_overcut_mm2": 0.0,
        "s1_window_coverage_pct": 99.7,
        "s1_left_pocket_coverage_pct": 86.3,
        "s2_arm_gap_coverage_pct": 100.0,
        "s2_arm_gap_overcut_mm2": 0.0,
        "s2_arm_end_coverage_pct": 100.0,
        "s2_hole_coverage_pct": 99.8,
        "s2_foot_coverage_pct": 0.0,
        "s2_foot_relief_skipped": True,
        "aicnc_checks": "S1: 6/6 ok; S2: 6/6 ok",
        "can_export": True,
    }
    return {
        "case_id": _CASE_ID,
        "project": "下铝件（AL6063-T5）· 单把 M3 平底刀 · 先干完 S1 顶面 → 再翻面 S2",
        "profile": {"name": "下铝件型材截面（由成品 3D 投影重建，40.70 × 13.67 mm，面积 86.725 mm²）", "bbox": [40.7000, 13.6700]},
        "length": 806.9923,
        "material": {"id": "al_6063", "name": "6063 铝合金", "code": "AL6063-T5", "coolant_advice": "水冷或微量雾冷；铝屑易粘刀，别干切。"},
        "machine": {"id": "mitsubishi_m80_atc", "name": "三菱 M70 / M80 三轴加工中心（带刀库 ATC）", "short_name": "三菱 M70/M80（自动刀库）", "travel_x": 1000.0, "travel_y": 550.0, "travel_z": 550.0, "max_rpm": 10000},
        "tools": summary.get("tools", []),
        "validation": validation,
        "setups": [s1, s2],
        "sequence_note": "先干完一面再干另一面（全程只用同一把 M3 Ø3.0 平底立铣刀，不用清边）：S1 顶面主型腔（O1001，3 道）→ 检查合格 → 翻转装夹 → S2 侧面臂缺口/臂端/Ø8 孔（O1002，20 道）；Ø3 进不去的窄边/小缺口/底脚窄台阶未编入，留钳工或后续处理。",
        "notes": [
            "单把刀方案：S1、S2 全程只用同一把 M3（Ø3.0）3F 铝用平底立铣刀（T03/H03，S10000，F550/120）；两序共只装一次刀，程序内无换刀（T03 M06 仅在程序开头出现一次）。",
            "加工顺序（先干完一面再干另一面）：先跑完 S1 顶面 3 道工序（O1001，约 0.9 min）并检查 → 翻转装夹找正 → 再跑 S2 侧面 20 道工序（O1002，约 7.9 min）；两序合计纯切削约 8.7 min（524.5 s）。",
            "不做清边：Ø3 进不去的窄边/小特征全部留给钳工或后续小刀/电加工——S1 两端边缘小缺口（各 4.41×1.85）、右端 1mm 端部退让窄条、U 槽 1mm 窄边、方孔 R2 角部残余；S2 两端底脚端部台阶（宽约 1.67 mm 深窄槽）以及 C1/C0.3/F8 倒角/小缺口。",
            "已加工范围 2D 覆盖：S1 全顶盖 132.82 mm² 中覆盖 94.71 mm²（71.3%；两个方孔各 99.7%，左端 U 槽/退让主区 86.3%），已加工区越出目标 0.000 mm²；S2 中臂缺口 9/9 100.0%、臂端 100.0%、Ø8 孔 99.8%，臂段过切 0.000 mm²。两序 AICNC 6/6 安检全过，S1 500 行 / S2 2360 行。",
            "刀路优化：行切/轮廓链式连续走刀；各分层次改为“增量下刀”——每层快速只下到上一层已切面以上 0.2 mm，再按步距进给下刀，不再每层从安全面重新慢速下到底。",
            "定位：自动生成的参考程序（Reference NC），未在真机验证；上机前必须完成空运行、单段/倍率试切与首件检测。毛坯按用户确认：截面直挤出 × 806.99 mm，未留夹持余量。",
            "3D 视图两序各自加载本序局部坐标的真实零件网格（6465 三角面）：默认斜视可看整体形状，点「端面视角」看截面形状；播放/拖动进度条时 G 代码自动高亮并滚动到当前执行行。",
        ],
        "provenance": {
            "drawing": "下铝件.DWG（SolidWorks 2D 图纸，AL6063-T5，2026.11.28）",
            "finished_model": "HE3537铝型材装配20261209.STEP 中的 806.99×40.70×13.67 实体（251 面，68.5482 cm³）",
            "stock_model": "由成品在 X=+40 处无加工截面沿 X 拉伸 806.992 mm 重建（69.9878 cm³）",
            "source_files": ["customer_models/下铝件/", "scripts/autoprog_lower.py"],
        },
    }


def _example_spec(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_id": case["case_id"],
        "project": "下铝件（AL6063-T5）自动编程",
        "blank": "直挤出 806.99 × 40.70 × 13.67 mm（无夹持余量）",
        "material": "AL6063-T5",
        "machine_id": "mitsubishi_m80_atc",
        "tool_change_mode": "atc",
        "programs": {"S1": "O1001 / S1_M80_ATC_ALL_OPS.nc", "S2": "O1002 / S2_M80_ATC_ALL_OPS.nc"},
        "processing_sequence": "全程同一把 M3（Ø3.0）平底立铣刀，不用清边：先干完 S1 顶面全部工序（O1001）并检查 → 翻转装夹 → 再干 S2 侧面全部工序（O1002）；两序不交叉",
        "tools": [{"T": t["tool_number"], "name": t["name"], "diameter": t["diameter"], "rpm": t["rpm"], "feed_xy": t["feed_xy"], "feed_z": t["feed_z"]} for t in case["tools"]],
        "setups": [{"id": s["id"], "label": s["label"], "program": s["program_no"], "file": s["program_file"], "estimated_min": s["estimated_min"]} for s in case["setups"]],
        "validation": case["validation"],
        "note": "单把 M3（Ø3.0）平底立铣刀方案：S1 顶面 3 道工序（O1001，约 0.9 min）→ S2 侧面 20 道工序（O1002，约 7.9 min），先干完一面再翻面干另一面；Ø3 进不去的窄边/小缺口/底脚窄台阶不做清边，留给钳工或后续处理。两序各自显示真实零件网格，播放/拖动进度条时 G 代码自动高亮跟随。",
    }


@router.get("/examples")
def autocam_examples() -> dict[str, Any]:
    if not (_NC_DIR / "program_summary.json").exists():
        return {"examples": []}
    case = _build_case()
    return {"examples": [{
        "id": f"autocam_{_CASE_ID}",
        "title": "实件 · 下铝件（单把 M3 平底刀 · 先干完 S1 顶面 → 再翻面 S2）",
        "description": "真实零件案例：下铝件 AL6063-T5（806.99×40.70×13.67）。按用户要求 S1/S2 全程只用一把 M3（Ø3.0）3F 铝用平底立铣刀，不做清边：S1 顶面主型腔（O1001，3 道，约 0.9 min）→ 翻转装夹 → S2 臂缺口/臂端/Ø8 孔（O1002，20 道，约 7.9 min）。Ø3 进不去的窄边、小缺口、底脚窄台阶未编入。3D 显示真实零件网格与刀路，G 代码随刀位高亮。",
        "mode": "autocam",
        "spec": _example_spec(case),
        "plan_request": None,
    }]}


@router.get("/cases/{case_id}")
def autocam_case(case_id: str) -> dict[str, Any]:
    if case_id != _CASE_ID:
        raise HTTPException(status_code=404, detail=f"unknown autocam case {case_id!r}")
    try:
        return _build_case()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"autocam case files missing: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"failed to load autocam case: {type(exc).__name__}: {exc}")
