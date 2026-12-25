"""Lightweight deterministic 2.5D CAM for extrusion multi-setup jobs.

Operations are defined in the *setup-local* coordinate system: local +Z is the
tool axis (out of the fixture), Z = 0 is the top surface of the reoriented
stock, material lies below (Z <= 0).  Local X/Y are non-negative, starting at
the stock's minimum corner after reorientation.

Supported operations (flat end mills only, all motions G0/G1):
  face    rectangle (center x,y, length along X, width along Y) skim
  slot    rectangular slot (center x,y, length, width, depth)
  pocket  rectangular pocket (same geometry as slot; clearing zigzag)
  hole    circular hole (helical / concentric clearing, optional through)
"""
from __future__ import annotations

import math
from typing import Any

from integration.model import Move

EXTRUSION_OP_TYPE = {
    "face": "face_mill",
    "slot": "pocket_adaptive",
    "pocket": "pocket_adaptive",
    "hole": "helical_bore",
}


class Writer:
    def __init__(self, safe_z: float, feed_xy: int, feed_z: int):
        self.safe_z = float(safe_z)
        self.feed_xy = int(feed_xy)
        self.feed_z = int(feed_z)
        self.moves: list[Move] = []
        self.x = 0.0
        self.y = 0.0
        self.z = self.safe_z

    def _emit(self, kind: str, x: float, y: float, z: float, feed=None):
        self.moves.append(
            Move(kind=kind, x1=self.x, y1=self.y, z1=self.z, x2=x, y2=y, z2=z, feed=feed)
        )
        self.x, self.y, self.z = x, y, z

    def rapid_z(self, z: float):
        if abs(z - self.z) < 1e-6:
            return
        self._emit("rapid", self.x, self.y, z)

    def rapid_xy(self, x: float, y: float):
        if abs(x - self.x) < 1e-6 and abs(y - self.y) < 1e-6:
            return
        self._emit("rapid", x, y, self.z)

    def plunge(self, z: float, feed=None):
        if z >= self.z - 1e-6:
            return
        self._emit("plunge", self.x, self.y, z, feed if feed is not None else self.feed_z)

    def cut(self, x: float, y: float, z=None, feed=None, kind: str = "cut"):
        if z is None:
            z = self.z
        if abs(x - self.x) < 1e-9 and abs(y - self.y) < 1e-9 and abs(z - self.z) < 1e-9:
            return
        if kind == "cut" and abs(x - self.x) < 1e-6 and abs(y - self.y) < 1e-6 and z < self.z - 1e-6:
            kind = "plunge"
        self._emit(kind, x, y, z, feed if feed is not None else (self.feed_z if kind == "plunge" else self.feed_xy))

    def finish(self):
        self.rapid_z(self.safe_z)


def _levels(z_bottom: float, step_down: float) -> list[float]:
    zb = float(z_bottom)
    if zb >= -1e-9:
        return []
    sd = max(0.05, abs(float(step_down)))
    out: list[float] = []
    z = -sd
    while z > zb + 1e-9:
        out.append(round(z, 4))
        z -= sd
        if len(out) > 5000:
            break
    out.append(round(zb, 4))
    return out


def _rect_clear(w: Writer, op: dict, tool: dict, *, default_step_down: float, default_step_over: float):
    td = float(tool["diameter"])
    r = td / 2.0
    cx = float(op["x"]); cy = float(op["y"])
    L = float(op["length"]); W = float(op["width"])
    zb = float(op.get("z_bottom", -default_step_down))
    safe = w.safe_z
    sd = abs(float(op.get("step_down", default_step_down)))
    levels = _levels(zb, sd)
    if not levels:
        return ["z_bottom must be < 0 for cutting operations"]
    xmin, xmax = cx - L / 2.0, cx + L / 2.0
    ymin, ymax = cy - W / 2.0, cy + W / 2.0
    if W < td * 0.98:
        # slot narrower than the cutter: single centre-line pass along local X
        x_start, x_end = xmin, xmax
        ys = [cy]
    else:
        ux0, ux1 = xmin + r, xmax - r
        uy0, uy1 = ymin + r, ymax - r
        if ux1 < ux0:
            ux0 = ux1 = (xmin + xmax) / 2.0
        if uy1 < uy0:
            uy0 = uy1 = (ymin + ymax) / 2.0
        usable_w = uy1 - uy0
        step = float(op.get("step_over", default_step_over))
        step = max(0.25, min(step, max(0.25, td * 0.85)))
        if usable_w <= 1e-6:
            ys = [(uy0 + uy1) / 2.0]
        else:
            n = max(1, int(math.ceil(usable_w / step - 1e-9)))
            ys = [uy0 + usable_w * i / n for i in range(n + 1)]
        x_start, x_end = ux0, ux1
    for z in levels:
        for i, yy in enumerate(ys):
            left_to_right = (i % 2 == 0)
            xs, xe = (x_start, x_end) if left_to_right else (x_end, x_start)
            w.rapid_z(safe)
            w.rapid_xy(xs, yy)
            w.plunge(z)
            w.cut(xe, yy, z)
        w.rapid_z(safe)
    return []


