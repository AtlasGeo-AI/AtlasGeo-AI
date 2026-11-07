# ==============================================================================
# SCRIPT_ID: views_webui_routes_supabase
# DESCRIPTION: Endpoint de migracion de la pestana Supabase: plan (dry_run) o migracion real de una BD espacial
#   registrada (SpatiaLite/GeoPackage/PostGIS) a una conexion PostGIS registrada. Mismo motor que la tool
#   `db_migrate` y que `atlasgeo migrate`. Origen y destino van por NOMBRE: la WebUI nunca recibe ni devuelve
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


def _subset(value: Any, as_list: bool) -> dict[str, Any] | None:
    """{tabla: filtro | [columnas]} desde JSON. En ``as_list`` acepta tambien "a, b, c"."""
    if not isinstance(value, dict):
        return None
    out: dict[str, Any] = {}
    for k, v in value.items():
        if as_list:
            v = [x.strip() for x in (v.split(",") if isinstance(v, str) else v or []) if str(x).strip()]
        else:
            v = str(v or "").strip()
        if v:
            out[str(k).strip()] = v
    return out or None


def _reload_daemon_quiet() -> bool:
    """Recarga en caliente del daemon (si hay uno vivo) para que el backend aparezca/desaparezca sin reiniciar."""
    from atlasgeo_ai.gateway import daemon

    async def _go():
        return await daemon.send_control_command(daemon.daemon_port(), {"cmd": "reload"}, timeout=120.0)

    try:
        resp = asyncio.run(_go())
    except Exception:  # noqa: BLE001
        return False
    return bool(resp and resp.get("ok"))


@router.get("/api/supabase-mcp")
async def api_supabase_mcp() -> JSONResponse:
    from atlasgeo_ai.tools.config_store import AtlasConfig

    return JSONResponse(AtlasConfig().get_supabase_mcp_public())


@router.post("/api/supabase-mcp")
async def api_supabase_mcp_save(payload: dict[str, Any]) -> JSONResponse:
    """Guarda token (opcional si ya hay uno), proyecto y permiso de escritura. El token no se devuelve."""
    from atlasgeo_ai.tools import supabase_mcp as sm
    from atlasgeo_ai.tools.config_store import AtlasConfig

    ref = str(payload.get("project_ref") or "").strip()
    if not sm._REF_RE.match(ref):
        return JSONResponse({"error": "el ID del proyecto no es valido (20 caracteres; no es el nombre)"}, status_code=400)
    token = str(payload.get("token") or "").strip() or None
    if token is not None and (len(token) < 20 or any(ch.isspace() for ch in token)):
        return JSONResponse({"error": "eso no parece un token de acceso de Supabase (son unos 44 caracteres y empiezan "
                                      "por sbp_). Crealo en supabase.com/dashboard/account/tokens. La contrasena de la base "
                                      "de datos NO va aqui: va en una conexion PostGIS."}, status_code=400)
    cfg = AtlasConfig()
    if token is None and not cfg.get_supabase_mcp_public()["token_set"]:
        return JSONResponse({"error": "pega el token de acceso de Supabase"}, status_code=400)
    feats = payload.get("features")
    if isinstance(feats, str):
        feats = [f for f in feats.split(",") if f.strip()]
    if feats:
        bad = [f for f in feats if f.strip().lower() not in sm.VALID_FEATURES]
        if bad:
            return JSONResponse({"error": f"grupos no validos: {', '.join(bad)}"}, status_code=400)
    await asyncio.to_thread(
        cfg.set_supabase_mcp, token=token, project_ref=ref, allow_write=bool(payload.get("allow_write")),
        features=feats if feats else None)
    reloaded = await asyncio.to_thread(_reload_daemon_quiet)
    return JSONResponse({**cfg.get_supabase_mcp_public(), "reloaded": reloaded})


@router.post("/api/supabase-mcp/test")
async def api_supabase_mcp_test() -> JSONResponse:
    from atlasgeo_ai.tools import supabase_mcp as sm
    from atlasgeo_ai.tools.config_store import AtlasConfig

    c = AtlasConfig().get_supabase_mcp()
    s = sm.Settings(token=c["token"], project_ref=c["project_ref"], allow_write=c["allow_write"],
                    features=sm.parse_features(",".join(c["features"])))
    try:
        tools = await sm.list_tools(s, use_cache=False)
    except sm.SupabaseMcpError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"tools": len(tools), "names": [t.name for t in tools][:40],
                         "mode": "write" if s.allow_write else "read"})


@router.post("/api/supabase-mcp/clear")
async def api_supabase_mcp_clear() -> JSONResponse:
    from atlasgeo_ai.tools.config_store import AtlasConfig

    had = await asyncio.to_thread(AtlasConfig().clear_supabase_mcp)
    reloaded = await asyncio.to_thread(_reload_daemon_quiet)
    return JSONResponse({"cleared": had, "reloaded": reloaded})


@router.get("/api/mcp-clients")
async def api_mcp_clients() -> JSONResponse:
    """Clientes LLM que AtlasGeo conoce: nombre, etiqueta, si estan instalados y si se puede escribir su config."""
    from atlasgeo_ai.tools import clients

    det = await asyncio.to_thread(clients.detect)
    rows = [{"name": n, "label": d["label"], "installed": bool(d["installed"]),
             "writable": d["format"] == "json", "format": d["format"]} for n, d in det.items()]
    return JSONResponse({"clients": rows})


