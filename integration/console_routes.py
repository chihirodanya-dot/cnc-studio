"""Serve the static web console (HTML/CSS/JS, no build step, no CDN dependency)."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

router = APIRouter(include_in_schema=False)
_CONSOLE_DIR = Path(__file__).resolve().parent.parent / "console"


def _static(name: str, media_type: str) -> FileResponse:
    path = _CONSOLE_DIR / name
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"console asset missing: {name}")
    return FileResponse(path, media_type=media_type)


@router.get("/")
def root_redirect() -> RedirectResponse:
    return RedirectResponse(url="/console", status_code=307)


@router.get("/console")
@router.get("/console/")
def console_page() -> FileResponse:
    return _static("index.html", "text/html; charset=utf-8")


@router.get("/console/app.js")
def console_js() -> FileResponse:
    return _static("app.js", "application/javascript; charset=utf-8")


@router.get("/console/styles.css")
def console_css() -> FileResponse:
    return _static("styles.css", "text/css; charset=utf-8")


@router.get("/console/vendor/{name}")
def console_vendor(name: str) -> FileResponse:
    """Vendored third-party assets for the offline 3D preview (three.js r149, MIT)."""
    if name not in ("three.min.js", "THREE-LICENSE.txt"):
        raise HTTPException(status_code=404, detail="unknown vendor asset")
    media = "application/javascript; charset=utf-8" if name.endswith(".js") else "text/plain; charset=utf-8"
    path = _CONSOLE_DIR / "vendor" / name
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"vendor asset missing: {name}")
    return FileResponse(path, media_type=media)
