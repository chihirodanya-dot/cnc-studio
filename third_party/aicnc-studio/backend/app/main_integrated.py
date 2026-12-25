"""Integrated AICNC Studio backend entrypoint.

Adds the FreeCAD CAM + OpenCAMLib integration endpoints to the unmodified
upstream FastAPI app.  Run with:

    uvicorn app.main_integrated:app --host 127.0.0.1 --port 8000

All upstream endpoints (including /api/plan) remain available unchanged.
"""
from __future__ import annotations

import sys
from pathlib import Path

# cnc-studio/third_party/aicnc-studio/backend/app/main_integrated.py -> parents[4] = cnc-studio/
_INTEGRATION_ROOT = Path(__file__).resolve().parents[4]
if str(_INTEGRATION_ROOT) not in sys.path:
    sys.path.insert(0, str(_INTEGRATION_ROOT))

from app.main import app  # noqa: E402
from integration.autocam.routes import router as autocam_router  # noqa: E402
from integration.console_routes import router as console_router  # noqa: E402
from integration.extrusion.routes import router as extrusion_router  # noqa: E402
from integration.router import router as integration_router  # noqa: E402

app.include_router(integration_router)
app.include_router(extrusion_router)
app.include_router(autocam_router)
app.include_router(console_router)

# Expose for `from app.main_integrated import app`
__all__ = ["app"]