@router.get("/api/mcp-connections")
async def api_mcp_connections() -> JSONResponse:
    """Conexiones MCP guardadas en atlasgeo_config.json, con los secretos enmascarados."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    return JSONResponse({"connections": AtlasConfig().list_mcp_connections_public()})


@router.post("/api/mcp-connect")
async def api_mcp_connect(payload: dict[str, Any]) -> JSONResponse:
    """Valida el JSON pegado, lo agrega a la config del cliente elegido y lo registra en AtlasGeo."""
    from atlasgeo_ai.tools import mcp_connect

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
    from atlasgeo_ai.tools import mcp_connect

    name = str(payload.get("name") or "").strip()
    client = str(payload.get("client") or "").strip() or None
    try:
        rep = await asyncio.to_thread(mcp_connect.disconnect, name, client)
    except mcp_connect.ConnectError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(rep)


@router.post("/api/postgis/status")
async def api_postgis_status(payload: dict[str, Any]) -> JSONResponse:
    """¿Tiene PostGIS la conexion? Solo lectura (sin secretos en la respuesta)."""
    from atlasgeo_ai.gateway import migrate

    conn = str(payload.get("conn") or "").strip()
    if not conn:
        return JSONResponse({"error": "elige la conexion"}, status_code=400)
    try:
        return JSONResponse(await migrate.postgis_status(conn))
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.post("/api/postgis/enable")
async def api_postgis_enable(payload: dict[str, Any]) -> JSONResponse:
    """Instala PostGIS en la conexion. ESCRITURA: la UI la lanza solo tras el clic de confirmacion del usuario."""
    from atlasgeo_ai.gateway import migrate

    conn = str(payload.get("conn") or "").strip()
    if not conn:
        return JSONResponse({"error": "elige la conexion"}, status_code=400)
    try:
        return JSONResponse(await migrate.install_postgis(conn))
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.post("/api/postgis/extensions")
async def api_postgis_extensions(payload: dict[str, Any]) -> JSONResponse:
    """Estado de las extensiones espaciales de la lista cerrada en la conexion. Solo lectura."""
    from atlasgeo_ai.gateway import migrate, pg_extensions

    conn = str(payload.get("conn") or "").strip()
    if not conn:
        return JSONResponse({"error": "elige la conexion"}, status_code=400)
    try:
        return JSONResponse(await pg_extensions.extension_status(conn))
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.post("/api/postgis/extension/enable")
async def api_postgis_extension_enable(payload: dict[str, Any]) -> JSONResponse:
    """Instala UNA extension de la lista cerrada. ESCRITURA: la UI la lanza solo tras el clic del usuario."""
    from atlasgeo_ai.gateway import migrate, pg_extensions

    conn = str(payload.get("conn") or "").strip()
    if not conn:
        return JSONResponse({"error": "elige la conexion"}, status_code=400)
    try:
        return JSONResponse(await pg_extensions.install_extension(conn, str(payload.get("name") or "")))
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.post("/api/migrate/tables")
async def api_migrate_tables(payload: dict[str, Any]) -> JSONResponse:
    """Nombres de tablas del origen elegido (solo lectura) para la lista desplegable."""
    from atlasgeo_ai.gateway import migrate

    source = str(payload.get("source") or "").strip()
    if not source:
        return JSONResponse({"error": "elige el origen"}, status_code=400)
    try:
        names = await migrate.list_source_tables(
            source, str(payload.get("source_schema") or "public").strip() or "public")
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
    return JSONResponse({"tables": names})


@router.post("/api/migrate/schemas")
async def api_migrate_schemas(payload: dict[str, Any]) -> JSONResponse:
    """Esquemas con tablas espaciales de un servidor PostGIS de origen (solo lectura). Un archivo local no tiene esquemas."""
    from atlasgeo_ai.gateway import migrate

    try:
        schemas = await migrate.list_source_schemas(str(payload.get("source") or "").strip())
    except Exception as exc:  # noqa: BLE001 - sin PostGIS, sin conexion, etc.
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)
    return JSONResponse({"schemas": schemas})


@router.post("/api/migrate")
async def api_migrate(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.gateway import migrate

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
            where=_subset(payload.get("where"), False),
            columns=_subset(payload.get("columns"), True),
            schema=str(payload.get("schema") or "").strip() or None,
            source_schema=str(payload.get("source_schema") or "public").strip() or "public",
            if_exists=str(payload.get("if_exists") or "fail"),
            dry_run=payload.get("dry_run", True) is not False,
            confirm_replace=bool(payload.get("confirm_replace")),
            enable_rls=payload.get("enable_rls", True) is not False,
            limit_rows=limit,
            install_postgis=bool(payload.get("install_postgis")),
            allow_any_path=True,        # lo pide el usuario en la WebUI (con token de sesion): GeoPackage en cualquier carpeta
        )
    except migrate.MigrationError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:  # noqa: BLE001 - nunca un 500 con traza al navegador
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
    return JSONResponse(rep)
