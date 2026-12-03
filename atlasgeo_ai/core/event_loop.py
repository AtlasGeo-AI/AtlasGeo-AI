# ==============================================================================
# SCRIPT_ID: core_event_loop
# DESCRIPTION: Bucle de eventos de los procesos de AtlasGeo (gateway y WebUI). En Windows, cuando el otro lado corta
#   una conexion (el navegador cancela una peticion, un backend se reinicia), asyncio intenta cerrarla de nuevo y
#   Windows responde WinError 10054: Python lo imprime como "Exception in callback
#   _ProactorBasePipeTransport._call_connection_lost" aunque no pasa nada. Este bucle ignora SOLO ese caso; cualquier
#   otro error sigue al manejador por defecto.
# INPUTS: {}
# OUTPUTS: {"AbstractEventLoop": "bucle nuevo con el filtro instalado"}
# DEPENDENCIES: [asyncio]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from typing import Any

_CLOSE_CALLBACK = "_call_connection_lost"      # donde asyncio de Windows cierra un transporte ya cortado


def is_peer_reset_on_close(context: dict[str, Any]) -> bool:
    """El aviso inocuo de Windows: conexion cortada por el otro lado al cerrarla."""
    return (sys.platform == "win32" and isinstance(context.get("exception"), ConnectionResetError)
            and _CLOSE_CALLBACK in repr(context.get("handle") or context.get("message") or ""))


def _exception_handler(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    if not is_peer_reset_on_close(context):
        loop.default_exception_handler(context)


def new_event_loop() -> asyncio.AbstractEventLoop:
    """Bucle nuevo (el de la plataforma) que no imprime el corte inocuo al cerrar una conexion. Sirve como
    `loop_factory` de asyncio.run y como `loop` de uvicorn ("atlasgeo_ai.core.event_loop:new_event_loop")."""
    loop = asyncio.new_event_loop()
    loop.set_exception_handler(_exception_handler)
    return loop
