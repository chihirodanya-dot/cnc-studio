"""Extrusion cross-section profiles.

Conventions
-----------
* A profile is a 2-D cross-section in the (u, v) plane, normalised so that
  min(u) = min(v) = 0.  When extruded along the model X axis, u -> model Y,
  v -> model Z, and the profile occupies X in [0, length].
* ``outer`` is a closed CCW polygon (list of [u, v]); ``holes`` is a list of
  closed polygons (bores / hollow chambers).
* Built-in presets are simplified T-slot style extrusions for demos.  For real
  production always supply the actual cross-section (custom outer + holes, or
  upload a DXF through the console / API).
"""
from __future__ import annotations

import io
import math
from typing import Any


def _circle(cx: float, cy: float, r: float, n: int = 32) -> list[list[float]]:
    return [
        [round(cx + r * math.cos(2 * math.pi * i / n), 4), round(cy + r * math.sin(2 * math.pi * i / n), 4)]
        for i in range(n)
    ]


def _tslot_outer(size: float, slot_w: float, slot_d: float, corner: float = 0.0) -> list[list[float]]:
    """Simplified square T-slot-style profile: a square with 4 side notches."""
    s = float(size)
    c = s / 2.0
    hw, d = slot_w / 2.0, slot_d
    pts: list[list[float]] = [
        [0.0, 0.0],
        [c - hw, 0.0], [c - hw, d], [c + hw, d], [c + hw, 0.0],
        [s, 0.0],
        [s, c - hw], [s - d, c - hw], [s - d, c + hw], [s, c + hw],
        [s, s],
        [c + hw, s], [c + hw, s - d], [c - hw, s - d], [c - hw, s],
        [0.0, s],
        [0.0, c + hw], [d, c + hw], [d, c - hw], [0.0, c - hw],
    ]
    return [[round(x, 4), round(y, 4)] for x, y in pts]


PRESETS: dict[str, dict[str, float]] = {
    "2020": {"size": 20.0, "slot_w": 6.0, "slot_d": 4.0, "bore": 4.5},
    "3030": {"size": 30.0, "slot_w": 7.0, "slot_d": 5.0, "bore": 6.0},
    "4040": {"size": 40.0, "slot_w": 8.0, "slot_d": 6.0, "bore": 8.0},
    "8080": {"size": 80.0, "slot_w": 8.0, "slot_d": 8.0, "bore": 16.0},
}


def _normalise_polygons(outer, holes) -> tuple[list[list[float]], list[list[list[float]]], float, float]:
    try:
        from shapely.geometry import Polygon
        from shapely.geometry.polygon import orient
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("shapely is required for extrusion profile geometry") from exc

    try:
        o = [[float(p[0]), float(p[1])] for p in outer]
    except Exception as exc:
        raise ValueError("profile.outer must be a list of [u, v] points") from exc
    if len(o) < 3:
        raise ValueError("profile.outer needs at least 3 points")
    hh = []
    for h in holes or []:
        try:
            hp = [[float(p[0]), float(p[1])] for p in h]
        except Exception as exc:
            raise ValueError("profile.holes entries must be lists of [u, v] points") from exc
        if len(hp) >= 3:
            hh.append(hp)

    min_u = min(p[0] for p in o)
    min_v = min(p[1] for p in o)
    o = [[round(p[0] - min_u, 4), round(p[1] - min_v, 4)] for p in o]
    hh = [[[round(p[0] - min_u, 4), round(p[1] - min_v, 4)] for p in h] for h in hh]

    poly = Polygon(o, hh)
    if not poly.is_valid:
        fixed = poly.buffer(0)
        if fixed.geom_type == "MultiPolygon":
            fixed = max(fixed.geoms, key=lambda g: g.area)
        if fixed.geom_type != "Polygon" or fixed.is_empty or fixed.area <= 0:
            raise ValueError("profile polygons are not a valid cross-section")
        poly = fixed
    poly = orient(poly, sign=1.0)

    def ring(coords) -> list[list[float]]:
        pts = [[round(float(x), 4), round(float(y), 4)] for x, y in list(coords)]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        return pts

    outer_pts = ring(poly.exterior.coords)
    holes_pts = [ring(inter.coords) for inter in poly.interiors]
    xs = [p[0] for p in outer_pts]
    ys = [p[1] for p in outer_pts]
    return outer_pts, holes_pts, round(max(xs), 4), round(max(ys), 4)


def _preset_profile(name: str) -> dict[str, Any]:
    key = str(name).strip().upper()
    if key not in PRESETS:
        raise ValueError(f"unknown profile preset {name!r}; available: {', '.join(PRESETS) }")
    par = PRESETS[key]
    outer = _tslot_outer(par["size"], par["slot_w"], par["slot_d"])
    hole = _circle(par["size"] / 2.0, par["size"] / 2.0, par["bore"] / 2.0, 32)
    outer, holes, w, h = _normalise_polygons(outer, [hole])
    return {
        "name": f"{key}（简化 T 槽型材示意）",
        "key": key,
        "source": "preset",
        "outer": outer,
        "holes": holes,
        "bbox": [w, h],
        "note": "内置预设为简化示意截面（方料 + 四边直槽 + 中心孔）；实际生产请用真实 DXF / 自定义 outer+holes。",
    }


