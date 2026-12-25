"""Reference auto-programming for 下铝件 (AL6063-T5) from stock/finished B-rep diff.

Run from cnc-studio root with the project venv:
    .venv/Scripts/python.exe scripts/autoprog_lower.py

Outputs: customer_models/下铝件/nc/S1_*.nc, S2_*.nc, *_plan.json, program_summary.json
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "third_party", "aicnc-studio", "backend")
for p in (ROOT, BACKEND):
    if p not in sys.path:
        sys.path.insert(0, p)

from shapely.geometry import Polygon  # noqa: E402

from integration.service import _assemble  # noqa: E402
from integration.extrusion.feature_cam import (  # noqa: E402
    pocket_polygon_moves, circle_hole_moves, arm_gap_moves, open_end_trim_moves,
    deep_thin_slot_moves, build_operation,
)

BASE = os.path.join(ROOT, "customer_models", "下铝件")
OUT = os.path.join(BASE, "nc")
os.makedirs(OUT, exist_ok=True)

# Exact model extents of the finished solid (and of the reconstructed raw stock)
XMIN, XMAX = -403.496164559, 403.496164559
YMIN, YMAX = -260.699378985, -219.999330617
ZMIN, ZMAX = -9.545, 4.1250001
LEN = XMAX - XMIN
PROFILE_W = YMAX - YMIN
PROFILE_H = ZMAX - ZMIN

MACHINE_ID = "mitsubishi_m80_atc"
TOOL_CHANGE_MODE = "atc"
MATERIAL_ID = "al_6063"
SAFE_Z = 6.0

# Single tool for both setups: one M3 (Ø3.0) flat-bottom 3-flute end mill for aluminium.
TOOLS = {
    3: {"tool_number": 3, "name": "M3（Ø3.0）3F 铝用平底立铣刀", "diameter": 3.0, "flutes": 3,
        "flute_length": 20.0, "stickout": 30.0, "shank_diameter": 4.0, "rpm": 10000,
        "feed_xy": 550, "feed_z": 120, "coolant_mode": "flood"},
}


def s1_xy(x, y):
    return (x - XMIN, y - YMIN)


def build_s1():
    """S1: top cap up (+Z up). Single M3 (Ø3.0) flat end mill only; no small-tool edge cleanup."""
    regs = json.load(open(os.path.join(BASE, "s1_wall_regions.json"), encoding="utf-8"))["polygons"]
    polys = []
    for r in regs:
        outer = [s1_xy(x, y) for x, y in r["outer"]]
        holes = [[s1_xy(x, y) for x, y in h] for h in r.get("holes", [])]
        polys.append(Polygon(outer, holes))
    polys.sort(key=lambda g: g.bounds[0])
    assert len(polys) == 6, f"expected 6 S1 plan regions, got {len(polys)}"
    # Region order after sorting by X: [left end complex, left edge notch, left square window, right square window, right edge notch, right end setback].
    # With one M3 (Ø3.0) tool only the three main pockets are machined:
    #   region 0 (U-notch/setback, the part Ø3 can enter), region 2 & 3 (two 4.5×4.5 R2 windows).
    # Edge notches (1.85 mm wide), right-end 1~2 mm setback and narrow slivers cannot fit Ø3;
    # per user request no small-tool cleanup ("不用清边") - they are left un-machined.
    plan = [
        ("s1_left_cap_notch_and_setback", 0, 0.50, 1.00, "左端顶盖 U 形通槽 + 端部退让（Ø3 可进入部分）"),
        ("s1_left_square_window", 2, 0.50, 1.00, "顶盖左圆角方孔 4.5×4.5 R2（Ø3 加工，角部不清角）"),
        ("s1_right_square_window", 3, 0.50, 1.00, "顶盖右圆角方孔 4.5×4.5 R2（Ø3 加工，角部不清角）"),
    ]
    ops, segs, stats, order = [], [], {}, 0
    z_top = 0.0
    z_bottom = -1.75
    approach = 0.8
    tool = TOOLS[3]
    for oid, idx, sd, so, label in plan:
        moves, st = pocket_polygon_moves(
            polys[idx], tool, safe_z=SAFE_Z, approach_z=approach,
            z_top=z_top, z_bottom=z_bottom, step_down=sd, step_over=so,
            feed_xy=tool["feed_xy"], feed_z=tool["feed_z"], contour_finish=True,
        )
        order += 1
        op, sg, neutral = build_operation(
            oid, label, label, "pocket_adaptive", moves, tool, order=order,
            safe_z=SAFE_Z, step_down=sd, step_over=so,
            description="单把 M3（Ø3.0）平底立铣刀：顶盖 2.5D 型腔/轮廓，每层行切+轮廓；窄边不清角",
        )
        ops.append(op); segs.extend(sg); stats[oid] = st
    return ops, segs, stats


def build_s2():
    """S2: +Y side up (local X=x-XMIN, local Y=ZMAX-z, local Z=y-YMAX). Single M3 (Ø3.0) flat end mill only.

    Machines the 9 arm gaps, 2 arm-end trims and 9 × Ø8 through holes with the same Ø3 tool.
    The foot end reliefs are only ~1.67 mm wide (Ø3 cannot enter) and are skipped per "不用清边".
    """
    ops, segs, stats, order = [], [], {}, 0
    # arm geometry in model coords: Z -1.88..-1.07 -> local Y 4.125-(-1.07)=5.195 .. 4.125-(-1.88)=6.005
    y_low, y_high = ZMAX - (-1.07), ZMAX - (-1.88)  # 5.195 .. 6.005
    z_arm_top = -228.5 - YMAX       # arm tip Y=-228.5 -> local Z ~ -8.5007
    z_arm_bottom = -234.62 - YMAX   # arm root ~ -14.6207
    approach_arm = round(z_arm_top + 0.9, 4)
    tool = TOOLS[3]
    tdia = tool["diameter"]
    # 1) 9 arm gaps
    centers = [-320.0, -240.0, -160.0, -80.0, 0.0, 80.0, 160.0, 240.0, 320.0]
    for i, c in enumerate(centers, start=1):
        cx = c - XMIN
        moves, st = arm_gap_moves(
            cx, 6.0, y_low, y_high, tdia, safe_z=SAFE_Z, approach_z=approach_arm,
            z_top=round(z_arm_top, 4), z_bottom=round(z_arm_bottom, 4), step_down=0.80,
            feed_xy=tool["feed_xy"], feed_z=tool["feed_z"],
        )
        order += 1
        oid = f"s2_arm_gap_{i:02d}"
        label = f"第{i}组中臂缺口 12mm @ X={c:+.0f}（平端壁）"
        op, sg, _ = build_operation(oid, label, label, "pocket_adaptive", moves, tool, order=order,
                                    safe_z=SAFE_Z, step_down=0.80, step_over=2.0,
                                    description="+Y 侧朝上：同一把 M3（Ø3.0）沿臂中线+两侧竖向扫掠清 12mm 缺口；C1 尖角倒角留给钳工")
        ops.append(op); segs.extend(sg); stats[oid] = st
    # 2) arm end trims (left / right)
    left_x_edge = -397.620029 - XMIN
    right_x_edge = 397.620029 - XMIN
    trims = [
        ("s2_arm_end_left", 1.0, left_x_edge - 1.0, "左端中臂修短（端面至 X=-397.62）"),
        ("s2_arm_end_right", LEN - 1.0, right_x_edge + 1.0, "右端中臂修短（端面至 X=+397.62）"),
    ]
    for oid, x_open, x_wall, label in trims:
        moves, st = open_end_trim_moves(
            x_open, x_wall, y_low, y_high, tdia, safe_z=SAFE_Z, approach_z=approach_arm,
            z_top=round(z_arm_top, 4), z_bottom=round(z_arm_bottom, 4), step_down=0.80,
            feed_xy=tool["feed_xy"], feed_z=tool["feed_z"],
        )
        order += 1
        op, sg, _ = build_operation(oid, label, label, "pocket_adaptive", moves, tool, order=order,
                                    safe_z=SAFE_Z, step_down=0.80, step_over=2.0,
                                    description="+Y 侧朝上：M3（Ø3.0）从端部清臂到端面位置，端壁平直")
        ops.append(op); segs.extend(sg); stats[oid] = st
    # 3) 9 × Ø8 wall holes with the same Ø3 tool: center plunge clears the core, then circular interpolation R=(8-3)/2=2.5
    hole_cy = ZMAX - (-2.5)  # local Y = 6.625
    z_hole_top = -234.2 - YMAX      # ~ -14.2007 (inner wall face)
    z_hole_bottom = -235.70 - YMAX  # ~ -15.7007 (through outer wall face -235.5)
    approach_hole = round(z_hole_top + 0.4, 4)
    for i, c in enumerate(centers, start=1):
        cx = c - XMIN
        moves, st = circle_hole_moves(
            cx, hole_cy, 8.0, tdia, safe_z=SAFE_Z, approach_z=approach_hole,
            z_top=round(z_hole_top, 4), z_bottom=round(z_hole_bottom, 4), step_down=0.6,
            feed_xy=tool["feed_xy"], feed_z=tool["feed_z"], segments=32,
        )
        order += 1
        oid = f"s2_wall_hole_{i:02d}"
        label = f"Ø8 通孔 @ X={c:+.0f}（穿 Y 向壁，Z=-2.5）"
        op, sg, _ = build_operation(oid, label, label, "helical_bore", moves, tool, order=order,
                                    safe_z=SAFE_Z, step_down=0.6, step_over=2.5,
                                    description="+Y 侧朝上：M3（Ø3.0）平底刀中心扎下清芯 + 圆周插补 R2.5 清 Ø8 孔，孔深至局部 Z=-15.7（穿壁）")
        ops.append(op); segs.extend(sg); stats[oid] = st
    # 4) foot end reliefs (narrow 1.67 mm step): Ø3 cannot enter; skipped per "不用清边"
    return ops, segs, stats


def assemble_setup(sid, label, title, wx, wy, hz, ops, segs, extra_reminders, stats, program_no="O1001"):
    from app.models.schemas import PartModel, PlanRequest

    part = PartModel(
        id=f"lower_al_{sid}", name=f"下铝件 · {sid} {title}", source="preset",
        length_x=round(wx, 4), width_y=round(wy, 4), thickness_z=round(hz, 4),
        stock_x=round(wx, 4), stock_y=round(wy, 4), stock_z=round(hz, 4),
        stock_top_allowance=0.0, material_id=MATERIAL_ID, dimensions_verified=True, features=[],
    )
    req = PlanRequest(part=part, machine_id=MACHINE_ID, tool_change_mode=TOOL_CHANGE_MODE, tools=[])
    t0 = time.time()
    plan_obj = _assemble(req, ops, segs, engine_label=f"autoCAM · 下铝件 {sid}", warnings=[])
    plan = plan_obj.model_dump(mode="json")
    plan["setup_sheet"]["part_name"] = f"下铝件 {sid} · {title}"
    plan["setup_sheet"]["operator_reminders"] = extra_reminders + [
        "本程序为自动生成参考程序：上机前必须空运行/单段/抬刀或降低倍率验证；首件三坐标/卡尺检验。",
        "AL6063-T5 较软易粘刀：使用铝专用 3 刃立铣刀、煤油/乳化液或油雾冷却，排屑充分，避免干切。",
        "所有 G54 坐标为本序局部坐标：X0/Y0 取毛坯最小角，Z0 取本序最高面；调转装夹后必须重新找正。",
    ]
    for chk in plan.get("safety_checks", []):
        if chk.get("id") == "ext_engine_provenance":
            chk["title"] = f"刀路来源：autoCAM · 下铝件 {sid}（{title}）"
            chk["detail"] = "基于毛坯/成品 B-rep 布尔差集自动生成的特征刀路（setup-local 坐标系，G54 每序重新找正）。"
    for g in plan.get("gcode_files", []):
        g["filename"] = f"{sid}_{g['filename']}"
        # Give each setup a distinct program number so both can live on the controller.
        content = g.get("content", "")
        lines = content.splitlines()
        for i, ln in enumerate(lines[:5]):
            if ln.startswith("O1001"):
                lines[i] = program_no + ln[5:]
                break
        g["content"] = "\n".join(lines) + ("\n" if content.endswith("\n") else "")
        g["program_number"] = program_no
        g["tool_name"] = "单把 M3（Ø3.0）平底立铣刀（T03；全程序仅装一次刀）"
    plan["automation_stats"] = stats
    return plan, round(time.time() - t0, 2)


def main():
    print("building S1 operations ...")
    s1_ops, s1_segs, s1_stats = build_s1()
    for o in s1_ops:
        print(f"  {o.id:32s} T{o.tool_number} Ø{o.tool_diameter} moves? est={o.estimated_seconds}s")
    print("S1 ops:", len(s1_ops), "segments:", len(s1_segs), "summary:", {k: v for k, v in s1_stats.items()})
    print("building S2 operations ...")
    s2_ops, s2_segs, s2_stats = build_s2()
    for o in s2_ops[:3] + s2_ops[-3:]:
        print(f"  {o.id:32s} T{o.tool_number} Ø{o.tool_diameter} est={o.estimated_seconds}s")
    print("S2 ops:", len(s2_ops), "segments:", len(s2_segs))
    print("S2 foot stats:", {k: s2_stats[k] for k in s2_stats if "foot" in k})

    s1_reminders = [
        "装夹序 S1 / 2（第一序：必须先把顶面全部工序干完并检查合格，才翻面做 S2）：顶盖朝上（+Z），型材平放，无需翻转。",
        "装夹建议：长 807mm 型材底部垫平/多点支撑，夹持两端或顶盖加工区之外；不要压住顶盖。",
        "坐标基准：G54 X0 = 毛坯左端（模型 X=-403.496），Y0 = 型材前侧（模型 Y=-260.699），Z0 = 顶盖上表面（模型 Z=4.125）。",
        "本序只用一把 M3（Ø3.0）3F 铝用平底立铣刀（T3/H03，S=10000，F=550/120）：仅加工 Ø3 能进入的主型腔——左端 U 形通槽+端部退让（Ø3 可达部分）、左右 2 个 4.5×4.5 R2 圆角方孔。",
        "按用户要求只用这一把刀、不做窄边清角：两端顶盖边缘小缺口（4.41×1.85，Ø3 进不去）、右端 1mm 端部退让窄条、U 槽 1mm 窄边、方孔 R2 角部残余等均未编入，留给钳工或后续小刀/电加工处理。",
        "每层切深 0.50 mm、总深 1.75 mm（切穿顶盖）；行切/轮廓链式连续走刀 + 分层增量下刀（每层快速只下到上一层已切面以上 0.2 mm 再进给下刀）。",
        "顶盖薄壁，Ø3 为单刀加工；请确认夹持稳固、底刃中心切削能力与排屑/冷却，首件后检查毛刺与未加工边。",
    ]
    s2_reminders = [
        "装夹序 S2 / 2（第二序：必须等 S1 顶面全部工序干完并检查合格后，才翻面装夹、重新找正开始本序；两序不交叉）：+Y 侧朝上（绕 X 轴翻转 90°，原顶盖转到侧面）。",
        "装夹建议：仿形软爪/阶梯夹具支撑背面，让开中臂加工区；长 807mm 中部支撑防振，夹持力适中防薄壁变形。",
        "坐标基准（翻转后）：G54 X0 = 原毛坯左端（模型 X=-403.496），Y0 = 翻转后最外侧（模型 Z=+4.125），Z0 = 旋转后最高面（模型 Y≈-220）。",
        "本序仍只用同一把 M3（Ø3.0）3F 铝用平底立铣刀（T3/H03，S=10000，F=550/120）：9 处中臂缺口（12mm 宽，每层切深 0.80，增量下刀）→ 两端中臂修短 → 9× Ø8 通孔（Ø3 平底刀中心扎下清芯 + 圆周插补 R=2.5，每层 0.6，清到局部 Z=-15.70 穿壁）。",
        "翻转后局部坐标换算：X_local = X+403.496；Y_local = 4.125 - Z；Z_local = Y + 219.999（Z 向下为负）。",
        "按用户要求只用一把 M3、不做窄边清角：两端底脚端部台阶（Y 向宽约 1.67 mm 的深窄槽、深约 10 mm，Ø3 进不去）未编入，留给钳工/后续专用小刀或电加工；C1 中臂尖角倒角、C0.3 端面倒角、F8 端部小缺口亦未编入。",
        "Ø8 孔中心局部 Y=6.625，顶盖在局部 Y≈0~1.7（间隙约 4.9mm）；本序用 M3 刀加工深约 15.7mm，需使用长刃/足够悬伸的 Ø3 刀（建议刃长≥18mm、悬伸≥25mm，柄径按实际夹头核对），并确认刀柄/夹头不碰顶盖。",
        "深孔/深槽排屑与冷却务必充分；本程序为参考程序，先空运行、单段/倍率试切、首件检测后再继续。",
    ]

    plan1, dt1 = assemble_setup("S1", "S1", "顶盖加工（+Z 朝上）", LEN, PROFILE_W, PROFILE_H, s1_ops, s1_segs, s1_reminders, s1_stats, program_no="O1001")
    plan2, dt2 = assemble_setup("S2", "S2", "+Y 侧加工（翻转装夹）", LEN, PROFILE_H, PROFILE_W, s2_ops, s2_segs, s2_reminders, s2_stats, program_no="O1002")

    summary = {"project": "下铝件（AL6063-T5）自动编程", "machine_id": MACHINE_ID, "tool_change_mode": TOOL_CHANGE_MODE,
               "material_id": MATERIAL_ID, "tools": list(TOOLS.values()), "setups": []}
    for sid, plan, ops, stats, dt in [("S1", plan1, s1_ops, s1_stats, dt1), ("S2", plan2, s2_ops, s2_stats, dt2)]:
        print(f"===== {sid} plan assembled in {dt}s: can_export={plan['can_export']}, ops={len(plan['operations'])}, segs={len(plan['toolpath_segments'])}, total_s={plan.get('total_estimated_seconds')}")
        for chk in plan.get("safety_checks", []):
            print(f"   [{chk['status']}] {chk['id']}: {chk['detail'][:160]}")
        for g in plan.get("gcode_files", []):
            fn = g["filename"]
            print("   gcode:", fn, "lines", g.get("line_count"), "bytes", len(g.get("content", "")))
            with open(os.path.join(OUT, fn), "w", encoding="utf-8", newline="\n") as f:
                f.write(g["content"])
        with open(os.path.join(OUT, f"{sid}_plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False, indent=1)
        summary["setups"].append({
            "id": sid, "title": plan["setup_sheet"].get("part_name"), "can_export": plan["can_export"],
            "operations": [{"id": o["id"], "label": o["op_label"], "type": o["op_type"], "tool": o["tool_number"],
                            "tool_diameter": o["tool_diameter"], "rpm": o["rpm"], "feed_xy": o["feed_xy"],
                            "estimated_seconds": o["estimated_seconds"]} for o in plan["operations"]],
            "gcode_files": [{"filename": g["filename"], "lines": g.get("line_count")} for g in plan["gcode_files"]],
            "total_estimated_seconds": plan.get("total_estimated_seconds"),
            "safety": {c["id"]: c["status"] for c in plan["safety_checks"]},
            "operator_reminders": plan["setup_sheet"]["operator_reminders"],
        })
    with open(os.path.join(OUT, "program_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print("saved to", OUT)


if __name__ == "__main__":
    main()
