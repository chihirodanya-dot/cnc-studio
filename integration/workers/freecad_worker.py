"""FreeCAD CAM worker for the AICNC Studio integration.

Run inside FreeCAD's own Python (headless):

    set CNC_SPEC=<job.json>
    set CNC_OUT=<result.json>
    FreeCADCmd.exe freecad_worker.py

(or with freecadcmd on Linux/macOS).  The worker reads a JSON job spec, imports
the STEP/IGES model, creates a CAM Job with the requested tools and operations
(Profile / Adaptive / Pocket / MillFace), recomputes toolpaths, converts the
resulting Path.Command stream into the neutral integration IR and, optionally,
also exports G-code through one of FreeCAD's own post-processors.

The worker never imports AICNC Studio: only the dependency-free
integration.model / integration.path_convert modules are shared.  FreeCAD is
LGPL-2.1-or-later; this file is an original adapter and is not part of FreeCAD.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback

# Make the repo root (containing the `integration` package) importable.
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from integration.model import EngineResult, Move, Operation  # noqa: E402
from integration.path_convert import commands_to_moves  # noqa: E402

SHAPE_BY_TOOLTYPE = {
    "end_mill": "endmill.fcstd",
    "endmill": "endmill.fcstd",
    "flat": "endmill.fcstd",
    "ball_mill": "ballend.fcstd",
    "ballend": "ballend.fcstd",
    "ball": "ballend.fcstd",
    "bull_nose": "bullnose.fcstd",
    "bullnose": "bullnose.fcstd",
    "drill": "drill.fcstd",
    "chamfer_mill": "chamfer.fcstd",
    "v_bit": "vbit.fcstd",
    "face_mill": "facemill.fcstd",
    "facemill": "facemill.fcstd",
}


def _norm_commands(path_obj) -> list[dict]:
    """Convert a FreeCAD Path.Path into [{name, params}] dicts.

    FreeCAD stores F values in its Path.Command stream in mm/s; the bridge IR
    and G-code use mm/min, so F is multiplied by 60 here.
    """
    out: list[dict] = []
    try:
        raw = getattr(path_obj, "Commands", None) or []
    except Exception:
        return out
    for cmd in raw:
        try:
            name = str(getattr(cmd, "Name", "")).strip()
        except Exception:
            continue
        params: dict[str, float] = {}
        try:
            p = getattr(cmd, "Parameters", {}) or {}
            for k, v in p.items():
                try:
                    key = str(k).upper()
                    val = float(v)
                    if key == "F":
                        val *= 60.0
                    params[key] = val
                except (TypeError, ValueError):
                    pass
        except Exception:
            pass
        out.append({"name": name, "params": params})
    return out


def _set_prop(obj, name: str, value) -> bool:
    """Best-effort property setter that copes with expression-bound properties."""
    try:
        if not hasattr(obj, name):
            return False
    except Exception:
        return False
    try:
        obj.clearExpression(name)
    except Exception:
        pass
    try:
        setattr(obj, name, value)
        return True
    except Exception as exc:
        try:
            FreeCAD.Console.PrintWarning(f"[cnc-bridge] cannot set {obj.Label}.{name}={value!r}: {exc}\n")
        except Exception:
            pass
        return False


def _face_info(shape) -> list[dict]:
    info = []
    for i, f in enumerate(shape.Faces, start=1):
        try:
            u0, u1, v0, v1 = f.ParameterRange
            n = f.normalAt((u0 + u1) * 0.5, (v0 + v1) * 0.5)
            nx, ny, nz = float(n.x), float(n.y), float(n.z)
        except Exception:
            nx = ny = nz = 0.0
        bb = f.BoundBox
        info.append(
            {
                "name": f"Face{i}",
                "index": i,
                "area": round(float(f.Area), 4),
                "normal": [round(nx, 4), round(ny, 4), round(nz, 4)],
                "bbox": [round(float(bb.XMin), 3), round(float(bb.XMax), 3),
                         round(float(bb.YMin), 3), round(float(bb.YMax), 3),
                         round(float(bb.ZMin), 3), round(float(bb.ZMax), 3)],
                "surface": type(getattr(f, "Surface", None)).__name__,
            }
        )
    return info


def _pick_top_face(shape) -> str | None:
    faces = _face_info(shape)
    up = [f for f in faces if f["normal"][2] > 0.9]
    if not up:
        return None
    zmax = max(f["bbox"][5] for f in up)
    top = [f for f in up if abs(f["bbox"][5] - zmax) < 1e-3]
    top.sort(key=lambda f: f["area"], reverse=True)
    return top[0]["name"]


def _model_shape(path: str):
    import Part

    if not os.path.exists(path):
        raise FileNotFoundError(path)
    shape = Part.Shape()
    shape.read(path)
    return shape


def _make_tool(doc, job, tspec: dict, log: list[str]):
    import FreeCAD
    import Path.Tool.Controller as PathToolController
    from Path.Tool.toolbit import ToolBit

    ttype = str(tspec.get("type", "end_mill")).lower()
    tnum = int(tspec.get("tool_number", 1))
    diameter = float(tspec.get("diameter", 10.0))
    shape_id = SHAPE_BY_TOOLTYPE.get(ttype, "endmill.fcstd")
    tool_obj = None
    try:
        toolbit = ToolBit.from_shape_id(shape_id)
        tool_obj = toolbit.attach_to_doc(doc=doc, label=str(tspec.get("name") or f"T{tnum} D{diameter:g}"))
    except Exception as exc:
        log.append(f"ToolBit.from_shape_id({shape_id!r}) failed: {exc}; retrying with default endmill")
        toolbit = ToolBit.from_shape_id("endmill.fcstd")
        tool_obj = toolbit.attach_to_doc(doc=doc, label=str(tspec.get("name") or f"T{tnum} D{diameter:g}"))
    props = {
        "Diameter": diameter,
        "Length": float(tspec.get("length", tspec.get("stickout", max(30.0, diameter * 3.0)))),
        "CuttingEdgeHeight": float(tspec.get("flute_length", max(12.0, diameter * 1.5))),
        "ShankDiameter": float(tspec.get("shank_diameter", diameter)),
        "Flutes": int(tspec.get("flutes", 3)),
    }
    if ttype in ("drill",):
        props["TipAngle"] = float(tspec.get("tip_angle_deg", 118.0))
    if ttype in ("bull_nose", "bullnose", "bull"):
        props["CornerRadius"] = float(tspec.get("corner_radius", 0.4))
    if ttype in ("chamfer_mill", "chamfer", "v_bit", "vbit"):
        props["CuttingEdgeAngle"] = float(tspec.get("v_angle_deg", 90.0))
    for k, v in props.items():
        _set_prop(tool_obj, k, v)
    tc = PathToolController.Create(
        name=str(tspec.get("name") or f"T{tnum}"),
        tool=tool_obj,
        toolNumber=tnum,
        assignViewProvider=False,
    )
    rpm = int(tspec.get("rpm", 9000))
    _set_prop(tc, "SpindleSpeed", rpm)
    try:
        if hasattr(tc, "SpindleDir"):
            tc.SpindleDir = "Forward"
    except Exception:
        pass
    feed_xy = int(tspec.get("feed_xy", 900))
    feed_z = int(tspec.get("feed_z", 250))
    # FreeCAD's App::PropertySpeed stores mm/s internally; input feeds are mm/min.
    for k, v in (
        ("HorizFeed", feed_xy / 60.0),
        ("VertFeed", feed_z / 60.0),
        ("HorizRapid", 8000.0 / 60.0),
        ("VertRapid", 6000.0 / 60.0),
    ):
        _set_prop(tc, k, v)
    try:
        job.Proxy.addToolController(tc)
    except Exception as exc:
        log.append(f"job.Proxy.addToolController failed: {exc}")
    return tc


def _resolve_base_faces(body, op_spec: dict, log: list[str]) -> list[str]:
    base = op_spec.get("base")
    faces: list[str] | None = None
    if isinstance(base, dict):
        fs = base.get("faces")
        if fs:
            faces = [str(x) if str(x).lower().startswith("face") else f"Face{int(x)}" for x in fs]
    elif isinstance(base, list) and base:
        faces = [str(x) if str(x).lower().startswith("face") else f"Face{int(x)}" for x in base]
    if not faces:
        top = _pick_top_face(body.Shape)
        if top is None:
            raise ValueError("unable to auto-select a top face; pass base.faces explicitly")
        log.append(f"auto-selected top face {top} for operation {op_spec.get('id')}")
        faces = [top]
    return faces


def _create_op(doc, job, body, op_spec: dict, tc, op_type: str, log: list[str]):
    import Path.Op.Adaptive as PathAdaptive
    import Path.Op.MillFace as PathMillFace
    import Path.Op.Pocket as PathPocket
    import Path.Op.Profile as PathProfile

    oid = str(op_spec.get("id", f"op_{op_type}"))
    name = f"Op_{oid}"
    if op_type == "profile":
        op = PathProfile.Create(name, parentJob=job)
    elif op_type == "adaptive":
        op = PathAdaptive.Create(name, parentJob=job)
    elif op_type == "pocket":
        op = PathPocket.Create(name, parentJob=job)
    elif op_type == "face":
        op = PathMillFace.Create(name, parentJob=job)
    else:
        raise ValueError(f"unsupported FreeCAD operation type: {op_type!r}")

    faces = _resolve_base_faces(body, op_spec, log)
    try:
        op.Base = [(body, faces)]
    except Exception as exc:
        log.append(f"setting Base failed on {oid}: {exc}")

    # A CAM operation must reference a tool controller from the same Job.
    if tc is not None:
        try:
            op.ToolController = tc
        except Exception as exc:
            log.append(f"setting ToolController failed on {oid}: {exc}")

    # Depths: defaults from spec or the stock/model bounding box.
    z_top = float(job.Stock.Shape.BoundBox.ZMax) if hasattr(job, "Stock") and job.Stock is not None else float(body.Shape.BoundBox.ZMax)
    depth = op_spec.get("depth")
    final_z = float(op_spec.get("final_depth", (0.0 if depth is None else -abs(float(depth)))))
    start_z = float(op_spec.get("start_depth", 0.0))
    if start_z > z_top or "start_depth" not in op_spec:
        start_z = 0.0 if body.Shape.BoundBox.ZMax >= 0 else z_top
    step_down = float(op_spec.get("step_down", 1.5))
    try:
        tool_d = float(tc.Tool.Diameter)
    except Exception:
        tool_d = 10.0
    if tool_d <= 0:
        tool_d = 10.0

    def _pct(step_over_mm: float) -> int:
        return max(1, min(100, int(round(float(step_over_mm) / tool_d * 100.0))))

    props = {
        "StartDepth": start_z,
        "FinalDepth": final_z,
        "StepDown": abs(step_down),
        "ClearanceHeight": float(op_spec.get("safe_z", 20.0)),
        "SafeHeight": float(op_spec.get("safe_z", 20.0)) if float(op_spec.get("safe_z", 20.0)) >= start_z else start_z + 2.0,
    }
    if op_type == "profile":
        side = str(op_spec.get("side", "outside")).capitalize()
        props.update(
            {
                "Side": side,
                "Direction": str(op_spec.get("fc_direction", op_spec.get("direction", "CW"))).upper()
                if str(op_spec.get("fc_direction", op_spec.get("direction", "CW"))).lower() in ("cw", "ccw")
                else "CW",
                "OffsetExtra": float(op_spec.get("stock_to_leave", 0.0)),
                "processHoles": False,
                "processPerimeter": True,
                "processCircles": False,
                "UseComp": bool(op_spec.get("use_comp", False)),
            }
        )
    elif op_type == "adaptive":
        props.update(
            {
                "StepOverPercent": float(op_spec.get("step_over_percent", 10.0)),
                "StockToLeave": float(op_spec.get("stock_to_leave", 0.0)),
                "ZStockToLeave": float(op_spec.get("z_stock_to_leave", 0.0)),
                "Tolerance": float(op_spec.get("tolerance", 0.05)),
                "Side": str(op_spec.get("side", "inside")).capitalize(),
            }
        )
    elif op_type == "pocket":
        props.update(
            {
                # FreeCAD Pocket/MillFace StepOver is a percentage of tool diameter.
                "StepOver": _pct(op_spec.get("step_over", tool_d * 0.45)),
                "ExtraOffset": float(op_spec.get("stock_to_leave", 0.0)),
            }
        )
    elif op_type == "face":
        props.update(
            {
                "StepOver": _pct(op_spec.get("step_over", tool_d * 0.7)),
            }
        )
    # Any explicitly supplied FreeCAD properties (advanced users).
    for k, v in (op_spec.get("props") or {}).items():
        props[k] = v
    for k, v in props.items():
        if _set_prop(op, k, v):
            pass
        else:
            log.append(f"property {k} not available on {oid}")
    try:
        op.Label = str(op_spec.get("label") or name)
    except Exception:
        pass
    return op


def run(spec: dict) -> EngineResult:
    t0 = time.time()
    import FreeCAD as App

    log: list[str] = []
    warnings: list[str] = []
    model_path = spec.get("model", {}).get("path") if isinstance(spec.get("model"), dict) else spec.get("model_path")
    if not model_path:
        raise ValueError("model.path is required for the FreeCAD worker")
    model_path = os.path.abspath(model_path)
    doc = App.newDocument("cnc_bridge")
    shape = _model_shape(model_path)
    body = doc.addObject("Part::Feature", "Model")
    body.Shape = shape
    doc.recompute()

    if spec.get("action") == "probe":
        return EngineResult(
            engine="freecad",
            ok=True,
            meta={
                "probe": {"faces": _face_info(body.Shape), "top_face": _pick_top_face(body.Shape), "bbox": [
                    float(body.Shape.BoundBox.XMin), float(body.Shape.BoundBox.XMax),
                    float(body.Shape.BoundBox.YMin), float(body.Shape.BoundBox.YMax),
                    float(body.Shape.BoundBox.ZMin), float(body.Shape.BoundBox.ZMax),
                ]},
                "freecad_version": ".".join(str(x) for x in App.Version()[:3]),
            },
        )

    import Path  # noqa: F401
    import Path.Main.Job as PathJob
    import Path.Tool.Controller as PathToolController  # noqa: F401

    try:
        job = PathJob.Create("Job", [body])
    except Exception as exc:
        raise RuntimeError(f"PathJob.Create failed: {exc}") from exc

    # Map tool number -> tool controller
    tools = spec.get("tools") or []
    if not tools:
        raise ValueError("tools[] is empty: FreeCAD operations need at least one tool controller")
    tcs: dict[int, object] = {}
    for ts in tools:
        tnum = int(ts.get("tool_number", ts.get("t_number", 1)))
        try:
            tcs[tnum] = _make_tool(doc, job, dict(ts, tool_number=tnum), log)
        except Exception as exc:
            raise RuntimeError(f"tool creation failed for T{tnum}: {exc}") from exc
    doc.recompute()

    out_ops: list[Operation] = []
    raw_specs = spec.get("operations") or []
    if not raw_specs:
        raise ValueError("operations[] is empty")
    for idx, ospec in enumerate(raw_specs, start=1):
        otype = str(ospec.get("type", "profile")).lower()
        tnum = int(ospec.get("tool_number", 1))
        tc = tcs.get(tnum)
        if tc is None:
            warnings.append(f"operation {ospec.get('id')} references unknown tool T{tnum}; skipped")
            continue
        try:
            op = _create_op(doc, job, body, ospec, tc, otype, log)
            doc.recompute()
            try:
                op.recompute()
            except Exception:
                pass
            cmds = _norm_commands(op.Path)
            if not cmds:
                warnings.append(f"operation {ospec.get('id')} produced an empty FreeCAD Path")
            feed_xy = int(ospec.get("feed_xy", 900))
            feed_z = int(ospec.get("feed_z", max(80, feed_xy // 4)))
            moves, warns = commands_to_moves(
                cmds, default_feed=feed_xy, default_plunge_feed=feed_z
            )
            warnings.extend(f"{ospec.get('id')}: {w}" for w in warns)
            safe_z = float(ospec.get("safe_z", 20.0))
            # Ensure continuity: any gap between consecutive moves becomes a rapid link.
            linked: list[Move] = []
            prev = None
            for m in moves:
                if prev is not None:
                    gap = ((m.x1 - prev.x2) ** 2 + (m.y1 - prev.y2) ** 2 + (m.z1 - prev.z2) ** 2) ** 0.5
                    if gap > 0.003 and m.kind != "rapid":
                        linked.append(
                            Move("rapid", prev.x2, prev.y2, prev.z2, m.x1, m.y1, safe_z)
                        )
                        linked.append(
                            Move("rapid", m.x1, m.y1, safe_z, m.x1, m.y1, max(m.z1, safe_z))
                        )
                linked.append(m)
                prev = m
            ts = next((t for t in tools if int(t.get("tool_number", t.get("t_number", 1))) == tnum), {})
            neutral_type = "face" if otype == "face" else otype
            if neutral_type == "profile":
                neutral_type = "profile"
            out_op = Operation(
                id=str(ospec.get("id", f"fc_op_{idx}")),
                order=int(ospec.get("order", idx)),
                op_type=neutral_type,
                label=str(ospec.get("label", f"FreeCAD {otype}")),
                feature_name=str(ospec.get("feature_name", ospec.get("label", f"FreeCAD {otype}"))),
                tool_number=tnum,
                tool_name=str(ospec.get("tool_name", ts.get("name", f"T{tnum} D{float(ts.get('diameter', 10.0)):g}"))),
                tool_diameter=float(ospec.get("tool_diameter", ts.get("diameter", 10.0))),
                rpm=int(ospec.get("rpm", ts.get("rpm", 9000))),
                feed_xy=feed_xy,
                feed_z=feed_z,
                feed_finish=int(ospec.get("feed_finish", feed_xy)),
                step_down=float(ospec.get("step_down", 1.5)),
                step_over=float(ospec.get("step_over", 0.0)),
                safe_z=safe_z,
                coolant=bool(ospec.get("coolant", True)),
                coolant_mode=str(ospec.get("coolant_mode", "flood")),
                direction="climb" if ospec.get("direction", "climb") == "climb" else (
                    "conventional" if ospec.get("direction") == "conventional" else "na"
                ),
                tool_change_before=False,
                engine="freecad",
                messages=[w for w in warnings if w.startswith(str(ospec.get("id", "")))][:10],
                meta={"source_type": otype, "faces": _resolve_base_faces(body, ospec, []), "path_commands": len(cmds)},
                moves=linked,
            )
            out_ops.append(out_op)
        except Exception as exc:
            warnings.append(f"operation {ospec.get('id')} failed: {exc}")
            log.append(traceback.format_exc())

    result = EngineResult(
        engine="freecad",
        ok=len(out_ops) > 0,
        operations=out_ops,
        warnings=warnings,
        error="" if out_ops else "no FreeCAD operation produced a toolpath",
        meta={
            "freecad_version": ".".join(str(x) for x in App.Version()[:3]),
            "elapsed_seconds": round(time.time() - t0, 3),
            "log": log[-40:],
            "model_path": model_path,
        },
    )

    # Optional cross-check: export G-code through a FreeCAD post-processor.
    post_name = spec.get("post")
    if result.ok and post_name:
        try:
            from Path.Post.Processor import PostProcessorFactory

            job.PostProcessorArgs = "--no-show-editor"
            post = PostProcessorFactory.get_post_processor(job, str(post_name))
            exported = post.export()
            if exported and len(exported[0]) >= 2:
                result.gcode_by_post[str(post_name)] = str(exported[0][1])
            else:
                result.warnings.append(f"FreeCAD post {post_name!r} returned no G-code")
        except Exception as exc:
            result.warnings.append(f"FreeCAD post-processing with {post_name!r} failed: {exc}")
            log.append(traceback.format_exc())
    return result


def main() -> int:
    spec_path = os.environ.get("CNC_SPEC") or (sys.argv[1] if len(sys.argv) > 1 else "")
    out_path = os.environ.get("CNC_OUT") or (sys.argv[2] if len(sys.argv) > 2 else "")
    result = EngineResult(engine="freecad", ok=False)
    if not spec_path or not out_path:
        print("CNC_SPEC and CNC_OUT environment variables (or two positional args) are required", file=sys.stderr)
        return 2
    try:
        with open(spec_path, "r", encoding="utf-8") as f:
            spec = json.load(f)
        result = run(spec)
    except Exception:
        result = EngineResult(engine="freecad", ok=False, error=traceback.format_exc())
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result.to_dict(), f, ensure_ascii=False, indent=1)
    return 0 if result.ok else 1


# FreeCADCmd executes scripts with __name__ == "__main__" (or its own namespace).
if __name__ in ("__main__", "freecad_worker"):
    _rc = main()
    try:
        import FreeCAD

        FreeCAD.Console.PrintMessage(f"[cnc-bridge] worker finished rc={_rc}\n")
    except Exception:
        pass
    if _rc != 0:
        try:
            raise SystemExit(_rc)
        except SystemExit:
            raise
