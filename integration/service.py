"""Turn neutral external engine results into an AICNC Studio PlanResponse.

The conversion deliberately reuses AICNC Studio's own post-processor and
G-code linter, so external FreeCAD CAM / OpenCAMLib toolpaths go through the
same safety checks, dialect templates and simulation segments as the native
AICNC engine.

Two modes are supported:

* ``build_plan_response``  - external engine only (FreeCAD or OpenCAMLib)
* ``build_hybrid_plan_response`` - AICNC native 2.5D operations + external
  operation(s), merged before post-processing and linting.
"""
from __future__ import annotations

from typing import Any

from .ainc_adapter import to_ainc_operations, to_ainc_segments
from .model import EngineResult


def _assemble(req, operations, segments, *, engine_label: str, warnings: list[str] | None = None,
              warning_paths=None, extra_checks=None):
    from app.data.presets import MACHINES, MATERIALS
    from app.models.schemas import PlanResponse, SafetyCheckItem, SetupSheet
    from app.services.cam_engine import apply_machine_override, describe_origin
    from app.services.gcode_linter import lint_gcode_and_plan
    from app.services.post_processor import generate_gcode_files

    warnings = list(warnings or [])
    base_machine = req.custom_machine if req.custom_machine is not None else MACHINES.get(req.machine_id)
    if base_machine is None:
        raise ValueError(f"未知机床 ID: {req.machine_id}")
    machine = apply_machine_override(base_machine, req.machine_override) if req.machine_override else base_machine
    material = MATERIALS.get(req.part.material_id, MATERIALS["a3_steel"])

    gcode_files = generate_gcode_files(
        part=req.part,
        machine=machine,
        material=material,
        tool_change_mode=req.tool_change_mode,
        operations=operations,
        segments=segments,
        use_line_numbers=bool(req.use_line_numbers),
        include_flip_setup=False,  # external/STEP coordinates are the job WCS; no auto flip fixture
        work_rotation_deg=0.0,
        include_dry_run_trace=False,
        include_soft_jaw_fixture=False,
        use_hsm_smoothing=bool(req.use_hsm_smoothing),
        custom_gcode=req.custom_gcode,
    )
    safety_checks, can_export = lint_gcode_and_plan(
        part=req.part,
        machine=machine,
        tool_change_mode=req.tool_change_mode,
        operations=operations,
        gcode_files=gcode_files,
        segments=segments,
    )

    provenance = SafetyCheckItem(
        id="ext_engine_provenance",
        title=f"刀路来源：{engine_label}",
        status="ok",
        detail=(
            f"{len(operations)} 道工序、{len(segments)} 段刀路；外部段随后进入 AICNC 后处理与 G 代码安检。"
            "坐标使用 STEP/STL 原始坐标系（顶部 Z0 必须与毛坯定义一致，按需在机床上偏置）。"
        ),
        suggestion="",
    )
    safety_checks.insert(0, provenance)
    if extra_checks:
        safety_checks.extend(extra_checks)
    for w in warnings[:5]:
        safety_checks.append(
            SafetyCheckItem(
                id="ext_engine_warning",
                title="外部 CAM 引擎提示",
                status="warn",
                detail=str(w),
                suggestion="查看 worker 日志并确认工艺参数。",
            )
        )

    # Tool sequence / setup sheet (AICNC requires a complete setup sheet)
    tool_sequence: list[dict] = []
    seen: set[int] = set()
    for op in operations:
        if op.tool_number and op.tool_number not in seen:
            seen.add(op.tool_number)
            tool_sequence.append(
                {
                    "step": len(tool_sequence) + 1,
                    "tool_number": f"T{op.tool_number:02d}",
                    "tool_name": op.tool_name,
                    "diameter": op.tool_diameter,
                    "min_stickout_mm": round(max(12.0, op.tool_diameter * 2.0), 1),
                    "rpm": op.rpm,
                    "ops": [o.feature_name for o in operations if o.tool_number == op.tool_number],
                }
            )
    tool_groups = 0
    prev_t: int | None = None
    for op in operations:
        if prev_t is None or op.tool_number != prev_t:
            tool_groups += 1
            prev_t = op.tool_number
    tool_changes = max(0, tool_groups - 1)
    change_sec = tool_changes * (10.0 if machine.has_atc else 120.0)
    total_sec = round(sum(op.estimated_seconds for op in operations) + change_sec, 1)

    p = req.part
    stock_desc = f"{p.stock_x:g} × {p.stock_y:g} × {p.stock_z:g} mm"
    mode_desc = {
        "split_by_tool": "手动换刀 · 按刀分文件（每把刀重新对 Z0）",
        "manual_m00": "手动换刀 · 单文件 M00 暂停",
        "atc": "自动换刀 ATC（Txx M06 + G43 Hxx）",
    }.get(req.tool_change_mode, "")
    reminders = [
        f"刀路来源：{engine_label}。坐标原点以 STEP 模型坐标系为准；请在机床上按模型基准找正，并核对毛坯顶面 Z0。",
        f"毛坯：{stock_desc}；材料：{material.name}。",
        f"对刀原点说明：{describe_origin(p)}。",
        material.coolant_advice,
        "首次试切请先用单段/低倍率并确认首件，仿真与 G 代码检查不能替代实际对刀与空跑。",
    ]
    if machine.has_atc:
        reminders.append("ATC 模式：请确认刀库刀号 T/H 与程序一致。")
    else:
        reminders.append("无刀库：每次换刀后重新对当前刀具的 Z0；核对 G43 与刀号对应关系。")

    setup_sheet = SetupSheet(
        part_name=p.name,
        machine_name=f"{machine.name}（主轴 {machine.spindle_kw}kW / 最高 {machine.max_rpm}RPM）",
        material_name=material.name,
        stock_size_text=stock_desc,
        part_size_text=f"{p.length_x:g} × {p.width_y:g} × {p.thickness_z:g} mm",
        origin_desc=describe_origin(p),
        min_vise_clearance_mm=round(max(4.0, min(p.thickness_z, 10.0)), 1),
        tool_change_mode_desc=mode_desc,
        tool_sequence=tool_sequence,
        operator_reminders=reminders,
    )

    return PlanResponse(
        machine=machine,
        material=material,
        tool_change_mode=req.tool_change_mode,
        operations=operations,
        toolpath_segments=segments,
        safety_checks=safety_checks,
        can_export=bool(can_export and gcode_files),
        total_estimated_seconds=total_sec,
        tool_changes_count=tool_changes,
        gcode_files=gcode_files,
        setup_sheet=setup_sheet,
        warning_paths=list(warning_paths or []),
    )


