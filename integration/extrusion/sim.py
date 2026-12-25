"""Voxel stock model + multi-setup material-removal simulation for extrusions.

Model coordinate system: extrusion axis = X in [0, length]; profile (u, v)
maps to model (Y, Z) with min Y = min Z = 0.  For each setup a right-handed
rotation matrix R (rows = local axes expressed in model coordinates) and a
translation T define the setup-local frame:

    p_local = R @ p_model + T

with local X in [0, Wx], local Y in [0, Wy], local Z in [-Hz, 0] (Z = 0 is the
top of the reoriented stock).  Setup-local toolpaths are produced by cam.py.

Stock is a binary voxel occupancy grid in model coordinates.  For each setup
the current stock is resampled into the setup-local grid, material is removed
using the swept flute cylinders of the toolpath (end mills), the result is
returned for display in setup-local coordinates and mapped back to the model
grid for the next setup.
"""
from __future__ import annotations

import base64
import itertools
import math
from typing import Any

import numpy as np

# Local axes (rows of R) for each machinable face.  All are proper rotations
# (det = +1).  local X is kept along the extrusion axis except for end faces.
FACE_DEFS: dict[str, dict[str, Any]] = {
    "top": {
        "normal": [0, 0, 1], "rows": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "label": "顶面", "rotation_desc": "不调转：型材平放，顶面朝上",
    },
    "bottom": {
        "normal": [0, 0, -1], "rows": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],
        "label": "底面", "rotation_desc": "翻面 180°（绕 X 轴）：原底面朝上",
    },
    "side_pos_y": {
        "normal": [0, 1, 0], "rows": [[1, 0, 0], [0, 0, -1], [0, 1, 0]],
        "label": "+Y 侧面", "rotation_desc": "调转 +90°（绕 X 轴）：原 +Y 侧面朝上",
    },
    "side_neg_y": {
        "normal": [0, -1, 0], "rows": [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
        "label": "-Y 侧面", "rotation_desc": "调转 −90°（绕 X 轴）：原 −Y 侧面朝上",
    },
    "end_pos_x": {
        "normal": [1, 0, 0], "rows": [[0, 1, 0], [0, 0, 1], [1, 0, 0]],
        "label": "+X 端面", "rotation_desc": "立起调转端面：原 +X 端面朝上（绕 Y 轴）",
    },
    "end_neg_x": {
        "normal": [-1, 0, 0], "rows": [[0, 1, 0], [0, 0, -1], [-1, 0, 0]],
        "label": "-X 端面", "rotation_desc": "立起调转端面：原 −X 端面朝上（绕 Y 轴）",
    },
}


def choose_voxel(length: float, width: float, height: float, requested=None) -> float:
    if requested:
        try:
            res = float(requested)
            if res > 0:
                pass
            else:
                res = None
        except (TypeError, ValueError):
            res = None
    else:
        res = None
    if not res:
        vol = max(1.0, length * width * height)
        raw = (vol / 70000.0) ** (1.0 / 3.0)
        res = max(0.75, math.ceil(raw * 4.0) / 4.0)
    res = float(res)
    if res < 0.3:
        res = 0.3
    guard = 0
    while True:
        nx = int(math.ceil(length / res))
        ny = int(math.ceil(width / res))
        nz = int(math.ceil(height / res))
        if nx * ny * nz <= 420000 or guard > 40:
            break
        res *= 1.12
        guard += 1
    return round(res, 4)


def build_global_occupancy(profile: dict, length: float, res: float) -> dict[str, Any]:
    W, H = float(profile["bbox"][0]), float(profile["bbox"][1])
    nx = int(math.ceil(length / res))
    ny = int(math.ceil(W / res))
    nz = int(math.ceil(H / res))
    ys = (np.arange(ny) + 0.5) * res
    zs = (np.arange(nz) + 0.5) * res
    YY, ZZ = np.meshgrid(ys, zs, indexing="ij")
    try:
        import shapely
        from shapely.geometry import Point, Polygon

        poly = Polygon(profile["outer"], profile.get("holes") or [])
        if hasattr(shapely, "contains_xy"):
            inside = np.asarray(shapely.contains_xy(poly, YY, ZZ), dtype=bool)
        else:  # pragma: no cover - older shapely
            inside = np.array([[poly.contains(Point(float(y), float(z))) for z in zs] for y in ys], dtype=bool)
    except Exception:
        from .profiles import profile_polygon

        poly = profile_polygon(profile)
        inside = np.array([[poly.contains(__import__("shapely.geometry", fromlist=["Point"]).Point(float(y), float(z))) for z in zs] for y in ys], dtype=bool)
    occ = np.broadcast_to(inside[None, :, :], (nx, ny, nz)).copy()
    return {
        "occ": occ, "res": res, "nx": nx, "ny": ny, "nz": nz,
        "origin": [0.0, 0.0, 0.0], "length": length, "width": W, "height": H,
    }


