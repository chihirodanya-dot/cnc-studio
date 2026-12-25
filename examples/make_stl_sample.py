"""Create `curved_cover_6061.stl`: a small curved-top aluminium cover sample.

Geometry: 60 x 40 mm footprint, top is a cosine-bump surface with its highest
point at Z=0 (part centre) and edges at Z=-1.5 mm, bottom at Z=-12 mm.
Coordinates follow the AICNC convention: top of the part at Z=0, material below.
Binary STL with outward-facing triangles, used by the OpenCAMLib 3D surfacing
example and tests.
"""
from __future__ import annotations

import math
import os
import struct


def build_curved_cover(path: str, nx: int = 24, ny: int = 16) -> None:
    x0, x1, y0, y1 = 0.0, 60.0, 0.0, 40.0
    z_bottom = -12.0

    def top(x: float, y: float) -> float:
        return -1.5 + 1.5 * math.cos(math.pi * (x - 30.0) / 60.0) * math.cos(math.pi * (y - 20.0) / 40.0)

    xs = [x0 + (x1 - x0) * i / nx for i in range(nx + 1)]
    ys = [y0 + (y1 - y0) * j / ny for j in range(ny + 1)]
    tris: list[tuple[tuple[float, float, float], ...]] = []

    def tri(a, b, c):
        tris.append((tuple(a), tuple(b), tuple(c)))

    # Top surface (CCW seen from +Z -> normals up)
    for i in range(nx):
        for j in range(ny):
            p = lambda ii, jj: (xs[ii], ys[jj], top(xs[ii], ys[jj]))
            tri(p(i, j), p(i + 1, j), p(i + 1, j + 1))
            tri(p(i, j), p(i + 1, j + 1), p(i, j + 1))
    # Bottom surface (CCW seen from -Z -> normals down)
    for i in range(nx):
        for j in range(ny):
            a = (xs[i], ys[j], z_bottom)
            b = (xs[i + 1], ys[j], z_bottom)
            c = (xs[i + 1], ys[j + 1], z_bottom)
            d = (xs[i], ys[j + 1], z_bottom)
            tri(a, c, b)
            tri(a, d, c)
    # Boundary in CCW order seen from +Z
    boundary: list[tuple[float, float]] = []
    for i in range(nx):
        boundary.append((xs[i], ys[0]))
    for j in range(ny):
        boundary.append((xs[nx], ys[j]))
    for i in range(nx, 0, -1):
        boundary.append((xs[i], ys[ny]))
    for j in range(ny, 0, -1):
        boundary.append((xs[0], ys[j]))
    n = len(boundary)
    for k in range(n):
        pxy = boundary[k]
        qxy = boundary[(k + 1) % n]
        p_top = (pxy[0], pxy[1], top(*pxy))
        q_top = (qxy[0], qxy[1], top(*qxy))
        p_bot = (pxy[0], pxy[1], z_bottom)
        q_bot = (qxy[0], qxy[1], z_bottom)
        # outward normals: (p_top, p_bot, q_bot) and (p_top, q_bot, q_top)
        tri(p_top, p_bot, q_bot)
        tri(p_top, q_bot, q_top)

    with open(path, "wb") as f:
        f.write(b"curved cover 6061 sample".ljust(80, b"\0"))
        f.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            # normal (not used by OCL, filled with 0)
            f.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for p in (a, b, c):
                f.write(struct.pack("<3f", float(p[0]), float(p[1]), float(p[2])))
            f.write(struct.pack("<H", 0))
    print(f"wrote {path}: {len(tris)} triangles")


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "curved_cover_6061.stl")
    build_curved_cover(out)