def get_profile(spec: dict[str, Any]) -> dict[str, Any]:
    """Resolve a profile spec to a normalised profile dict."""
    if not isinstance(spec, dict):
        raise ValueError("job.profile must be an object")
    if spec.get("preset"):
        return _preset_profile(str(spec["preset"]))
    if spec.get("outer"):
        outer, holes, w, h = _normalise_polygons(spec["outer"], spec.get("holes") or [])
        return {
            "name": str(spec.get("name") or "自定义型材"),
            "source": "custom",
            "outer": outer,
            "holes": holes,
            "bbox": [w, h],
        }
    raise ValueError("job.profile needs either {'preset': '4040'} or {'outer': [...], 'holes': [...]}")


def profile_polygon(profile: dict[str, Any]):
    from shapely.geometry import Polygon

    return Polygon(profile["outer"], profile.get("holes") or [])


def profile_from_dxf(data: bytes, filename: str = "profile.dxf") -> dict[str, Any]:
    """Extract the largest closed contour (outer) and closed contours inside it (holes) from a DXF."""
    try:
        import ezdxf
        from ezdxf import path as ezpath
        from shapely.geometry import Polygon
        from shapely.geometry.polygon import orient
    except Exception as exc:
        raise RuntimeError("ezdxf and shapely are required for DXF profile import") from exc

    text = data.decode("utf-8", errors="ignore")
    try:
        doc = ezdxf.read(io.StringIO(text))
    except Exception as exc:
        raise ValueError(f"cannot read DXF: {exc}") from exc
    msp = doc.modelspace()
    polys = []
    for e in msp:
        typ = e.dxftype()
        pts: list[tuple[float, float]] = []
        try:
            if typ == "LWPOLYLINE" and e.closed:
                p = ezpath.make_path(e)
                pts = [(float(v.x), float(v.y)) for v in p.flattening(distance=0.05)]
            elif typ == "POLYLINE":
                if getattr(e, "is_closed", False):
                    p = ezpath.make_path(e)
                    pts = [(float(v.x), float(v.y)) for v in p.flattening(distance=0.05)]
            elif typ == "CIRCLE":
                cx, cy, r = float(e.dxf.center.x), float(e.dxf.center.y), float(e.dxf.radius)
                pts = [(cx + r * math.cos(2 * math.pi * i / 48), cy + r * math.sin(2 * math.pi * i / 48)) for i in range(48)]
            elif typ == "SPLINE" and getattr(e, "closed", False):
                p = ezpath.make_path(e)
                pts = [(float(v.x), float(v.y)) for v in p.flattening(distance=0.05)]
            else:
                continue
        except Exception:
            continue
        if len(pts) < 3:
            continue
        try:
            poly = Polygon(pts)
            if not poly.is_valid:
                poly = poly.buffer(0)
            if poly.geom_type == "MultiPolygon":
                poly = max(poly.geoms, key=lambda g: g.area)
            if poly.geom_type == "Polygon" and poly.area > 0.5:
                polys.append(poly)
        except Exception:
            continue
    if not polys:
        raise ValueError("DXF 中没有找到闭合轮廓（闭合 LWPOLYLINE / POLYLINE / CIRCLE / SPLINE）")
    polys.sort(key=lambda p: p.area, reverse=True)
    outer = orient(polys[0], sign=1.0)
    holes = []
    for p in polys[1:]:
        try:
            if outer.contains(p.representative_point()):
                holes.append(p)
        except Exception:
            continue
    # Normalise coordinates to min u = min v = 0
    from shapely.affinity import translate

    minx, miny, _, _ = outer.bounds
    outer = translate(outer, xoff=-minx, yoff=-miny)
    holes = [translate(h, xoff=-minx, yoff=-miny) for h in holes]
    outer = orient(outer, sign=1.0)

    def ring(coords) -> list[list[float]]:
        pts = [[round(float(x), 4), round(float(y), 4)] for x, y in list(coords)]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        # round can create duplicate adjacent points after coordinate shifting; dedupe
        out = []
        for p in pts:
            if not out or p != out[-1]:
                out.append(p)
        return out

    outer_pts = ring(outer.exterior.coords)
    holes_pts = [ring(h.exterior.coords) for h in holes]
    xs = [p[0] for p in outer_pts]
    ys = [p[1] for p in outer_pts]
    stem = filename.rsplit(".", 1)[0] if filename else "dxf_profile"
    return {
        "name": stem,
        "source": "dxf",
        "outer": outer_pts,
        "holes": holes_pts,
        "bbox": [round(max(xs), 4), round(max(ys), 4)],
        "note": f"从 DXF 提取：1 个外轮廓 + {len(holes_pts)} 个内孔/腔。",
    }