def compute_frame(face: str, length: float, width: float, height: float) -> dict[str, Any]:
    if face not in FACE_DEFS:
        raise ValueError(f"unknown face {face!r}; choose one of {', '.join(FACE_DEFS)}")
    info = FACE_DEFS[face]
    R = np.array(info["rows"], dtype=float)
    corners = list(itertools.product([0.0, length], [0.0, width], [0.0, height]))
    P = np.array(corners, dtype=float)
    proj = P @ R.T  # local coords before translation
    mins = proj.min(axis=0)
    maxs = proj.max(axis=0)
    T = np.array([-mins[0], -mins[1], -maxs[2]], dtype=float)
    ext = maxs - mins  # Wx, Wy, Hz
    return {
        "face": face, "label": info["label"], "rotation_desc": info["rotation_desc"],
        "normal": info["normal"], "rows": R.tolist(), "translation": T.tolist(),
        "extents": {"x": float(ext[0]), "y": float(ext[1]), "z": float(ext[2])},
        "R": R, "T": T,
    }


def _local_grid(ext, res):
    Wx, Wy, Hz = float(ext["x"]), float(ext["y"]), float(ext["z"])
    return (
        int(math.ceil(Wx / res)), int(math.ceil(Wy / res)), int(math.ceil(Hz / res)),
        Wx, Wy, Hz,
    )


def global_to_local(global_occ: np.ndarray, frame: dict, res: float) -> np.ndarray:
    R, T = frame["R"], frame["T"]
    ext = frame["extents"]
    nx, ny, nz, Wx, Wy, Hz = _local_grid(ext, res)
    lx = (np.arange(nx) + 0.5) * res
    ly = (np.arange(ny) + 0.5) * res
    lz = -Hz + (np.arange(nz) + 0.5) * res
    X = np.broadcast_to(lx[:, None, None], (nx, ny, nz))
    Y = np.broadcast_to(ly[None, :, None], (nx, ny, nz))
    Z = np.broadcast_to(lz[None, None, :], (nx, ny, nz))
    valid = (X <= Wx + 1e-6) & (Y <= Wy + 1e-6) & (Z <= 1e-6) & (Z >= -Hz - 1e-6)
    pl = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    pm = (pl - T) @ R  # (R^T (pl-T)^T)^T = (pl-T) @ R
    gshape = global_occ.shape
    gx = np.floor(pm[:, 0] / res).astype(np.int64)
    gy = np.floor(pm[:, 1] / res).astype(np.int64)
    gz = np.floor(pm[:, 2] / res).astype(np.int64)
    ok = valid.ravel() & (gx >= 0) & (gx < gshape[0]) & (gy >= 0) & (gy < gshape[1]) & (gz >= 0) & (gz < gshape[2])
    vals = np.zeros(pl.shape[0], dtype=bool)
    vals[ok] = global_occ[gx[ok], gy[ok], gz[ok]]
    return vals.reshape((nx, ny, nz))


def local_to_global(local_occ: np.ndarray, frame: dict, res: float, gshape: tuple[int, int, int]) -> np.ndarray:
    R, T = frame["R"], frame["T"]
    ext = frame["extents"]
    Hz = float(ext["z"])
    idx = np.argwhere(local_occ)
    out = np.zeros(gshape, dtype=bool)
    if idx.size == 0:
        return out
    pl = np.stack([
        (idx[:, 0] + 0.5) * res,
        (idx[:, 1] + 0.5) * res,
        -Hz + (idx[:, 2] + 0.5) * res,
    ], axis=1)
    pm = (pl - T) @ R
    g = np.floor(pm / res).astype(np.int64)
    ok = (
        (g[:, 0] >= 0) & (g[:, 0] < gshape[0]) &
        (g[:, 1] >= 0) & (g[:, 1] < gshape[1]) &
        (g[:, 2] >= 0) & (g[:, 2] < gshape[2])
    )
    out[g[ok, 0], g[ok, 1], g[ok, 2]] = True
    return out