def _hole_generate(w: Writer, op: dict, tool: dict, ctx: dict):
    td = float(tool["diameter"])
    D = float(op.get("diameter", 0.0))
    if D <= 0:
        return ["hole diameter must be > 0"]
    if D < td - 1e-6:
        return [f"hole diameter {D} is smaller than tool diameter {td}; operation skipped"]
    cx = float(op["x"]); cy = float(op["y"])
    if "z_bottom" in op and op["z_bottom"] is not None:
        zb = float(op["z_bottom"])
    elif op.get("through"):
        zb = -float(ctx["local_height"]) - 0.5
    else:
        zb = -float(op.get("depth", min(10.0, float(ctx["local_height"]))))
    if zb >= -1e-9:
        return ["hole z_bottom must be < 0"]
    sd = abs(float(op.get("step_down", 0.8)))
    levels = _levels(zb, sd)
    if not levels:
        return ["invalid hole depth"]
    safe = w.safe_z
    r_tool = td / 2.0
    Rpath = max(0.0, (D - td) / 2.0)
    step_over = float(op.get("step_over", max(0.6, td * 0.5)))
    step_over = max(0.3, min(step_over, max(0.3, td * 0.8)))
    radii: list[float] = [0.0]
    if Rpath > 0.05:
        cur = step_over
        while cur < Rpath - 1e-6:
            radii.append(round(cur, 4))
            cur += step_over
        radii.append(round(Rpath, 4))
    nseg = 24 if Rpath > 0.05 else 0
    for z in levels:
        w.rapid_z(safe)
        w.rapid_xy(cx, cy)
        w.plunge(z)
        for rr in radii:
            if rr <= 0.02:
                continue
            w.cut(cx + rr, cy, z)
            for k in range(1, nseg + 1):
                ang = 2.0 * math.pi * k / nseg
                w.cut(cx + rr * math.cos(ang), cy + rr * math.sin(ang), z)
        w.rapid_z(safe)
    return []


def _estimate_seconds(moves: list[Move], feed_xy: int, feed_z: int) -> float:
    total = 0.0
    for m in moves:
        L = m.length_xyz
        if m.kind == "rapid":
            total += L / 6000.0 * 60.0
        elif m.kind == "plunge" or (m.kind in ("cut", "helix") and m.length_xy < 0.02):
            total += L / max(1, int(m.feed or feed_z)) * 60.0
        else:
            total += L / max(1, int(m.feed or feed_xy)) * 60.0
    return round(total, 2)


