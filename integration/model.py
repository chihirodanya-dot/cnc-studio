"""Neutral toolpath IR shared by the AICNC Studio integration.

This module is deliberately dependency-free (standard library only) so that the
same IR can be produced inside FreeCAD's embedded Python, inside the
OpenCAMLib worker venv, and consumed by the AICNC Studio backend.

All coordinates are millimetres in the WCS used by the generating engine.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

SEGMENT_KINDS = {
    "rapid",
    "cut",
    "plunge",
    "helix",
    "arc_cw",
    "arc_ccw",
    "engrave",
}
PASS_ROLES = {None, "rough", "ramp", "lead_in", "corner", "finish", "spring", "engrave"}
COMP_MODES = {None, "G41", "G42", "G40"}

# Engine-neutral operation type -> AICNC OperationPlan.op_type
OP_TYPE_MAP = {
    "face": "face_mill",
    "profile": "contour_finish",
    "pocket": "pocket_adaptive",
    "adaptive": "pocket_adaptive",
    "drill": "peck_drill",
    "helix": "helical_bore",
    "tap": "rigid_tap",
    "surface": "surface_finish",
    "waterline": "surface_waterline",
    "engrave": "engrave_text",
}


def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


@dataclass
class Move:
    kind: str
    x1: float
    y1: float
    z1: float
    x2: float
    y2: float
    z2: float
    i: Optional[float] = None
    j: Optional[float] = None
    feed: Optional[int] = None
    pass_role: Optional[str] = None
    comp_mode: Optional[str] = None

    def __post_init__(self) -> None:
        if self.kind not in SEGMENT_KINDS:
            raise ValueError(f"unsupported move kind: {self.kind!r}")
        if self.pass_role not in PASS_ROLES:
            raise ValueError(f"unsupported pass_role: {self.pass_role!r}")
        if self.comp_mode not in COMP_MODES:
            raise ValueError(f"unsupported comp_mode: {self.comp_mode!r}")
        for name in ("x1", "y1", "z1", "x2", "y2", "z2"):
            setattr(self, name, round(_f(getattr(self, name)), 5))
        if self.i is not None:
            self.i = round(_f(self.i), 5)
        if self.j is not None:
            self.j = round(_f(self.j), 5)
        if self.feed is not None:
            self.feed = int(round(_f(self.feed)))

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Move":
        return cls(
            kind=str(d.get("kind", "cut")),
            x1=d.get("x1", 0.0),
            y1=d.get("y1", 0.0),
            z1=d.get("z1", 0.0),
            x2=d.get("x2", 0.0),
            y2=d.get("y2", 0.0),
            z2=d.get("z2", 0.0),
            i=d.get("i"),
            j=d.get("j"),
            feed=d.get("feed"),
            pass_role=d.get("pass_role"),
            comp_mode=d.get("comp_mode"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def length_xy(self) -> float:
        return ((self.x2 - self.x1) ** 2 + (self.y2 - self.y1) ** 2) ** 0.5

    @property
    def length_xyz(self) -> float:
        return (
            (self.x2 - self.x1) ** 2
            + (self.y2 - self.y1) ** 2
            + (self.z2 - self.z1) ** 2
        ) ** 0.5


@dataclass
class Operation:
    id: str
    order: int
    op_type: str  # neutral type, see OP_TYPE_MAP
    label: str = ""
    feature_name: str = ""
    tool_number: int = 0
    tool_name: str = ""
    tool_diameter: float = 0.0
    rpm: int = 0
    feed_xy: int = 0
    feed_z: int = 0
    feed_finish: int = 0
    step_down: float = 0.0
    step_over: float = 0.0
    safe_z: float = 20.0
    coolant: bool = True
    coolant_mode: str = "flood"
    direction: str = "na"  # "climb" | "conventional" | "na"
    use_cutter_comp: bool = False
    tool_change_before: bool = False
    engine: str = ""
    messages: list[str] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.id = str(self.id)
        self.order = int(self.order)
        self.op_type = str(self.op_type).lower()
        if self.op_type not in OP_TYPE_MAP:
            raise ValueError(f"unsupported operation type: {self.op_type!r}")
        self.tool_number = int(self.tool_number or 0)
        self.rpm = int(round(_f(self.rpm)))
        self.feed_xy = int(round(_f(self.feed_xy)))
        self.feed_z = int(round(_f(self.feed_z)))
        self.feed_finish = int(round(_f(self.feed_finish)))
        self.step_down = _f(self.step_down)
        self.step_over = _f(self.step_over)
        self.safe_z = _f(self.safe_z, 20.0)
        self.tool_diameter = _f(self.tool_diameter)
        if self.direction not in ("climb", "conventional", "na"):
            self.direction = "na"
        if self.coolant_mode not in ("flood", "mql_mist", "dry_air"):
            self.coolant_mode = "flood"
        self.moves = [m if isinstance(m, Move) else Move.from_dict(m) for m in (self.moves or [])]

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Operation":
        moves = [Move.from_dict(m) for m in (d.get("moves") or [])]
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known and k != "moves"}, moves=moves)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    def estimated_seconds(self) -> float:
        """Rough cycle time of this operation from the move list."""
        total = 0.0
        feed = max(1, self.feed_xy or 600)
        plunge_feed = max(1, self.feed_z or max(60, int(feed * 0.35)))
        rapid = 6000.0  # mm/min typical look-ahead rapid; replaceable later
        for m in self.moves:
            L = m.length_xyz
            if m.kind == "rapid":
                total += L / rapid * 60.0
            elif m.kind == "plunge" or (m.kind in ("cut", "helix") and m.length_xy < 0.02):
                total += L / max(1, m.feed or plunge_feed) * 60.0
            else:
                total += L / max(1, m.feed or feed) * 60.0
        return round(total, 2)


@dataclass
class EngineResult:
    engine: str
    ok: bool = True
    operations: list[Operation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    gcode_by_post: dict[str, str] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.operations = [
            o if isinstance(o, Operation) else Operation.from_dict(o)
            for o in (self.operations or [])
        ]

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EngineResult":
        return cls(
            engine=str(d.get("engine", "unknown")),
            ok=bool(d.get("ok", False)),
            operations=[
                o if isinstance(o, Operation) else Operation.from_dict(o)
                for o in (d.get("operations") or [])
            ],
            warnings=list(d.get("warnings") or []),
            error=str(d.get("error") or ""),
            gcode_by_post=dict(d.get("gcode_by_post") or {}),
            meta=dict(d.get("meta") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "ok": self.ok,
            "operations": [o.to_dict() for o in self.operations],
            "warnings": list(self.warnings),
            "error": self.error,
            "gcode_by_post": dict(self.gcode_by_post),
            "meta": dict(self.meta),
        }

    def all_moves(self) -> list[Move]:
        out: list[Move] = []
        for op in self.operations:
            out.extend(op.moves)
        return out