def build_plan_response(req, result: EngineResult):
    """Return an AICNC PlanResponse for an external-engine-only job."""
    if not result.ok:
        raise ValueError(f"external engine '{result.engine}' failed: {result.error or 'unknown error'}")
    if not result.operations:
        raise ValueError(f"external engine '{result.engine}' returned no operations")
    operations = to_ainc_operations(result)
    segments = to_ainc_segments(result)
    return _assemble(
        req,
        operations,
        segments,
        engine_label=result.engine,
        warnings=result.warnings,
    )


def run_builtin_result(req, part=None, machine=None, material=None, tools=None):
    """Run AICNC's native engine and return its operations/segments."""
    from app.data.presets import DEFAULT_TOOLS, MACHINES, MATERIALS
    from app.services.cam_engine import (
        apply_machine_override,
        build_skipped_warning_paths,
        generate_operations_and_toolpaths,
    )

    part = part if part is not None else req.part
    base_machine = req.custom_machine if req.custom_machine is not None else MACHINES.get(req.machine_id)
    if base_machine is None:
        raise ValueError(f"未知机床 ID: {req.machine_id}")
    machine = machine or (
        apply_machine_override(base_machine, req.machine_override) if req.machine_override else base_machine
    )
    material = material or MATERIALS.get(part.material_id, MATERIALS["a3_steel"])
    all_tools = tools if tools is not None else (req.tools if req.tools else DEFAULT_TOOLS)
    enabled_tools = [t for t in all_tools if getattr(t, "enabled", True)]
    feed_scale = (
        max(0.4, min(1.5, float(req.machine_override.feed_scale)))
        if (req.machine_override and req.machine_override.feed_scale is not None)
        else 1.0
    )
    operations, segments, tool_changes = generate_operations_and_toolpaths(
        part=part,
        machine=machine,
        material=material,
        tools=enabled_tools,
        overrides=req.overrides,
        use_arcs=req.use_arcs,
        cut_aggressiveness=req.cut_aggressiveness,
        minimize_tool_changes=req.minimize_tool_changes,
        feed_scale=feed_scale,
        global_cut=req.global_cut,
    )
    return {
        "machine": machine,
        "material": material,
        "operations": operations,
        "segments": segments,
        "tool_changes": tool_changes,
        "warning_paths": build_skipped_warning_paths(part, operations),
    }


