"""Feature-based 2.5D CAM generators used for stock↔finished difference parts.

All coordinates are in the setup-local frame (same convention as extrusion/cam.py):
X/Y plan coordinates, Z = 0 at the rotated stock top, material below Z <= 0.
Generators return ``Move`` lists (integration.model.Move) that can be converted
into AICNC ToolpathSegment / OperationPlan objects via ``build_operation``.
"""
from __future__ import annotations

import math
from typing import Any

from integration.model import Move
from integration.extrusion.cam import Writer, _estimate_seconds


def _levels(top_z: float, zb: float, step_down: float) -> list[float]:
    """Depth levels below ``top_z`` down to ``zb`` (inclusive)."""
    sd = max(0.05, abs(float(step_down)))
    zb = float(zb)
    if zb >= top_z - 1e-9:
        return []
    out: list[float] = []
    z = top_z - sd
    guard = 0
    while z > zb + 1e-6:
        out.append(round(z, 4))
        z -= sd
        guard += 1
        if guard > 5000:
            break
    if not out or abs(out[-1] - zb) > 1e-6:
        out.append(round(zb, 4))
    return out


def _stroke(w: Writer, pts: list[tuple[float, float]], z: float, approach_z: float):
    w.rapid_z(w.safe_z)
    w.rapid_xy(float(pts[0][0]), float(pts[0][1]))
    w.rapid_z(approach_z)
    w.plunge(z)
    for px, py in pts[1:]:
        w.cut(float(px), float(py), z)


def _linestrings(geom):
    if geom.is_empty:
        return []
    t = geom.geom_type
    if t == "LineString":
        return [geom] if geom.length > 1e-9 else []
    if t in ("MultiLineString", "GeometryCollection"):
        out = []
        for g in geom.geoms:
            out.extend(_linestrings(g))
        return out
    return []


def _polygons(geom):
    if geom.is_empty:
        return []
    t = geom.geom_type
    if t == "Polygon":
        return [geom] if geom.area > 1e-9 else []
    if t in ("MultiPolygon", "GeometryCollection"):
        out = []
        for g in geom.geoms:
            out.extend(_polygons(g))
        return out
    return []


def pocket_polygon_moves(poly, tool: dict, *, safe_z: float, approach_z: float,
                         z_top: float, z_bottom: float, step_down: float, step_over: float,
                         feed_xy: int | None = None, feed_z: int | None = None,
                         contour_finish: bool = True, corner_quad_segs: int = 12):
    """Clear an arbitrary (multi)polygon pocket with a flat end mill.

    * raster passes across the inward-offset region (tool-centre valid area),
    * optional contour-finishing pass along the eroded boundary at every depth.
    Returns ``(moves, stats)``; raises ``ValueError`` if the tool cannot enter.
    """
    from shapely.geometry import LineString

    r = float(tool["diameter"]) / 2.0
    w = Writer(safe_z, int(feed_xy if feed_xy is not None else tool["feed_xy"]),
               int(feed_z if feed_z is not None else tool["feed_z"]))
    inner = poly.buffer(-r, quad_segs=corner_quad_segs)
    parts = _polygons(inner)
    if not parts:
        raise ValueError(f"tool Ø{tool['diameter']} cannot enter polygon (eroded region empty)")
    levels = _levels(z_top, z_bottom, step_down)
    stats = {"strokes": 0, "cut_length": 0.0, "levels": len(levels), "eroded_area": round(inner.area, 3)}
    prev_level_z = [None] * len(parts)
    for z in levels:
        for gi, g in enumerate(parts):
            # For deeper levels, rapid down only to just above the previous cut level at the
            # (already cleared) chain start, then feed only the incremental step_down.
            rapid_z_pre = approach_z if prev_level_z[gi] is None else min(approach_z, prev_level_z[gi] + 0.2)
            minx, miny, maxx, maxy = g.bounds
            wd, ht = maxx - minx, maxy - miny
            strokes: list[list[tuple[float, float]]] = []
            if wd >= ht:
                n = max(1, int(math.ceil(ht / max(0.05, float(step_over)) - 1e-9)))
                ys = [miny + (i + 0.5) * ht / n for i in range(n)]
                for yi in ys:
                    inter = g.intersection(LineString([(minx - 1.0, yi), (maxx + 1.0, yi)]))
                    for ls in _linestrings(inter):
                        strokes.append([(float(x), float(y)) for x, y in ls.coords])
            else:
                n = max(1, int(math.ceil(wd / max(0.05, float(step_over)) - 1e-9)))
                xs = [minx + (i + 0.5) * wd / n for i in range(n)]
                for xi in xs:
                    inter = g.intersection(LineString([(xi, miny - 1.0), (xi, maxy + 1.0)]))
                    for ls in _linestrings(inter):
                        strokes.append([(float(x), float(y)) for x, y in ls.coords])
            # Build the ordered list of cutting chains at this depth: raster strokes + finish contours.
            chains: list[list[tuple[float, float]]] = []
            valid_strokes = []
            for pts in strokes:
                if len(pts) >= 2:
                    valid_strokes.append(pts)
            for idx, pts in enumerate(valid_strokes):
                chains.append(pts[::-1] if idx % 2 == 1 else pts)
            if contour_finish:
                rings = [list(g.exterior.coords)] + [list(rr.coords) for rr in g.interiors]
                for ring in rings:
                    pts = [(float(x), float(y)) for x, y in ring]
                    if len(pts) >= 3:
                        if pts[0] != pts[-1]:
                            pts.append(pts[0])
                        chains.append(pts)
            if not chains:
                continue
            allow = g.buffer(0.02, join_style=1)  # connectors must stay inside the tool-centre valid area
            # Start the first chain of this part at this depth.
            first = chains[0]
            w.rapid_z(w.safe_z)
            w.rapid_xy(first[0][0], first[0][1])
            w.rapid_z(rapid_z_pre)
            w.plunge(z)
            for pi, (px, py) in enumerate(first[1:]):
                w.cut(px, py, z)
            stats["strokes"] += 1
            stats["cut_length"] += sum(math.hypot(first[i + 1][0] - first[i][0], first[i + 1][1] - first[i][1]) for i in range(len(first) - 1))
            for pts in chains[1:]:
                start = (pts[0][0], pts[0][1])
                connector = LineString([(w.x, w.y), start])
                if allow.covers(connector):
                    # stay down and link directly to the next chain (continuous zig-zag)
                    w.cut(start[0], start[1], z)
                else:
                    w.rapid_z(w.safe_z)
                    w.rapid_xy(start[0], start[1])
                    w.rapid_z(rapid_z_pre)
                    w.plunge(z)
                for px, py in pts[1:]:
                    w.cut(px, py, z)
                stats["strokes"] += 1
                stats["cut_length"] += sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
            w.rapid_z(w.safe_z)
            prev_level_z[gi] = z
    w.finish()
    stats["cut_length"] = round(stats["cut_length"], 1)
    return w.moves, stats


