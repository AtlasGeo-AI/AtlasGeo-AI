# ==============================================================================
# SCRIPT_ID: views_webui_routes_supabase
# DESCRIPTION: Endpoint de migracion de la pestana Supabase: plan (dry_run) o migracion real de una BD espacial
#   registrada (SpatiaLite/GeoPackage/PostGIS) a una conexion PostGIS registrada. Mismo motor que la tool
#   `db_migrate` y que `atlas-ai migrate`. Origen y destino van por NOMBRE: la WebUI nunca recibe ni devuelve
#   contrasenas.
# INPUTS: {"source": "str", "target": "str", "tables": "list[str]|str", "schema": "str", "if_exists": "str",
#          "dry_run": "bool", "confirm_replace": "bool"}
# OUTPUTS: {"report": "dict"}
# DEPENDENCIES: [fastapi, gateway.migrate]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


def _tables(value: Any) -> list[str] | None:
    if isinstance(value, str):
        value = value.split(",")
    items = [str(x).strip() for x in (value or []) if str(x).strip()]
    return items or None


@router.get("/api/mcp-clients")
async def api_mcp_clients() -> JSONResponse:
    """Clientes LLM que Atlas conoce: nombre, etiqueta, si estan instalados y si se puede escribir su config."""
    from atlas_ai.tools import clients

    det = await asyncio.to_thread(clients.detect)
    rows = [{"name": n, "label": d["label"], "installed": bool(d["installed"]),
             "writable": d["format"] == "json", "format": d["format"]} for n, d in det.items()]
    return JSONResponse({"clients": rows})


@router.get("/api/mcp-connections")
async def api_mcp_connections() -> JSONResponse:
    """Conexiones MCP guardadas en atlas_config.json, con los secretos enmascarados."""
    from atlas_ai.tools.config_store import AtlasConfig

    return JSONResponse({"connections": AtlasConfig().list_mcp_connections_public()})


@router.post("/api/mcp-connect")
async def api_mcp_connect(payload: dict[str, Any]) -> JSONResponse:
    """Valida el JSON pegado, lo agrega a la config del cliente elegido y lo registra en Atlas."""
    from atlas_ai.tools import mcp_connect

    client = str(payload.get("client") or "").strip()
    if not client:
        return JSONResponse({"error": "elige el cliente LLM"}, status_code=400)
    try:
        rep = await asyncio.to_thread(
            mcp_connect.connect, client, str(payload.get("json") or ""), str(payload.get("name") or "").strip() or None)
    except mcp_connect.ConnectError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": f"no se pudo escribir la configuracion del cliente: {exc}"}, status_code=500)
    return JSONResponse(rep, status_code=200 if rep.get("estado") in ("escrito", "manual") else 400)


@router.post("/api/mcp-disconnect")
async def api_mcp_disconnect(payload: dict[str, Any]) -> JSONResponse:
    from atlas_ai.tools import mcp_connect

    name = str(payload.get("name") or "").strip()
    client = str(payload.get("client") or "").strip() or None
    try:
        rep = await asyncio.to_thread(mcp_connect.disconnect, name, client)
    except mcp_connect.ConnectError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(rep)


@router.post("/api/migrate")
async def api_migrate(payload: dict[str, Any]) -> JSONResponse:
    from atlas_ai.gateway import migrate

    source = str(payload.get("source") or "").strip()
    target = str(payload.get("target") or "").strip()
    if not source or not target:
        return JSONResponse({"error": "elige el origen y el destino"}, status_code=400)
    limit = payload.get("limit_rows")
    try:
        limit = int(limit) if limit not in (None, "") else None
    except (TypeError, ValueError):
        return JSONResponse({"error": "limit_rows debe ser un entero"}, status_code=400)
    try:
        rep = await migrate.migrate(
            source, target,
            tables=_tables(payload.get("tables")),
            schema=str(payload.get("schema") or "").strip() or None,
            source_schema=str(payload.get("source_schema") or "public").strip() or "public",
            if_exists=str(payload.get("if_exists") or "fail"),
            dry_run=payload.get("dry_run", True) is not False,
            confirm_replace=bool(payload.get("confirm_replace")),
            enable_rls=payload.get("enable_rls", True) is not False,
            limit_rows=limit,
        )
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:  # noqa: BLE001 - nunca un 500 con traza al navegador
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
    return JSONResponse(rep)
