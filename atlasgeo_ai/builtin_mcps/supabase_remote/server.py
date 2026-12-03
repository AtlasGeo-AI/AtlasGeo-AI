# ==============================================================================
# SCRIPT_ID: supabase_remote_mcp_server
# DESCRIPTION: Puente MCP (stdio) entre el gateway de AtlasGeo y el servidor MCP ALOJADO de Supabase. El usuario solo
#   configura en la WebUI: token (PAT con alcance) + ID del proyecto (+ permiso de escritura opcional). AtlasGeo
#   fija el alcance (proyecto unico, solo lectura por defecto, grupos de tools acotados), renombra las tools con el
#   prefijo `supabase_` y pasa las llamadas por sus controles (circuit breaker, metricas, logs). No requiere Node.
# INPUTS: {"env": "SUPABASE_ACCESS_TOKEN, SUPABASE_PROJECT_REF, SUPABASE_ALLOW_WRITE, SUPABASE_FEATURES"}
# OUTPUTS: {"tools": "supabase_* (ver supabase_status)"}
# DEPENDENCIES: [mcp]
# EPSG_TARGET: n/a
# ==============================================================================
"""MCP puente: Supabase (servidor alojado) a traves de AtlasGeo."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from atlasgeo_ai.builtin_mcps.server_kit import traced_tools
from atlasgeo_ai.core.logs import setup_process_logging
from atlasgeo_ai.tools import supabase_mcp as sm

log = logging.getLogger(__name__)

SERVER_ID = "supabase_remote"   # carpeta del servidor: su log es supabase_remote.log
server: Server = Server("supabase-remote")

STATUS_TOOL = "supabase_status"


def _settings() -> sm.Settings:
    return sm.Settings(
        token=os.getenv("SUPABASE_ACCESS_TOKEN", "").strip(),
        project_ref=os.getenv("SUPABASE_PROJECT_REF", "").strip(),
        allow_write=os.getenv("SUPABASE_ALLOW_WRITE", "").strip().lower() in ("1", "true", "yes"),
        features=sm.parse_features(os.getenv("SUPABASE_FEATURES")),
        base_url=os.getenv("SUPABASE_MCP_URL", "").strip() or sm.BASE_URL,
    )


def _status_payload(s: sm.Settings, tools: int | None, error: str | None) -> dict[str, Any]:
    return {
        "proyecto": s.project_ref,
        "modo": "lectura y escritura" if s.allow_write else "solo lectura",
        "grupos": list(s.features),
        "token_configurado": bool(s.token),
        "herramientas": tools,
        "error": error,
        "nota": "El alcance (proyecto, lectura/escritura) lo fija el usuario en la WebUI de AtlasGeo, pestaña Supabase.",
    }


@server.list_tools()
async def _list_tools() -> list[Tool]:
    s = _settings()
    status = Tool(
        name=STATUS_TOOL,
        description="Estado de la conexion con Supabase a traves de AtlasGeo: proyecto, modo (lectura/escritura) y herramientas.",
        inputSchema={"type": "object", "properties": {}},
    )
    try:
        return [status, *await sm.list_tools(s)]
    except sm.SupabaseMcpError as exc:
        log.warning("supabase: no se listaron tools: %s", exc)
        return [status]


@server.call_tool()
@traced_tools(SERVER_ID)
async def _call_tool(name: str, arguments: dict[str, Any] | None) -> list[TextContent]:
    s = _settings()
    if name == STATUS_TOOL:
        try:
            n = len(await sm.list_tools(s))
            payload = _status_payload(s, n, None)
        except sm.SupabaseMcpError as exc:
            payload = _status_payload(s, None, str(exc))
        return [TextContent(type="text", text=json.dumps(payload, ensure_ascii=False, indent=2))]
    return await sm.call_tool(s, name, arguments)


async def _main() -> None:
    setup_process_logging(SERVER_ID)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(_main())
