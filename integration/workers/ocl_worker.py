#!/usr/bin/env python
"""OpenCAMLib worker for the AICNC Studio integration.

Usage:
    <python-with-opencamlib> ocl_worker.py <spec.json> <out.json>

Reads a JSON spec and writes an integration.model.EngineResult JSON.  The
worker is intentionally independent from AICNC's backend so it can run in a
separate interpreter (the backend itself never imports opencamlib).

Supported strategies
--------------------
parallel (a.k.a. drop-cutter raster / zig-zag finishing)
waterline / adaptive_waterline (constant-Z finishing loops)

Cutter types: ball, cyl (flat), bull (radiused).
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import time
import traceback

# allow running the file directly from any working directory
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from integration.model import EngineResult, Move, Operation  # noqa: E402


def read_stl_triangles(path: str) -> list[tuple[tuple[float, float, float], ...]]:
    """Read all triangles from a binary or ASCII STL.

    We parse the file in Python instead of using ocl.STLReader so that
    non-ASCII Windows paths (very common for Chinese working directories) work
    reliably, and so that surface loading is independent of the wheel build.
    """
    with open(path, "rb") as f:
        data = f.read()
    tris: list[tuple[tuple[float, float, float], ...]] = []
    is_ascii = False
    head = data[:512].lstrip()
    if b"facet" in data[:4096] or b"outer loop" in data[:4096]:
        is_ascii = True
    if is_ascii:
        import re
        text = data.decode("utf-8", errors="ignore")
        current: list[tuple[float, float, float]] = []
        for m in re.finditer(r"\bvertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", text):
            current.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
            if len(current) == 3:
                tris.append(tuple(current))
                current = []
    else:
        n = struct.unpack_from("<I", data, 80)[0]
        off = 84
        for _ in range(n):
            if off + 48 > len(data):
                break
            vals = struct.unpack_from("<12f", data, off)
            tri = tuple(
                (float(vals[3 + k * 3]), float(vals[4 + k * 3]), float(vals[5 + k * 3]))
                for k in range(3)
            )
            tris.append(tri)
            off += 50
    if not tris:
        raise ValueError(f"no triangles found in STL: {path}")
    return tris


def stl_bbox(path: str) -> tuple[float, float, float, float, float, float]:
    """Return (xmin, xmax, ymin, ymax, zmin, zmax) for binary or ASCII STL."""
    tris = read_stl_triangles(path)
    xs = [p[0] for tri in tris for p in tri]
    ys = [p[1] for tri in tris for p in tri]
    zs = [p[2] for tri in tris for p in tri]
    return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)


def make_cutter(cspec: dict, ocl):
    ctype = str(cspec.get("type", "ball")).lower()
    d = float(cspec.get("diameter", 6.0))
    r = d / 2.0
    length = float(cspec.get("length", max(30.0, d * 3.0)))
    if ctype in ("ball", "ball_mill", "ballnose"):
        return ocl.BallCutter(r, length)
    if ctype in ("cyl", "flat", "end_mill", "endmill", "flat_end"):
        return ocl.CylCutter(r, length)
    if ctype in ("bull", "bullnose", "corner_radius"):
        cr = float(cspec.get("corner_radius", min(r * 0.2, 1.0)))
        return ocl.BullCutter(r, cr, length)
    raise ValueError(f"unsupported cutter type for OCL worker: {ctype!r}")


def _pt(p) -> tuple[float, float, float]:
    return float(p.x), float(p.y), float(p.z)


def _dedupe(points: list[tuple[float, float, float]], eps: float = 1e-5):
    out = []
    for p in points:
        if not out or any(abs(p[k] - out[-1][k]) > eps for k in range(3)):
            out.append(p)
    return out


class MoveBuilder:
    def __init__(self, safe_z: float, feed: int):
        self.safe_z = float(safe_z)
        self.feed = int(feed)
        self.moves: list[Move] = []
        self.cur: tuple[float, float, float] | None = None
        self._last_cut_end: tuple[float, float, float] | None = None

    def _rapid(self, tx: float, ty: float, tz: float):
        if self.cur is None:
            # start from safety plane at the first XY
            self.moves.append(Move("rapid", tx, ty, tz, tx, ty, tz))
            self.cur = (tx, ty, tz)
            return
        if abs(tx - self.cur[0]) < 1e-6 and abs(ty - self.cur[1]) < 1e-6 and abs(tz - self.cur[2]) < 1e-6:
            return
        self.moves.append(Move("rapid", *self.cur, tx, ty, tz))
        self.cur = (tx, ty, tz)

    def begin_pass(self, first: tuple[float, float, float]):
        """Retract to safe Z, rapid above the next pass start, ready for descent."""
        if self.cur is not None:
            self._rapid(self.cur[0], self.cur[1], self.safe_z)
        self._rapid(first[0], first[1], self.safe_z)
        # cur is now (x, y, safe_z); the first cut move starts at first (maybe below 0)
        self.cur = (first[0], first[1], self.safe_z)

    def cut_through(self, points: list[tuple[float, float, float]], closed: bool = False):
        pts = _dedupe(points)
        if len(pts) < 2:
            return
        if closed and (abs(pts[0][0] - pts[-1][0]) > 1e-4 or abs(pts[0][1] - pts[-1][1]) > 1e-4):
            pts = pts + [pts[0]]
        self.begin_pass(pts[0])
        for a, b in zip(pts[:-1], pts[1:]):
            # after the first move, cur must be the end of the previous cut
            if self._last_cut_end is None or self._last_cut_end != a:
                start = a
            else:
                start = a
            self.moves.append(Move("cut", start[0], start[1], start[2], b[0], b[1], b[2], feed=self.feed))
            self.cur = b
            self._last_cut_end = b
        self._last_cut_end = None

    def finish(self):
        if self.cur is not None:
            self._rapid(self.cur[0], self.cur[1], self.safe_z)


def run_parallel(ocl, surf, cutter, spec, bounds, builder: MoveBuilder):
    x_min, x_max, y_min, y_max, z_min, z_max = bounds
    step_over = float(spec.get("step_over", 0.5))
    if step_over <= 0:
        raise ValueError("step_over must be > 0")
    sampling = float(spec.get("sampling", 0.2))
    min_sampling = float(spec.get("min_sampling", 0.02))
    adaptive_drop = bool(spec.get("adaptive_drop", False))
    # scan along X at equally spaced Y values; alternate direction (zig-zag)
    ys: list[float] = []
    y = y_min
    guard = 0
    while y <= y_max + 1e-7 and guard < 100000:
        ys.append(y)
        y += step_over
        guard += 1
    if len(ys) >= 2 and ys[-1] < y_max - 1e-6:
        ys.append(y_max)
    # PathDropCutter keeps the initial CL z if it is already above the surface
    # (it only raises cl.z to the contact height), so it must start below the
    # lowest surface point.  AdaptivePathDropCutter is happy with a high start.
    if adaptive_drop:
        z_start = z_max + max(10.0, cutter.getRadius() + 5.0)
    else:
        z_start = z_min - 100.0
    total_pts = 0
    for i, yy in enumerate(ys):
        pdc = ocl.AdaptivePathDropCutter() if adaptive_drop else ocl.PathDropCutter()
        pdc.setSTL(surf)
        pdc.setCutter(cutter)
        pdc.setZ(z_start)
        pdc.setSampling(sampling)
        if adaptive_drop:
            pdc.setMinSampling(min_sampling)
        path = ocl.Path()
        if i % 2 == 0:
            p0, p1 = (x_min, yy), (x_max, yy)
        else:
            p0, p1 = (x_max, yy), (x_min, yy)
        path.append(ocl.Line(ocl.Point(p0[0], p0[1], 0.0), ocl.Point(p1[0], p1[1], 0.0)))
        pdc.setPath(path)
        pdc.run()
        pts = [_pt(p) for p in pdc.getCLPoints()]
        # keep only points inside the requested bounds (floating error guard)
        pts = [p for p in pts if x_min - 1e-4 <= p[0] <= x_max + 1e-4 and y_min - 1e-4 <= p[1] <= y_max + 1e-4]
        if len(pts) < 2:
            continue
        # CL points are returned in path order; guard against reversed order anyway
        if i % 2 == 0 and pts[0][0] > pts[-1][0]:
            pts.reverse()
        if i % 2 == 1 and pts[0][0] < pts[-1][0]:
            pts.reverse()
        builder.cut_through(pts, closed=False)
        total_pts += len(pts)
    return {"passes": len(ys), "points": total_pts, "strategy": "parallel"}


def run_waterline(ocl, surf, cutter, spec, bounds, builder: MoveBuilder):
    x_min, x_max, y_min, y_max, z_min, z_max = bounds
    step_down = float(spec.get("step_down", 1.0))
    if step_down <= 0:
        raise ValueError("step_down must be > 0")
    sampling = float(spec.get("sampling", 0.2))
    min_sampling = float(spec.get("min_sampling", 0.02))
    adaptive_wl = bool(spec.get("adaptive_waterline", False))
    z_top = float(spec.get("z_top", z_max))
    z_bottom = float(spec.get("z_bottom", z_min))
    if z_top < z_bottom:
        z_top, z_bottom = z_bottom, z_top
    zs: list[float] = []
    z = z_top
    guard = 0
    while z >= z_bottom - 1e-7 and guard < 100000:
        zs.append(round(z, 5))
        z -= step_down
        guard += 1
    if not zs or zs[-1] > z_bottom + 1e-6:
        zs.append(round(z_bottom, 5))
    loops_total = 0
    pts_total = 0
    for z in zs:
        wl = ocl.AdaptiveWaterline() if adaptive_wl else ocl.Waterline()
        wl.setSTL(surf)
        wl.setCutter(cutter)
        wl.setZ(float(z))
        wl.setSampling(sampling)
        if adaptive_wl:
            wl.setMinSampling(min_sampling)
        wl.run()
        loops = wl.getLoops()
        for loop in loops:
            pts = [_pt(p) for p in loop]
            # drop points outside the requested XY window
            pts = [p for p in pts if x_min - 1e-3 <= p[0] <= x_max + 1e-3 and y_min - 1e-3 <= p[1] <= y_max + 1e-3]
            if len(pts) < 2:
                continue
            # OCL loops may already be closed (last == first); closed=True keeps one closure
            builder.cut_through(pts, closed=True)
            loops_total += 1
            pts_total += len(pts)
    return {"levels": len(zs), "loops": loops_total, "points": pts_total, "strategy": "waterline"}


def build_operation(spec: dict, moves: list[Move], meta: dict) -> Operation:
    info = spec.get("operation") or spec
    return Operation(
        id=str(info.get("id", "ocl_op")),
        order=int(info.get("order", 1)),
        op_type=str(info.get("op_type", "surface")),
        label=str(info.get("label", "OpenCAMLib 曲面精加工")),
        feature_name=str(info.get("feature_name", info.get("label", "OCL 曲面"))),
        tool_number=int(info.get("tool_number", 1)),
        tool_name=str(info.get("tool_name", f"OCL cutter D{float(spec.get('cutter', {}).get('diameter', 6.0)):g}")),
        tool_diameter=float(info.get("tool_diameter", (spec.get("cutter") or {}).get("diameter", 6.0))),
        rpm=int(info.get("rpm", 9000)),
        feed_xy=int(info.get("feed_xy", 1200)),
        feed_z=int(info.get("feed_z", 200)),
        feed_finish=int(info.get("feed_finish", info.get("feed_xy", 1200))),
        step_down=float(info.get("step_down", spec.get("step_down", 1.0))),
        step_over=float(info.get("step_over", spec.get("step_over", 0.5))),
        safe_z=float(info.get("safe_z", spec.get("safe_z", 20.0))),
        coolant=bool(info.get("coolant", True)),
        coolant_mode=str(info.get("coolant_mode", "flood")),
        direction="climb",
        engine="opencamlib",
        meta=meta,
        moves=moves,
    )


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("usage: ocl_worker.py <spec.json> <out.json>", file=sys.stderr)
        return 2
    spec_path, out_path = argv[1], argv[2]
    t0 = time.time()
    result = EngineResult(engine="opencamlib", ok=False)
    try:
        with open(spec_path, "r", encoding="utf-8") as f:
            spec = json.load(f)
        engine_spec = spec.get("opencamlib") or spec.get("engine_spec") or spec
        stl_path = engine_spec.get("stl_path") or spec.get("stl_path")
        if not stl_path:
            raise ValueError("stl_path is required for opencamlib engine")
        stl_path = os.path.abspath(stl_path)
        strategy = str(engine_spec.get("strategy", "parallel")).lower()
        bounds_spec = engine_spec.get("bounds") or {}
        bx = stl_bbox(stl_path)
        bounds = (
            float(bounds_spec.get("x_min", bx[0])),
            float(bounds_spec.get("x_max", bx[1])),
            float(bounds_spec.get("y_min", bx[2])),
            float(bounds_spec.get("y_max", bx[3])),
            float(bounds_spec.get("z_min", bx[4])),
            float(bounds_spec.get("z_max", bx[5])),
        )
        from opencamlib import ocl
        surf = ocl.STLSurf()
        tris = read_stl_triangles(stl_path)
        for a, b, c in tris:
            surf.addTriangle(
                ocl.Triangle(ocl.Point(*a), ocl.Point(*b), ocl.Point(*c))
            )
        if surf.size() == 0:
            raise ValueError(f"OCL surface has zero triangles after loading {stl_path}")
        cutter = make_cutter(engine_spec.get("cutter") or {}, ocl)
        safe_z = float(engine_spec.get("safe_z", bounds[5] + 15.0))
        feed_xy = int((engine_spec.get("operation") or engine_spec).get("feed_xy", engine_spec.get("feed_xy", 1200)))
        builder = MoveBuilder(safe_z=safe_z, feed=feed_xy)
        if strategy in ("parallel", "dropcutter", "zigzag", "raster"):
            meta = run_parallel(ocl, surf, cutter, engine_spec, bounds, builder)
            default_type = "surface"
        elif strategy in ("waterline", "adaptive_waterline"):
            if strategy == "adaptive_waterline":
                engine_spec = dict(engine_spec, adaptive_waterline=True)
            meta = run_waterline(ocl, surf, cutter, engine_spec, bounds, builder)
            default_type = "waterline"
        else:
            raise ValueError(f"unsupported OCL strategy: {strategy!r}")
        builder.finish()
        op_info = dict(engine_spec)
        op_info.update(engine_spec.get("operation") or {})
        op_info.setdefault("op_type", default_type)
        merged_spec = dict(engine_spec)
        merged_spec["operation"] = op_info
        op = build_operation(merged_spec, builder.moves, meta)
        meta.update(
            {
                "ocl_version": ocl.version(),
                "bounds": dict(zip(("x_min", "x_max", "y_min", "y_max", "z_min", "z_max"), bounds)),
                "elapsed_seconds": round(time.time() - t0, 3),
            }
        )
        result = EngineResult(
            engine="opencamlib",
            ok=len(builder.moves) > 0,
            operations=[op] if builder.moves else [],
            warnings=[] if builder.moves else ["OpenCAMLib produced no toolpath points (check bounds / STL)"],
            meta=meta,
        )
    except Exception:
        result = EngineResult(
            engine="opencamlib",
            ok=False,
            error=traceback.format_exc(),
            meta={"elapsed_seconds": round(time.time() - t0, 3)},
        )
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result.to_dict(), f, ensure_ascii=False, indent=1)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
