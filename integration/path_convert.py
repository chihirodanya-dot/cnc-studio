"""Convert FreeCAD Path.Command-like commands (or plain G-code) into neutral moves.

Only the linear / arc motion subset needed by the 3-axis aluminium workflow is
expanded: G0, G1, G2, G3.  Canned cycles and other G-codes are reported as
warnings and ignored, because free-form external ops never rely on them in this
integration (AICNC's native engine handles drilling/tapping cycles for its own
operations).
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, Optional

from .model import Move

_EPS = 1e-4
_MOTION = {"G0": "G0", "G00": "G0", "G1": "G1", "G01": "G1", "G2": "G2", "G02": "G2", "G3": "G3", "G03": "G3"}
_IGNORED = {
    "G17", "G18", "G19", "G20", "G21", "G40", "G49", "G54", "G55", "G56", "G57", "G58", "G59",
    "G61", "G64", "G80", "G90", "G91", "G94", "G95", "G97", "G98", "G99", "G40.1", "G54.1",
    "G1.1", "G5", "G5.1", "G8", "G9",
}
_CANNED = {"G73", "G74", "G76", "G81", "G82", "G83", "G84", "G85", "G86", "G87", "G88", "G89"}


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def arc_center_from_r(
    x1: float, y1: float, x2: float, y2: float, r: float, clockwise: bool
) -> Optional[tuple[float, float]]:
    """Return the arc centre for an R-format arc.

    R > 0 selects the minor arc (<= 180 deg), R < 0 the major arc.
    Returns None if the chord is longer than the diameter.
    """
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy)
    if d < 1e-9:
        return None
    ar = abs(r)
    if d > 2.0 * ar + 1e-6:
        return None
    h = math.sqrt(max(0.0, ar * ar - (d * 0.5) ** 2))
    mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
    # left normal of travel direction
    nx, ny = -dy / d, dx / d
    # minor arc: CCW centre is on the left, CW centre on the right
    sign = 1.0 if (not clockwise) else -1.0
    if r < 0:
        sign = -sign
    return mx + sign * h * nx, my + sign * h * ny


def commands_to_moves(
    commands: Iterable[dict[str, Any]],
    *,
    default_feed: Optional[int] = None,
    default_plunge_feed: Optional[int] = None,
) -> tuple[list[Move], list[str]]:
    """Convert [{name, params}] into moves.

    ``commands`` may come from FreeCAD Path.Command (already normalised by the
    worker) or from :func:`parse_gcode`.
    """
    moves: list[Move] = []
    warnings: list[str] = []
    motion = "G0"
    cx, cy, cz = 0.0, 0.0, 0.0
    cur_feed = int(default_feed) if default_feed else None
    plunge_feed = int(default_plunge_feed) if default_plunge_feed else None
    saw_cycle_warning = False

    def emit_rapid_to(tx: float, ty: float, tz: float, role: Optional[str] = None) -> None:
        nonlocal cx, cy, cz
        if abs(tx - cx) < _EPS and abs(ty - cy) < _EPS and abs(tz - cz) < _EPS:
            return
        moves.append(
            Move(
                kind="rapid",
                x1=cx, y1=cy, z1=cz, x2=tx, y2=ty, z2=tz,
                feed=None, pass_role=role,
            )
        )
        cx, cy, cz = tx, ty, tz

    for raw in commands:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or raw.get("Name") or "").strip().upper().replace(" ", "")
        params_raw = raw.get("params") if "params" in raw else raw.get("Parameters")
        params: dict[str, float] = {}
        if isinstance(params_raw, dict):
            for k, v in params_raw.items():
                n = _num(v)
                if n is not None:
                    params[str(k).upper()] = n
        # F is modal and may appear on any motion line
        if "F" in params and params["F"] > 0:
            cur_feed = int(round(params["F"]))
        if not name:
            continue

        if name in _MOTION:
            motion = _MOTION[name]
        elif name in _CANNED:
            if not saw_cycle_warning:
                warnings.append(
                    "external path contains canned-cycle codes; cycles are not expanded by the bridge "
                    "(use AICNC native drilling/tapping instead)"
                )
                saw_cycle_warning = True
            continue
        elif name in _IGNORED or name.startswith("M") or name.startswith("T") or name.startswith("S") or name.startswith("N"):
            # modal/aux commands; G40 clears comp but the bridge never emits comp
            continue
        elif not name.startswith("G"):
            # informational / unknown word
            continue

        has_axis = any(k in params for k in ("X", "Y", "Z"))
        if motion == "G0":
            if not has_axis:
                continue
            tx = params.get("X", cx)
            ty = params.get("Y", cy)
            tz = params.get("Z", cz)
            emit_rapid_to(tx, ty, tz)
            continue

        if motion == "G1":
            if not has_axis:
                continue
            tx = params.get("X", cx)
            ty = params.get("Y", cy)
            tz = params.get("Z", cz)
            if abs(tx - cx) < _EPS and abs(ty - cy) < _EPS and abs(tz - cz) < _EPS:
                continue
            kind = "cut"
            if abs(tx - cx) < 0.005 and abs(ty - cy) < 0.005 and tz < cz - _EPS:
                kind = "plunge"
            feed = cur_feed
            if kind == "plunge" and plunge_feed is not None:
                # vertical feed uses the plunge feed unless the command line overrode F
                if "F" not in params:
                    feed = plunge_feed
            moves.append(
                Move(kind=kind, x1=cx, y1=cy, z1=cz, x2=tx, y2=ty, z2=tz, feed=feed)
            )
            cx, cy, cz = tx, ty, tz
            continue

        # G2 / G3
        tx = params.get("X", cx)
        ty = params.get("Y", cy)
        tz = params.get("Z", cz)
        clockwise = motion == "G2"
        i_off = params.get("I")
        j_off = params.get("J")
        r_val = params.get("R")
        arc_cx: Optional[float] = None
        arc_cy: Optional[float] = None
        if i_off is not None and j_off is not None:
            arc_cx, arc_cy = cx + i_off, cy + j_off
        elif r_val is not None and abs(r_val) > 1e-9:
            ctr = arc_center_from_r(cx, cy, tx, ty, r_val, clockwise)
            if ctr is None:
                warnings.append("R-format arc longer than diameter; fell back to G1")
                moves.append(
                    Move(kind="cut", x1=cx, y1=cy, z1=cz, x2=tx, y2=ty, z2=tz, feed=cur_feed)
                )
                cx, cy, cz = tx, ty, tz
                continue
            arc_cx, arc_cy = ctr
        if arc_cx is None or arc_cy is None:
            warnings.append("arc without I/J/R; fell back to G1")
            moves.append(
                Move(kind="cut", x1=cx, y1=cy, z1=cz, x2=tx, y2=ty, z2=tz, feed=cur_feed)
            )
            cx, cy, cz = tx, ty, tz
            continue
        i_val, j_val = arc_cx - cx, arc_cy - cy
        r_start = math.hypot(i_val, j_val)
        r_end = math.hypot(tx - arc_cx, ty - arc_cy)
        if r_start < 0.01:
            warnings.append("zero-radius arc skipped")
            continue
        if abs(r_start - r_end) > max(0.01, 0.005 * r_start):
            warnings.append(
                f"arc endpoint radius mismatch start={r_start:.4f} end={r_end:.4f}; kept as arc for linter to flag"
            )
        moves.append(
            Move(
                kind="arc_cw" if clockwise else "arc_ccw",
                x1=cx, y1=cy, z1=cz, x2=tx, y2=ty, z2=tz,
                i=i_val, j=j_val, feed=cur_feed,
            )
        )
        cx, cy, cz = tx, ty, tz

    return moves, warnings


_TOKEN_RE = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


def strip_gcode_comments(text: str) -> str:
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r";[^\n]*", " ", text)
    return text


def parse_gcode(text: str) -> list[dict[str, Any]]:
    """Parse a G-code text into [{name, params}] suitable for commands_to_moves.

    Multiple G words on one line are emitted as separate commands in order;
    non-G words are attached to the command they accompany.
    """
    out: list[dict[str, Any]] = []
    for raw_line in strip_gcode_comments(text).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("%"):
            continue
        words = _TOKEN_RE.findall(line)
        if not words:
            continue
        g_words: list[str] = []
        params: dict[str, float] = {}
        for letter, value in words:
            L = letter.upper()
            try:
                fv = float(value)
            except ValueError:
                continue
            if L == "G":
                g_words.append("G" + format(fv, "g"))
            elif L == "M":
                # M-codes are not needed for the converter; keep as command name if alone
                g_words.append("M" + format(fv, "g"))
            elif L == "N":
                continue
            else:
                params[L] = fv
        if g_words:
            for gi, g in enumerate(g_words):
                p = dict(params) if gi == len(g_words) - 1 else {}
                out.append({"name": g, "params": p})
        elif params:
            out.append({"name": "", "params": params})
    return out


def gcode_to_moves(text: str, *, default_feed: Optional[int] = None, default_plunge_feed: Optional[int] = None):
    return commands_to_moves(parse_gcode(text), default_feed=default_feed, default_plunge_feed=default_plunge_feed)