def simulate_local(local_occ: np.ndarray, neutral_ops: list[dict], tools_by_no: dict[int, dict], res: float, frame: dict) -> tuple[np.ndarray, dict]:
    """Remove material for the setup's cutting moves (in local frame)."""
    ext = frame["extents"]
    Hz = float(ext["z"])
    nx, ny, nz = local_occ.shape
    occ = local_occ.copy()
    stats = {"samples": 0, "moves": 0, "removed": 0}
    before = int(occ.sum())
    xcenters = (np.arange(nx) + 0.5) * res
    ycenters = (np.arange(ny) + 0.5) * res
    zcenters = -Hz + (np.arange(nz) + 0.5) * res
    eps = 1e-9
    for op in neutral_ops:
        tool = tools_by_no.get(int(op.get("tool_number", 0)))
        if not tool:
            continue
        r = float(tool["diameter"]) / 2.0
        if r <= 0:
            continue
        flute_len = float(tool.get("flute_length", max(12.0, r * 4.0)))
        flute_len = max(res * 2.0, min(flute_len, 80.0))
        step = max(res * 0.55, r * 0.65, 0.4)
        for m in op.get("moves", []):
            kind = getattr(m, "kind", None) if not isinstance(m, dict) else m.get("kind")
            if kind == "rapid":
                continue
            if isinstance(m, dict):
                p1 = np.array([m["x1"], m["y1"], m["z1"]], dtype=float)
                p2 = np.array([m["x2"], m["y2"], m["z2"]], dtype=float)
            else:
                p1 = np.array([m.x1, m.y1, m.z1], dtype=float)
                p2 = np.array([m.x2, m.y2, m.z2], dtype=float)
            stats["moves"] += 1
            L = float(np.linalg.norm(p2 - p1))
            n = max(1, int(math.ceil(L / step)))
            for k in range(n + 1):
                t = k / n if n else 0.0
                s = p1 + (p2 - p1) * t
                x, y, z = float(s[0]), float(s[1]), float(s[2])
                r_eff = r + res * 0.08  # small tolerance so edges are not left as isolated voxels
                ix0 = max(0, int(math.floor((x - r_eff) / res)))
                ix1 = min(nx - 1, int(math.floor((x + r_eff) / res)))
                iy0 = max(0, int(math.floor((y - r_eff) / res)))
                iy1 = min(ny - 1, int(math.floor((y + r_eff) / res)))
                zlo = z - res * 0.02
                zhi = z + flute_len
                iz0 = max(0, int(math.floor((zlo + Hz) / res)))
                iz1 = min(nz - 1, int(math.floor((zhi + Hz) / res)))
                if ix1 < ix0 or iy1 < iy0 or iz1 < iz0:
                    continue
                X = xcenters[ix0:ix1 + 1] - x
                Y = ycenters[iy0:iy1 + 1] - y
                Zc = zcenters[iz0:iz1 + 1]
                disk = (X[:, None] ** 2 + Y[None, :] ** 2) <= (r_eff * r_eff)
                zsel = (Zc >= zlo - eps) & (Zc <= zhi + eps)
                if not disk.any() or not zsel.any():
                    continue
                mask = disk[:, :, None] & zsel[None, None, :]
                occ[ix0:ix1 + 1, iy0:iy1 + 1, iz0:iz1 + 1] &= ~mask
                stats["samples"] += 1
    stats["removed"] = before - int(occ.sum())
    stats["remaining"] = int(occ.sum())
    return occ, stats


def pack_occupancy(occ: np.ndarray) -> str:
    bits = np.packbits(occ.astype(np.uint8).ravel(order="C"), bitorder="big")
    return base64.b64encode(bits.tobytes()).decode("ascii")


def unpack_occupancy(text: str, shape: tuple[int, int, int]) -> np.ndarray:
    raw = np.frombuffer(base64.b64decode(text), dtype=np.uint8)
    bits = np.unpackbits(raw, bitorder="big")[: shape[0] * shape[1] * shape[2]]
    return bits.astype(bool).reshape(shape)


def sim_display(occ: np.ndarray, frame: dict, res: float) -> dict[str, Any]:
    ext = frame["extents"]
    nx, ny, nz = occ.shape
    return {
        "nx": int(nx), "ny": int(ny), "nz": int(nz), "res": float(res),
        "origin": [0.0, 0.0, -float(ext["z"])],
        "occupancy": pack_occupancy(occ),
        "filled": int(occ.sum()),
        "total": int(occ.size),
    }