def build_hybrid_plan_response(req, external: EngineResult):
    """AICNC native 2.5D ops + external FreeCAD/OCL ops, merged and validated.

    External operations are appended after native operations, their IDs are
    namespaced (ext_/ext_seg) and any tool-number collision with a different
    native tool is resolved by allocating the next free T-number.
    """
    if not external.ok:
        raise ValueError(f"external engine '{external.engine}' failed: {external.error or 'unknown error'}")
    if not external.operations:
        raise ValueError(f"external engine '{external.engine}' returned no operations")

    native = run_builtin_result(req)
    ops = list(native["operations"])
    segs = list(native["segments"])

    existing_tools: dict[int, tuple[float, str]] = {
        int(o.tool_number): (float(o.tool_diameter), str(o.tool_name))
        for o in ops
        if int(o.tool_number) > 0
    }
    ext_ops = to_ainc_operations(external)
    ext_segs = to_ainc_segments(external)

    # Resolve tool number collisions between native and external tool tables.
    remap: dict[int, int] = {}
    used_numbers = set(existing_tools)
    next_free = max(used_numbers or {89}) + 1
    for eo in ext_ops:
        t = int(eo.tool_number)
        if t in remap:
            continue
        if t not in used_numbers:
            remap[t] = t
            used_numbers.add(t)
            continue
        native_d, native_name = existing_tools[t]
        if abs(native_d - float(eo.tool_diameter)) <= 0.01:
            remap[t] = t  # same diameter -> assume same tool
        else:
            while next_free in used_numbers:
                next_free += 1
            remap[t] = next_free
            used_numbers.add(next_free)
            next_free += 1
    for eo in ext_ops:
        eo.tool_number = remap.get(int(eo.tool_number), int(eo.tool_number))
    for es in ext_segs:
        es.tool_number = remap.get(int(es.tool_number), int(es.tool_number))

    # Namespace op ids and append in order after the native operations.
    base_order = max([int(o.order) for o in ops] or [0])
    max_id_num = len(ops) + 1
    for i, eo in enumerate(ext_ops):
        old_id = eo.id
        new_id = f"ext_{old_id}"
        eo.id = new_id
        eo.order = base_order + i + 1
        eo.feature_id = f"ext_{eo.feature_id}"
        eo.feature_name = f"[{external.engine}] {eo.feature_name}"
        eo.tool_change_before = bool(ops) and (i == 0 or ext_ops[i - 1].tool_number != eo.tool_number)
        for seg in ext_segs:
            if seg.op_id == old_id:
                seg.op_id = new_id
        ops.append(eo)
    segs.extend(ext_segs)

    return _assemble(
        req,
        ops,
        segs,
        engine_label=f"hybrid (AICNC native + {external.engine})",
        warnings=external.warnings,
        warning_paths=native.get("warning_paths") or [],
    )
