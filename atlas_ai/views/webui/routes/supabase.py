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

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


def _tables(value: Any) -> list[str] | None:
    if isinstance(value, str):
        value = value.split(",")
    items = [str(x).strip() for x in (value or []) if str(x).strip()]
    return items or None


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
