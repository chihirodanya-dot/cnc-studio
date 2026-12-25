"""Convert neutral engine results into AICNC Studio's PlanResponse model.

This module imports AICNC Studio's backend models.  It is only imported by the
integrated backend (where the `app` package is importable), never by the
worker processes.
"""
from __future__ import annotations

from typing import Any

from .model import OP_TYPE_MAP, EngineResult, Move, Operation


def _ensure_links(op: Operation) -> list[Move]:
    """Insert safe rapid links whenever consecutive cutting moves are disjoint."""
    out: list[Move] = []
    prev: Move | None = None
    for m in op.moves:
        if prev is not None and m.kind != "rapid":
            gap = ((m.x1 - prev.x2) ** 2 + (m.y1 - prev.y2) ** 2 + (m.z1 - prev.z2) ** 2) ** 0.5
            if gap > 0.003:
                safe = max(op.safe_z, prev.z2, m.z1) + 1.0
                out.append(Move("rapid", prev.x2, prev.y2, prev.z2, prev.x2, prev.y2, safe))
                out.append(Move("rapid", prev.x2, prev.y2, safe, m.x1, m.y1, safe))
        out.append(m)
        prev = m
    return out


def to_ainc_operations(result: EngineResult, machine_has_atc: bool = False) -> list[Any]:
    from app.models.schemas import OperationPlan

    ops: list[Any] = []
    prev_tool: int | None = None
    for idx, op in enumerate(result.operations, start=1):
        mapped = OP_TYPE_MAP.get(op.op_type, "contour_finish")
        feed_xy = max(1, int(op.feed_xy or 600))
        feed_z = max(1, int(op.feed_z or max(60, feed_xy // 3)))
        feed_finish = max(1, int(op.feed_finish or feed_xy))
        tool_change = prev_tool is not None and op.tool_number != prev_tool
        ap = OperationPlan(
            id=op.id,
            order=idx,
            feature_id=f"ext_{op.id}",
            feature_name=op.feature_name or op.label or op.id,
            op_type=mapped,
            op_label=op.label or op.op_type,
            strategy_desc=f"[{result.engine}] {op.op_type}",
            cut_direction_used=op.direction if op.direction in ("climb", "conventional", "na") else "na",
            anti_witness_mark=False,
            spring_pass=False,
            use_cutter_comp=bool(op.use_cutter_comp),
            tool_id=f"ext_tool_{op.tool_number}",
            tool_number=int(op.tool_number),
            tool_name=op.tool_name or f"T{int(op.tool_number):02d}",
            tool_diameter=float(op.tool_diameter or 0.0),
            rpm=int(op.rpm or 0),
            spindle_direction="M03",
            feed_xy=feed_xy,
            feed_z=feed_z,
            feed_finish=feed_finish,
            corner_decel_pct=100,
            step_down=float(op.step_down or 0.0),
            step_over=float(op.step_over or 0.0),
            safe_z=float(op.safe_z or 20.0),
            coolant=bool(op.coolant),
            coolant_mode=op.coolant_mode if op.coolant_mode in ("flood", "mql_mist", "dry_air") else "flood",
            estimated_seconds=round(op.estimated_seconds(), 2),
            status="ok",
            skipped=False,
            messages=list(op.messages or [])[:10],
            tool_change_before=tool_change,
            tool_change_note="",
        )
        ops.append(ap)
        prev_tool = op.tool_number
    return ops


def to_ainc_segments(result: EngineResult) -> list[Any]:
    from app.models.schemas import ToolpathSegment

    segs: list[Any] = []
    for op in result.operations:
        for m in _ensure_links(op):
            comp = m.comp_mode if m.comp_mode in ("G41", "G42", "G40") else None
            role = m.pass_role
            segs.append(
                ToolpathSegment(
                    kind=m.kind,
                    x1=float(m.x1), y1=float(m.y1), z1=float(m.z1),
                    x2=float(m.x2), y2=float(m.y2), z2=float(m.z2),
                    i=m.i, j=m.j,
                    comp_mode=comp,
                    feed=m.feed,
                    pass_role=role,
                    op_id=op.id,
                    tool_number=int(op.tool_number),
                )
            )
    return segs