def generate_setup(setup_spec: dict, tools_by_no: dict[int, dict], ctx: dict) -> dict[str, Any]:
    """Generate AICNC operations/segments + a neutral result for one setup.

    Returns {"operations": [OperationPlan], "segments": [ToolpathSegment], "warnings": [...],
             "neutral": [ {id, kind, label, moves, ...} ]}
    """
    from app.models.schemas import OperationPlan, ToolpathSegment

    ops_spec = setup_spec.get("operations") or []
    warnings: list[str] = []
    operations = []
    segments = []
    neutral = []
    order = 0
    seen_ids: set[str] = set()
    for raw in ops_spec:
        if not isinstance(raw, dict):
            warnings.append("operation entry is not an object; skipped")
            continue
        otype = str(raw.get("type", "")).lower()
        if otype not in ("face", "slot", "pocket", "hole"):
            warnings.append(f"unsupported operation type {otype!r}; skipped")
            continue
        tnum = int(raw.get("tool_number", setup_spec.get("tool_number", 1)))
        tool = tools_by_no.get(tnum)
        if tool is None:
            warnings.append(f"operation {raw.get('id')} references unknown tool T{tnum}; skipped")
            continue
        if float(tool.get("diameter", 0.0)) <= 1e-6:
            warnings.append(f"tool T{tnum} has invalid diameter; skipped")
            continue
        oid = str(raw.get("id") or f"{otype}_{order + 1}")
        if oid in seen_ids:
            oid = f"{oid}_{order + 1}"
        seen_ids.add(oid)
        order += 1
        label = str(raw.get("label") or {
            "face": "面铣/侧铣平面",
            "slot": "铣槽",
            "pocket": "型腔/矩形清腔",
            "hole": "圆孔加工",
        }.get(otype, otype))
        feature_name = str(raw.get("feature_name") or label)
        safe_z = float(raw.get("safe_z", 10.0))
        rpm = int(raw.get("rpm", tool.get("rpm", 9000)))
        feed_xy = int(raw.get("feed_xy", tool.get("feed_xy", 900)))
        feed_z = int(raw.get("feed_z", tool.get("feed_z", max(60, feed_xy // 4))))
        w = Writer(safe_z, feed_xy, feed_z)
        if otype == "face":
            step_down = float(raw.get("step_down", 0.5))
            step_over = float(raw.get("step_over", tool["diameter"] * 0.6))
            warns = _rect_clear(w, raw, tool, default_step_down=step_down, default_step_over=step_over)
        elif otype in ("slot", "pocket"):
            step_down = float(raw.get("step_down", 1.0))
            step_over = float(raw.get("step_over", tool["diameter"] * 0.55))
            warns = _rect_clear(w, raw, tool, default_step_down=step_down, default_step_over=step_over)
        else:  # hole
            step_down = float(raw.get("step_down", 0.8))
            step_over = float(raw.get("step_over", tool["diameter"] * 0.5))
            warns = _hole_generate(w, raw, tool, ctx)
        w.finish()
        warnings.extend(f"{oid}: {x}" for x in warns)
        moves = w.moves
        est = _estimate_seconds(moves, feed_xy, feed_z)
        mapped = EXTRUSION_OP_TYPE.get(otype, "pocket_adaptive")
        if mapped == "helical_bore":
            op = OperationPlan(
                id=oid, order=order, feature_id=f"extr_{oid}", feature_name=feature_name,
                op_type="helical_bore", op_label=label, strategy_desc=f"[extrusion] {otype}",
                cut_direction_used="climb", tool_id=f"t{tool.get('tool_number', tnum)}",
                tool_number=int(tool.get("tool_number", tnum)), tool_name=str(tool.get("name", f"T{tnum}")),
                tool_diameter=float(tool["diameter"]), flute_length=float(tool.get("flute_length", 18.0)),
                stickout=float(tool.get("stickout", max(25.0, float(tool.get("flute_length", 18.0)) + 8.0))),
                shank_diameter=float(tool.get("shank_diameter", tool["diameter"])),
                rpm=rpm, spindle_direction="M03", feed_xy=feed_xy, feed_z=feed_z, feed_finish=feed_xy,
                step_down=step_down, step_over=step_over, safe_z=safe_z, coolant=bool(raw.get("coolant", True)),
                coolant_mode=str(raw.get("coolant_mode", tool.get("coolant_mode", "mql_mist"))),
                estimated_seconds=est, status="ok", skipped=False, messages=warns[:5],
            )
        else:
            op = OperationPlan(
                id=oid, order=order, feature_id=f"extr_{oid}", feature_name=feature_name,
                op_type=mapped, op_label=label, strategy_desc=f"[extrusion] {otype}",
                cut_direction_used="climb", tool_id=f"t{tool.get('tool_number', tnum)}",
                tool_number=int(tool.get("tool_number", tnum)), tool_name=str(tool.get("name", f"T{tnum}")),
                tool_diameter=float(tool["diameter"]), flute_length=float(tool.get("flute_length", 18.0)),
                stickout=float(tool.get("stickout", max(25.0, float(tool.get("flute_length", 18.0)) + 8.0))),
                shank_diameter=float(tool.get("shank_diameter", tool["diameter"])),
                rpm=rpm, spindle_direction="M03", feed_xy=feed_xy, feed_z=feed_z, feed_finish=feed_xy,
                step_down=step_down, step_over=step_over, safe_z=safe_z, coolant=bool(raw.get("coolant", True)),
                coolant_mode=str(raw.get("coolant_mode", tool.get("coolant_mode", "mql_mist"))),
                estimated_seconds=est, status="ok", skipped=False, messages=warns[:5],
            )
        segs = []
        for m in moves:
            segs.append(
                ToolpathSegment(
                    kind=m.kind, x1=float(m.x1), y1=float(m.y1), z1=float(m.z1),
                    x2=float(m.x2), y2=float(m.y2), z2=float(m.z2),
                    i=m.i, j=m.j, feed=m.feed, pass_role=m.pass_role, comp_mode=m.comp_mode,
                    op_id=oid, tool_number=int(tool.get("tool_number", tnum)),
                )
            )
        operations.append(op)
        segments.extend(segs)
        neutral.append(
            {
                "id": oid, "kind": otype, "label": label, "moves": moves,
                "tool_number": int(tool.get("tool_number", tnum)), "rpm": rpm,
                "feed_xy": feed_xy, "feed_z": feed_z, "safe_z": safe_z,
            }
        )
    return {"operations": operations, "segments": segments, "warnings": warnings, "neutral": neutral}
