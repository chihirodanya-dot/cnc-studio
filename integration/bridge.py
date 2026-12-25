"""Subprocess bridges from AICNC Studio to the FreeCAD CAM and OpenCAMLib workers.

Both worker types run in separate processes:

* FreeCAD worker: FreeCADCmd.exe (FreeCAD's embedded Python), because FreeCAD's
  Part / Path modules are C++ extensions bound to FreeCAD's interpreter.
* OpenCAMLib worker: a Python interpreter with the `opencamlib` wheel,
  configured via CNC_OCL_PYTHON (defaults to the current interpreter).

Environment variables
---------------------
CNC_FREECAD_CMD : full path to FreeCADCmd.exe / freecadcmd
CNC_OCL_PYTHON  : python executable that can import opencamlib
CNC_BRIDGE_DIR  : optional working directory for logs (default: ./logs)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import glob
from pathlib import Path
from typing import Any

from .model import EngineResult

_PKG_DIR = Path(__file__).resolve().parent
_REPO_DIR = _PKG_DIR.parent
WORKER_DIR = _PKG_DIR / "workers"


def find_freecad_cmd() -> str | None:
    env = os.environ.get("CNC_FREECAD_CMD")
    if env:
        return env if os.path.exists(env) else None
    candidates = [
        r"D:\fc\bin\freecadcmd.exe",
        r"D:\fc\bin\FreeCADCmd.exe",
        r"D:\fc\bin\freecadcmd.exe",
        r"D:\fc\FreeCADCmd.exe",
        r"C:\fc\bin\FreeCADCmd.exe",
        r"C:\fc\bin\freecadcmd.exe",
        shutil.which("freecadcmd"),
        shutil.which("FreeCADCmd"),
        shutil.which("FreeCADCmd.exe"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    for pattern in (
        r"D:\fc\FreeCAD*\bin\freecadcmd.exe",
        r"C:\fc\FreeCAD*\bin\freecadcmd.exe",
        r"D:\fc\FreeCAD*\bin\FreeCADCmd.exe",
    ):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[0]
    return None


def find_ocl_python() -> str:
    return os.environ.get("CNC_OCL_PYTHON") or sys.executable


def _tail(text: str, limit: int = 2500) -> str:
    text = text or ""
    return text[-limit:]


def _resolve_input_path(path: Any) -> Any:
    """Resolve a relative input path against the integration repo root, else cwd."""
    if not path or not isinstance(path, str):
        return path
    if os.path.isabs(path):
        return path
    candidate = os.path.join(str(_REPO_DIR), path)
    if os.path.exists(candidate):
        return os.path.abspath(candidate)
    return os.path.abspath(path)


def _save_debug_log(name: str, stdout: str, stderr: str) -> str | None:
    try:
        log_dir = Path(os.environ.get("CNC_BRIDGE_DIR", str(_REPO_DIR / "logs")))
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / f"{name}_{time.strftime('%Y%m%d-%H%M%S')}.log"
        path.write_text(
            "===== STDOUT =====\n" + (stdout or "") + "\n===== STDERR =====\n" + (stderr or ""),
            encoding="utf-8",
        )
        return str(path)
    except Exception:
        return None


def _read_result(out_path: str) -> EngineResult | None:
    try:
        with open(out_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return EngineResult.from_dict(data)
    except Exception:
        return None


def _run_worker(
    engine: str,
    cmd: list[str],
    spec: dict[str, Any],
    *,
    timeout: float,
    env_extra: dict[str, str] | None = None,
    cwd: str | None = None,
) -> EngineResult:
    tmpdir = tempfile.mkdtemp(prefix=f"cnc_{engine}_")
    spec_path = os.path.join(tmpdir, "spec.json")
    out_path = os.path.join(tmpdir, "result.json")
    try:
        with open(spec_path, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=1)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        if env_extra:
            env.update(env_extra)
        t0 = time.time()
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd or tmpdir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            stdout, stderr, rc = proc.stdout or "", proc.stderr or "", proc.returncode
        except subprocess.TimeoutExpired as exc:
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
            log_path = _save_debug_log(engine, stdout, stderr)
            return EngineResult(
                engine=engine,
                ok=False,
                error=f"worker timed out after {timeout}s (log: {log_path})",
                meta={"stdout_tail": _tail(stdout), "stderr_tail": _tail(stderr)},
            )
        except Exception as exc:
            return EngineResult(engine=engine, ok=False, error=f"failed to launch worker: {exc}")
        elapsed = round(time.time() - t0, 3)
        result = _read_result(out_path)
        log_path = _save_debug_log(engine, stdout, stderr)
        if result is None:
            return EngineResult(
                engine=engine,
                ok=False,
                error=(
                    f"worker produced no result JSON (rc={rc}, {elapsed}s). "
                    f"stderr tail: {_tail(stderr, 1200)}"
                ),
                meta={"stdout_tail": _tail(stdout), "stderr_tail": _tail(stderr), "log": log_path},
            )
        result.meta.setdefault("elapsed_seconds", elapsed)
        result.meta.setdefault("subprocess_returncode", rc)
        result.meta.setdefault("log", log_path)
        result.meta.setdefault("stderr_tail", _tail(stderr, 1500))
        if rc != 0 and result.ok:
            # The script's exit code may reflect a post-processing issue; trust the JSON.
            result.warnings.append(f"worker process exited with code {rc}; see {log_path}")
        return result
    finally:
        if not os.environ.get("CNC_KEEP_WORKERS"):
            shutil.rmtree(tmpdir, ignore_errors=True)


def run_ocl_worker(spec: dict[str, Any], timeout: float = 240.0) -> EngineResult:
    python = find_ocl_python()
    worker = str(WORKER_DIR / "ocl_worker.py")
    tmpdir = tempfile.mkdtemp(prefix="cnc_ocl_spec_")
    try:
        spec = json.loads(json.dumps(spec))
        if isinstance(spec.get("opencamlib"), dict) and "stl_path" in spec["opencamlib"]:
            spec["opencamlib"]["stl_path"] = _resolve_input_path(spec["opencamlib"]["stl_path"])
        elif "stl_path" in spec:
            spec["stl_path"] = _resolve_input_path(spec["stl_path"])
        # ocl_worker takes spec and out as positional args, so create paths here
        # and reuse _run_worker by passing a dedicated command builder.
        spec_path = os.path.join(tmpdir, "spec.json")
        out_path = os.path.join(tmpdir, "result.json")
        with open(spec_path, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=1)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        t0 = time.time()
        try:
            proc = subprocess.run(
                [python, worker, spec_path, out_path],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            stdout, stderr, rc = proc.stdout or "", proc.stderr or "", proc.returncode
        except subprocess.TimeoutExpired:
            log_path = _save_debug_log("opencamlib", "", "")
            return EngineResult(engine="opencamlib", ok=False, error=f"worker timed out after {timeout}s")
        except Exception as exc:
            return EngineResult(engine="opencamlib", ok=False, error=f"failed to launch OCL worker: {exc}")
        elapsed = round(time.time() - t0, 3)
        result = _read_result(out_path)
        log_path = _save_debug_log("opencamlib", stdout, stderr)
        if result is None:
            return EngineResult(
                engine="opencamlib",
                ok=False,
                error=f"OCL worker produced no result JSON (rc={rc}). stderr tail: {_tail(stderr, 1200)}",
                meta={"stdout_tail": _tail(stdout), "stderr_tail": _tail(stderr), "log": log_path},
            )
        result.meta.setdefault("elapsed_seconds", elapsed)
        result.meta.setdefault("subprocess_returncode", rc)
        result.meta.setdefault("log", log_path)
        result.meta.setdefault("stderr_tail", _tail(stderr, 1500))
        return result
    finally:
        if not os.environ.get("CNC_KEEP_WORKERS"):
            shutil.rmtree(tmpdir, ignore_errors=True)


def run_freecad_worker(spec: dict[str, Any], timeout: float = 600.0) -> EngineResult:
    cmd_exe = find_freecad_cmd()
    if not cmd_exe:
        return EngineResult(
            engine="freecad",
            ok=False,
            error=(
                "FreeCADCmd not found. Set CNC_FREECAD_CMD to FreeCADCmd.exe "
                "(e.g. D:\\fc\\bin\\FreeCADCmd.exe on Windows)."
            ),
        )
    tmpdir = tempfile.mkdtemp(prefix="cnc_freecad_")
    try:
        # FreeCADCmd on Windows may fail to load scripts from non-ASCII paths.
        # Copy the small, dependency-free integration package into the ASCII
        # temp dir and execute the worker from there.
        shutil.copytree(
            _PKG_DIR,
            os.path.join(tmpdir, "integration"),
            ignore=shutil.ignore_patterns("__pycache__", "tests", "*.pyc"),
        )
        worker = os.path.join(tmpdir, "integration", "workers", "freecad_worker.py")
        spec2 = json.loads(json.dumps(spec))  # deep copy
        model = spec2.get("model") or {}
        model_path = model.get("path") if isinstance(model, dict) else spec2.get("model_path")
        model_path = _resolve_input_path(model_path)
        if isinstance(model, dict) and "path" in model:
            model["path"] = model_path
        if not model_path or not os.path.exists(model_path):
            return EngineResult(engine="freecad", ok=False, error=f"model path not found: {model_path!r}")
        ext = os.path.splitext(str(model_path))[1].lower() or ".step"
        # Copy the model to an ASCII temp path: FreeCAD handles Unicode, but this
        # also makes subprocess debugging and caching deterministic.
        ascii_model = os.path.join(tmpdir, "model" + ext)
        shutil.copyfile(model_path, ascii_model)
        if isinstance(model, dict):
            model["path"] = ascii_model
        else:
            spec2["model_path"] = ascii_model
        spec_path = os.path.join(tmpdir, "spec.json")
        out_path = os.path.join(tmpdir, "result.json")
        with open(spec_path, "w", encoding="utf-8") as f:
            json.dump(spec2, f, ensure_ascii=False, indent=1)
        env = dict(os.environ)
        env["CNC_SPEC"] = spec_path
        env["CNC_OUT"] = out_path
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        # Do not leak the AICNC virtualenv onto FreeCAD's embedded Python path.
        env.pop("PYTHONPATH", None)
        t0 = time.time()
        try:
            proc = subprocess.run(
                [cmd_exe, worker],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            stdout, stderr, rc = proc.stdout or "", proc.stderr or "", proc.returncode
        except subprocess.TimeoutExpired:
            return EngineResult(engine="freecad", ok=False, error=f"FreeCAD worker timed out after {timeout}s")
        except Exception as exc:
            return EngineResult(engine="freecad", ok=False, error=f"failed to launch FreeCADCmd: {exc}")
        elapsed = round(time.time() - t0, 3)
        result = _read_result(out_path)
        log_path = _save_debug_log("freecad", stdout, stderr)
        if result is None:
            return EngineResult(
                engine="freecad",
                ok=False,
                error=f"FreeCAD worker produced no result JSON (rc={rc}). stderr tail: {_tail(stderr, 1500)}",
                meta={"stdout_tail": _tail(stdout), "stderr_tail": _tail(stderr), "log": log_path},
            )
        result.meta.setdefault("elapsed_seconds", elapsed)
        result.meta.setdefault("subprocess_returncode", rc)
        result.meta.setdefault("log", log_path)
        result.meta.setdefault("stderr_tail", _tail(stderr, 1500))
        if rc != 0 and result.ok:
            result.warnings.append(f"FreeCADCmd exited with code {rc}; see {log_path}")
        return result
    finally:
        if not os.environ.get("CNC_KEEP_WORKERS"):
            shutil.rmtree(tmpdir, ignore_errors=True)
