"""End-to-end extrusion multi-setup planning: CAM + AICNC post/lint + voxel simulation."""
from __future__ import annotations

import copy
from typing import Any

from . import profiles, sim
from .cam import generate_setup


DEFAULT_TOOLS = [
    {
        "tool_number": 1,
        "name": "D6 铝用3刃立铣刀",
        "type": "end_mill",
        "diameter": 6.0,
        "flutes": 3,
        "flute_length": 18.0,
        "stickout": 30.0,
        "rpm": 12000,
        "feed_xy": 1500,
        "feed_z": 300,
        "coolant_mode": "mql_mist",
    }
]


def _normalise_tools(raw_tools) -> dict[int, dict]:
    tools = []
    for t in (raw_tools or DEFAULT_TOOLS):
        if not isinstance(t, dict):
            continue
        try:
            tnum = int(t.get("tool_number", t.get("t_number", len(tools) + 1)))
            d = float(t.get("diameter", 6.0))
        except (TypeError, ValueError):
            continue
        if d <= 0:
            continue
        tools.append(
            {
                **t,
                "tool_number": tnum,
                "type": t.get("type", "end_mill"),
                "name": str(t.get("name") or f"T{tnum} D{d:g} 立铣刀"),
                "diameter": d,
                "flutes": int(t.get("flutes", 3)),
                "flute_length": float(t.get("flute_length", max(12.0, d * 3.0))),
                "stickout": float(t.get("stickout", max(25.0, d * 5.0))),
                "rpm": int(t.get("rpm", 9000)),
                "feed_xy": int(t.get("feed_xy", 900)),
                "feed_z": int(t.get("feed_z", max(60, int(t.get("feed_xy", 900)) // 4))),
                "coolant_mode": str(t.get("coolant_mode", "mql_mist")),
            }
        )
    if not tools:
        raise ValueError("job.tools is empty or invalid")
    by_no: dict[int, dict] = {}
    for t in tools:
        if t["tool_number"] in by_no:
            raise ValueError(f"duplicate tool_number T{t['tool_number']} in job.tools")
        by_no[t["tool_number"]] = t
    return by_no


def plan_extrusion_job(job: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(job, dict):
        raise ValueError("request body must be {\"job\": {...}}")
    from app.data.presets import MACHINES, MATERIALS
    from app.models.schemas import PartModel, PlanRequest
    from integration.service import _assemble

    profile = profiles.get_profile(job.get("profile") or {})
    L = float(job.get("length") or 0.0)
    if L <= 0:
        raise ValueError("job.length must be > 0 (extrusion length in mm)")
    W, H = float(profile["bbox"][0]), float(profile["bbox"][1])
    if W <= 0 or H <= 0:
        raise ValueError("profile bounding box is empty")
    project = str(job.get("project") or "型材多面加工")
    material_id = str(job.get("material_id", "al_6061"))
    if material_id not in MATERIALS:
        material_id = "al_6061"
    machine_id = str(job.get("machine_id", "mitsubishi_m70_manual"))
    if machine_id not in MACHINES:
        raise ValueError(f"unknown machine_id {machine_id!r}; available: {', '.join(MACHINES)}")
    tool_change_mode = str(job.get("tool_change_mode", "split_by_tool"))
    if tool_change_mode not in ("split_by_tool", "manual_m00", "atc"):
        tool_change_mode = "split_by_tool"
    tools_by_no = _normalise_tools(job.get("tools"))
    res = sim.choose_voxel(L, W, H, job.get("voxel"))
    gstock = sim.build_global_occupancy(profile, L, res)
    initial_occ = int(gstock["occ"].sum())
    current_occ = gstock["occ"]
    global_shape = current_occ.shape

    setups_spec = job.get("setups")
    if not isinstance(setups_spec, list) or not setups_spec:
        raise ValueError("job.setups must be a non-empty list")
    setups_out: list[dict[str, Any]] = []
    project_warnings: list[str] = []
    material = MATERIALS[material_id]
    machine = MACHINES[machine_id]
    seen_setup_ids: set[str] = set()

    for idx, sspec in enumerate(setups_spec):
        if not isinstance(sspec, dict):
            raise ValueError(f"setups[{idx}] must be an object")
        face = str(sspec.get("face", "top")).lower()
        frame = sim.compute_frame(face, L, W, H)
        sid = str(sspec.get("id") or f"S{idx + 1}")
        if sid in seen_setup_ids:
            sid = f"{sid}_{idx + 1}"
        seen_setup_ids.add(sid)
        label = str(sspec.get("label") or f"{frame['label']}加工")
        ext = frame["extents"]
        Wx, Wy, Hz = float(ext["x"]), float(ext["y"]), float(ext["z"])

        cam = generate_setup(sspec, tools_by_no, {"local_height": Hz, "project": project, "setup_id": sid})
        operations = cam["operations"]
        segments = cam["segments"]
        warnings = list(cam["warnings"])
        if not operations or not segments:
            detail = "; ".join(warnings[:4]) or "no operation produced toolpaths"
            raise ValueError(f"setup {sid} ({face}) has no usable operations: {detail}")

        part = PartModel(
            id=f"extr_{sid}", name=f"{project} · {label}", source="preset",
            length_x=round(Wx, 4), width_y=round(Wy, 4), thickness_z=round(Hz, 4),
            stock_x=round(Wx, 4), stock_y=round(Wy, 4), stock_z=round(Hz, 4),
            stock_top_allowance=0.0, material_id=material_id, dimensions_verified=True, features=[],
        )
        req = PlanRequest(
            part=part, machine_id=machine_id, tool_change_mode=tool_change_mode, tools=[],
        )
        try:
            plan_obj = _assemble(
                req, operations, segments,
                engine_label=f"extrusion · {sid} {label}",
                warnings=warnings,
            )
        except Exception as exc:
            raise ValueError(f"setup {sid} post-processing failed: {exc}") from exc
        plan = plan_obj.model_dump(mode="json")

        # Operator guidance for this setup (reorientation + re-datuming)
        instructions = [
            f"装夹序 {sid} / {len(setups_spec)}：{label}（{frame['label']}，外法向 {frame['normal']}）。",
            f"调转说明：{frame['rotation_desc']}。",
            "坐标基准：调转装夹后，G54 的 X0/Y0 取旋转后毛坯的最小角（左前角），Z0 取最高面（顶面）；每序必须重新找正/对刀。",
            f"坐标变换（模型→本序）：p_local = R·p_model + T；R = {frame['rows']}；T = {frame['translation']}。",
            f"本序毛坯包络：{Wx:.2f} × {Wy:.2f} × {Hz:.2f} mm（局部 X × Y × Z 向下深度）。",
            str(material.coolant_advice),
            "调转前请清理切屑；重新夹紧后复紧并确认基准；首件请单段/低倍率运行。",
        ]
        if sspec.get("description"):
            instructions.insert(1, str(sspec["description"]))
        plan["setup_sheet"]["operator_reminders"] = instructions
        plan["setup_sheet"]["part_name"] = f"{project} · {sid} {label}"
        for chk in plan.get("safety_checks", []):
            if chk.get("id") == "ext_engine_provenance":
                chk["title"] = f"刀路来源：extrusion · {sid}（{frame['label']}）"
                chk["detail"] = (
                    "本序刀路在 setup-local 坐标系生成：局部 X/Y 自旋转后毛坯最小角起算，Z0=旋转后最高面，"
                    f"材料位于 Z≤0；G54 每序重新找正。旋转说明：{frame['rotation_desc']}。"
                )
        # Prefix NC filenames with setup id so multiple setups can coexist in one folder.
        for g in plan.get("gcode_files", []):
            g["filename"] = f"{sid}_{g['filename']}"

        # Voxel material-removal simulation in setup-local coordinates
        local_before = sim.global_to_local(current_occ, frame, res)
        local_after, sim_stats = sim.simulate_local(local_before, cam["neutral"], tools_by_no, res, frame)
        sim_meta = sim.sim_display(local_after, frame, res)
        current_occ = sim.local_to_global(local_after, frame, res, global_shape)
        setups_out.append(
            {
                "id": sid,
                "label": label,
                "face": face,
                "face_name": frame["label"],
                "normal": frame["normal"],
                "rotation_desc": frame["rotation_desc"],
                "rotation_rows": frame["rows"],
                "translation": frame["translation"],
                "extents": ext,
                "wcs": {
                    "origin": "旋转后毛坯最小角 (X0,Y0) + 最高面 (Z0)；坐标系为 setup-local（X=局部X, Y=局部Y, Z 向下为负）。",
                    "rows": frame["rows"],
                    "translation": frame["translation"],
                },
                "simulation": sim_meta,
                "sim_stats": sim_stats,
                "warnings": warnings,
                "plan": plan,
            }
        )

    final_occ = int(current_occ.sum())
    notes = [
        "型材坐标约定：挤出方向=模型 X（0..length）；截面 (u,v) → 模型 (Y,Z)，已平移到 min=0。",
        f"体素仿真分辨率 {res:g} mm（近似预览）：初始占用 {initial_occ} 体素 → 全部工序后 {final_occ} 体素。",
        "每道装夹序输出独立 NC 文件（文件名以 S1_、S2_… 开头）与作业单；调转后需重新找正 G54。",
        "内置 2020/3030/4040/8080 为简化示意截面；实际生产请上传真实截面 DXF 或传入自定义 outer/holes。",
        "CAM 仅生成 G0/G1（矩形面铣/槽/型腔/圆孔螺旋清腔），未包含钻头啄钻、攻丝与 3D 曲面；外部几何可继续用 FreeCAD/OCL 引擎。",
    ]
    if profile.get("note"):
        notes.append(str(profile["note"]))
    return {
        "project": project,
        "profile": profile,
        "length": L,
        "material": {"id": material_id, "name": material.name, "code": material.code, "coolant_advice": material.coolant_advice},
        "machine": {"id": machine_id, "name": machine.name, "short_name": machine.short_name, "has_atc": machine.has_atc,
                    "travel_x": machine.travel_x, "travel_y": machine.travel_y, "travel_z": machine.travel_z},
        "tool_change_mode": tool_change_mode,
        "tools": [tools_by_no[k] for k in sorted(tools_by_no)],
        "simulation": {
            "voxel_mm": res,
            "initial_voxels": initial_occ,
            "final_voxels": final_occ,
            "note": "注意：体素材料去除为近似预览，非实体 B-rep 仿真；不用于尺寸/碰撞签核。",
        },
        "setups": setups_out,
        "warnings": project_warnings,
        "notes": notes,
    }