def circle_hole_moves(cx: float, cy: float, hole_dia: float, tool_dia: float, *,
                      safe_z: float, approach_z: float, z_top: float, z_bottom: float,
                      step_down: float, feed_xy: int, feed_z: int, segments: int = 32):
    """Circular pocket/hole cleared by full circles at each depth level (flat end mill)."""
    if tool_dia > hole_dia + 1e-6:
        raise ValueError(f"tool Ø{tool_dia} larger than hole Ø{hole_dia}")
    R = max(0.0, (float(hole_dia) - float(tool_dia)) / 2.0)
    w = Writer(safe_z, int(feed_xy), int(feed_z))
    levels = _levels(z_top, z_bottom, step_down)
    segs = 32 if segments <= 0 else int(segments)
    for li, z in enumerate(levels):
        rapid_z_pre = approach_z if li == 0 else min(approach_z, levels[li - 1] + 0.2)
        w.rapid_z(safe_z)
        w.rapid_xy(cx, cy)
        w.rapid_z(rapid_z_pre)
        w.plunge(z)
        if R > 0.05:
            w.cut(cx + R, cy, z)
            for k in range(1, segs + 1):
                ang = 2.0 * math.pi * k / segs
                w.cut(cx + R * math.cos(ang), cy + R * math.sin(ang), z)
    w.finish()
    return w.moves, {"levels": len(levels), "path_radius": round(R, 3), "cut_length": round(len(levels) * 2 * math.pi * R, 1) if R > 0.05 else 0.0}


def arm_gap_moves(cx: float, half_len: float, y_low: float, y_high: float, tool_dia: float, *,
                  safe_z: float, approach_z: float, z_top: float, z_bottom: float,
                  step_down: float, feed_xy: int, feed_z: int):
    """Thin fin removal: a gap of width 2*half_len in X through a thin rib [y_low, y_high]
    with *flat* end walls. Tool centre line along X at mid-height plus vertical sweeps at
    x = cx ± (half_len - r) that square the two end walls. Material beyond the gap in X is
    never cut (tool circle only touches x = cx ± half_len at the sweep lines).
    """
    r = tool_dia / 2.0
    yc = (y_low + y_high) / 2.0
    xl = cx - half_len + r
    xr = cx + half_len - r
    w = Writer(safe_z, int(feed_xy), int(feed_z))
    levels = _levels(z_top, z_bottom, step_down)
    for li, z in enumerate(levels):
        rapid_z_pre = approach_z if li == 0 else min(approach_z, levels[li - 1] + 0.2)
        _stroke(w, [(xl, yc), (xr, yc)], z, rapid_z_pre)
        _stroke(w, [(xr, y_low), (xr, y_high)], z, rapid_z_pre)
        _stroke(w, [(xl, y_low), (xl, y_high)], z, rapid_z_pre)
    w.finish()
    return w.moves, {"levels": len(levels), "strokes": len(levels) * 3}


