# ==============================================================================
# SCRIPT_ID: views_webui_routes_processes
# DESCRIPTION: Endpoints para destrabar la vista Workflow: descartar llamadas "en
#   ejecucion" que quedaron pegadas y matar el software asociado (lista cerrada).
# INPUTS: {"call_id": "str", "server": "str", "software": "str"}
# OUTPUTS: {"status": "dict"}
# DEPENDENCIES: [fastapi, tools.process_control]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.post("/api/running/cancel")
async def api_running_cancel(payload: dict[str, Any]) -> JSONResponse:
    """Descarta una llamada pegada (`call_id`), todas las de un `server`, o todas (sin parametros)."""
    from atlasgeo_ai.tools import process_control

    return JSONResponse(process_control.cancel_running(
        call_id=payload.get("call_id") or None, server=payload.get("server") or None))


@router.post("/api/processes/kill")
async def api_processes_kill(payload: dict[str, Any]) -> JSONResponse:
    """Mata el software indicado (envi|qgis|metashape|arcgispro) y limpia sus llamadas pendientes."""
    from atlasgeo_ai.tools import process_control

    if payload.get("confirm") is not True:
        return JSONResponse({"error": "falta confirm=true"}, status_code=400)
    software = str(payload.get("software") or "")
    res = await asyncio.to_thread(process_control.kill_software, software)
    if "error" in res:
        return JSONResponse(res, status_code=400)
    process_control.cancel_running(server=software)
    return JSONResponse({"status": "ok", **res})
