# ==============================================================================
# SCRIPT_ID: views_webui_routes_tools
# DESCRIPTION: /api/gateway/tools: las tools del gateway TAL COMO LAS VE EL LLM (por servidor, con su forma de llamada y
#   las protecciones de confirmacion). La WebUI es otro proceso: se las pide al daemon del gateway.
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON"}
# DEPENDENCIES: [fastapi, gateway.daemon]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/api/gateway/tools")
async def api_gateway_tools() -> JSONResponse:
    from atlasgeo_ai.gateway import daemon

    try:
        resp = await asyncio.wait_for(daemon.send_control_command(daemon.daemon_port(), {"cmd": "tools"}, timeout=8.0), 12.0)
    except Exception:  # noqa: BLE001 - sin daemon (nadie ha abierto un cliente LLM) o sin permiso
        resp = None
    if not resp or not resp.get("ok"):
        return JSONResponse({
            "online": False,
            "message": "El gateway no esta en ejecucion: abre tu cliente LLM (Claude, Cursor...) o revisa `atlasgeo gateway status`.",
        })
    resp.pop("auth", None)
    resp.pop("ok", None)
    return JSONResponse({"online": True, **resp})