def open_end_trim_moves(x_open_center: float, x_wall_center: float, y_low: float, y_high: float, tool_dia: float, *,
                        safe_z: float, approach_z: float, z_top: float, z_bottom: float,
                        step_down: float, feed_xy: int, feed_z: int):
    """Trim a thin rib from an open stock end (start centre at the open end, flat wall at x_wall_center)."""
    yc = (y_low + y_high) / 2.0
    w = Writer(safe_z, int(feed_xy), int(feed_z))
    levels = _levels(z_top, z_bottom, step_down)
    for li, z in enumerate(levels):
        rapid_z_pre = approach_z if li == 0 else min(approach_z, levels[li - 1] + 0.2)
        _stroke(w, [(x_open_center, yc), (x_wall_center, yc)], z, rapid_z_pre)
        _stroke(w, [(x_wall_center, y_low), (x_wall_center, y_high)], z, rapid_z_pre)
    w.finish()
    return w.moves, {"levels": len(levels), "strokes": len(levels) * 2}


def deep_thin_slot_moves(x0: float, x1: float, y0: float, y1: float, tool_dia: float, *,
                         safe_z: float, approach_z: float, z_top: float, z_bottom: float,
                         step_down: float, feed_xy: int, feed_z: int):
    """Deep narrow rectangular pocket (both walls finished, two passes across Y).

    Uses a continuous descending zig-zag: at the end of each level the tool plunges
    step_down at an already-cleared corner and zig-zags back, avoiding full retracts
    and repeated air plunges. Only the final retract goes to safe Z.
    Tool diameter must be <= (y1-y0) so that tool centre passes at y0+r / y1-r both fit.
    """
    r = tool_dia / 2.0
    if (y1 - y0) < tool_dia - 1e-6:
        raise ValueError("tool diameter larger than narrow slot width; cannot finish both Y walls")
    xa, xb = x0 + r, x1 - r
    ya, yb = y0 + r, y1 - r
    if xb <= xa or yb < ya - 1e-9:
        raise ValueError("slot too small for tool")
    w = Writer(safe_z, int(feed_xy), int(feed_z))
    levels = _levels(z_top, z_bottom, step_down)
    if not levels:
        return [], {"levels": 0}
    w.rapid_z(safe_z)
    w.rapid_xy(xa, ya)
    w.rapid_z(approach_z)
    cur_y = ya
    other = yb
    for li, z in enumerate(levels):
        w.plunge(z)
        w.cut(xb, cur_y, z)
        if abs(other - cur_y) > 1e-9:
            w.cut(xb, other, z)
        w.cut(xa, other, z)
        cur_y, other = other, cur_y
    w.finish()
    return w.moves, {"levels": len(levels), "stroke": "continuous zigzag", "passes_across_y": 2 if abs(yb - ya) > 1e-9 else 1}


def build_operation(op_id: str, label: str, feature_name: str, op_type: str, moves: list[Move], tool: dict, *,
                    order: int, safe_z: float, step_down: float, step_over: float,
                    rpm: int | None = None, feed_xy: int | None = None, feed_z: int | None = None,
                    coolant: bool = True, coolant_mode: str | None = None, description: str = "") -> tuple[Any, list[Any], dict]:
    """Convert Move list + tool info into AICNC OperationPlan / ToolpathSegment objects."""
    from app.models.schemas import OperationPlan, ToolpathSegment

    tnum = int(tool["tool_number"])
    rpm_v = int(rpm if rpm is not None else tool["rpm"])
    fxy = int(feed_xy if feed_xy is not None else tool["feed_xy"])
    fz = int(feed_z if feed_z is not None else tool["feed_z"])
    est = _estimate_seconds(moves, fxy, fz)
    op = OperationPlan(
        id=op_id, order=order, feature_id=f"auto_{op_id}", feature_name=feature_name,
        op_type=op_type, op_label=label,
        strategy_desc=description or f"[feature CAM] {op_id}",
        cut_direction_used="climb", tool_id=f"t{tnum}", tool_number=tnum,
        tool_name=str(tool.get("name", f"T{tnum}")), tool_diameter=float(tool["diameter"]),
        flute_length=float(tool.get("flute_length", 10.0)),
        stickout=float(tool.get("stickout", max(20.0, float(tool.get("flute_length", 10.0)) + 8.0))),
        shank_diameter=float(tool.get("shank_diameter", tool["diameter"])),
        rpm=rpm_v, spindle_direction="M03", feed_xy=fxy, feed_z=fz, feed_finish=fxy,
        step_down=float(step_down), step_over=float(step_over), safe_z=float(safe_z),
        coolant=bool(coolant), coolant_mode=str(coolant_mode or tool.get("coolant_mode", "flood")),
        estimated_seconds=est, status="ok", skipped=False, messages=[],
    )
    segs = []
    for m in moves:
        segs.append(ToolpathSegment(
            kind=m.kind, x1=float(m.x1), y1=float(m.y1), z1=float(m.z1),
            x2=float(m.x2), y2=float(m.y2), z2=float(m.z2),
            i=m.i, j=m.j, feed=m.feed, pass_role=m.pass_role, comp_mode=m.comp_mode,
            op_id=op_id, tool_number=tnum,
        ))
    neutral = {"id": op_id, "moves": moves, "tool_number": tnum, "tool_diameter": float(tool["diameter"])}
    return op, segs, neutral
