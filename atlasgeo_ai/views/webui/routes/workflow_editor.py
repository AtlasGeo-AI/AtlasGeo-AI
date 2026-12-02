# ==============================================================================
# SCRIPT_ID: views_webui_routes_workflow_editor
# DESCRIPTION: API del editor visual de workflows: catalogo de herramientas de procesamiento (del daemon del gateway;
#   sin gateway, la ultima copia guardada), leer una receta de AtlasGeo, validarla mientras se dibuja y guardarla.
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON"}
# DEPENDENCIES: [fastapi, gateway.daemon, tools.workflows, tools.recipes]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlasgeo_ai.tools.config_store import read_json_dict, write_json
from atlasgeo_ai.tools.recipes import LAYER_SOURCES

router = APIRouter()
OFFLINE_MESSAGE = ("El gateway no esta en ejecucion: se muestra la ultima lista de herramientas conocida. Abre tu "
                   "cliente LLM para tenerla al dia.")
DAEMON_QUERY_TIMEOUT_S = 30.0      # preguntas al gateway que consultan un programa (algoritmos, detalle de uno)
DAEMON_RUN_TIMEOUT_S = 60.0
BAD_LAYER_SOURCE = "source debe ser " + " o ".join(LAYER_SOURCES)        # lanzar una receta (extrae entradas de bases antes de responder)


def _cache_path() -> Path:
    from atlasgeo_ai.paths import workflows_dir

    return workflows_dir() / "catalog_cache.json"


async def _daemon(command: dict[str, Any], timeout: float = 8.0) -> dict[str, Any] | None:
    """Respuesta del daemon del gateway (None si no esta en ejecucion o no respondio)."""
    from atlasgeo_ai.gateway import daemon

    try:
        resp = await asyncio.wait_for(daemon.send_control_command(daemon.daemon_port(), command, timeout=timeout),
                                      timeout + 4)
    except Exception:  # noqa: BLE001 - sin daemon (nadie abrio un cliente LLM) o sin permiso
        return None
    if isinstance(resp, dict):
        resp.pop("auth", None)
    return resp


async def _daemon_catalog() -> dict[str, Any] | None:
    resp = await _daemon({"cmd": "catalog"})
    return resp if resp and resp.get("ok") else None


def _gateway_down() -> JSONResponse:
    return JSONResponse({"error": "El gateway no esta en ejecucion o es anterior a esta version: reinicialo "
                                  "(atlasgeo gateway restart)."}, status_code=503)


def _reply(res: dict[str, Any], error_status: int = 400) -> JSONResponse:
    """La respuesta tal cual: 200, o `error_status` si trae `error`."""
    return JSONResponse(res, status_code=error_status if res.get("error") else 200)


def _daemon_reply(resp: dict[str, Any] | None) -> JSONResponse:
    """Respuesta de un comando del gateway; 503 si no esta en ejecucion o es anterior y no conoce el comando."""
    if resp is None or "error" in resp and "comando desconocido" in str(resp.get("error")):
        return _gateway_down()
    resp.pop("ok", None)
    return _reply(resp)


@router.get("/api/wfe/catalog")
async def api_catalog() -> JSONResponse:
    resp = await _daemon_catalog()
    if resp is not None:
        payload = {"servers": resp.get("servers") or [], "total": resp.get("total", 0)}
        _editor_flags(payload)
        try:
            cache_path = _cache_path()
            if cache_path.parent.is_dir():
                await asyncio.to_thread(write_json, cache_path, payload, None)
        except OSError:
            pass
        return JSONResponse({"online": True, **payload})
    cached = read_json_dict(_cache_path()) or {"servers": [], "total": 0}
    _editor_flags(cached)
    return JSONResponse({"online": False, **cached, "message": OFFLINE_MESSAGE})


def _editor_flags(catalog: dict[str, Any]) -> None:
    """Datos del formulario que no dependen del gateway (algoritmo, parametros dinamicos, CRS propio, campos de las
    listas y como se muestra cada campo: titulo, seccion, buscador): se fijan con esta version de la WebUI aunque el
    gateway o la copia guardada sean anteriores."""
    from atlasgeo_ai.gateway import workflow_catalog, workflow_fields
    from atlasgeo_ai.tools.recipe_data import CRS_ARGS

    for server in catalog.get("servers") or []:
        for tool in server.get("tools") or []:
            name = tool.get("name")
            if isinstance(tool.get("schema"), dict):
                tool["schema"] = workflow_fields.with_field_ui(name, workflow_catalog.with_code_file(name, tool["schema"]))
            if name in workflow_catalog.ALGORITHM_ARGS:
                tool["dynamic"] = workflow_catalog.dynamic_of(name)
            if name in CRS_ARGS:
                tool["crs_arg"] = CRS_ARGS[name][0]
            if name in workflow_catalog.LIST_ITEMS:
                tool["list_items"] = workflow_catalog.LIST_ITEMS[name]


@router.get("/api/wfe/recipes")
async def api_recipes() -> JSONResponse:
    from atlasgeo_ai.tools import workflows

    items = await asyncio.to_thread(workflows.listing, "atlas")
    folder = await asyncio.to_thread(workflows.folder)
    return JSONResponse({"recipes": [{"nombre": i["nombre"], "estado": i["estado"]} for i in items],
                         "carpeta": str(folder) if folder else None})


@router.get("/api/wfe/live")
async def api_live() -> JSONResponse:
    """Snapshot temporal que el gateway MCP publica para el editor visual."""
    from atlasgeo_ai.tools import workflow_live

    state = await asyncio.to_thread(workflow_live.current)
    return JSONResponse({"session": state})


@router.get("/api/wfe/recipe")
async def api_recipe(name: str = "") -> JSONResponse:
    from atlasgeo_ai.tools import workflows

    res = await asyncio.to_thread(workflows.read_recipe, name)
    return _reply(res)


@router.get("/api/wfe/open")
async def api_open(path: str = "") -> JSONResponse:
    """Abre la receta del archivo elegido con el dialogo del sistema (Archivo -> Abrir)."""
    from atlasgeo_ai.tools import workflows

    res = await asyncio.to_thread(workflows.open_recipe_file, path)
    return _reply(res)


@router.post("/api/wfe/validate")
async def api_validate(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.gateway import workflow_catalog
    from atlasgeo_ai.tools import recipes

    recipe = payload.get("recipe")
    if not isinstance(recipe, dict):
        return JSONResponse({"error": "recipe debe ser un objeto"}, status_code=400)
    full = {recipes.FORMAT_KEY: recipes.FORMAT_VERSION, **recipe}
    problems = await asyncio.to_thread(recipes.check, full)
    return JSONResponse({"problemas": problems + workflow_catalog.algorithm_problems(full)})


@router.post("/api/wfe/save")
async def api_save(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import workflow_live, workflows

    name = str(payload.get("name") or "")
    expected = payload.get("expected_stamp")
    res = await asyncio.to_thread(workflows.write_recipe, name, payload.get("recipe"),
                                  str(expected) if expected else None)
    if res.get("conflict"):                    # el archivo cambio fuera del editor: el usuario decide
        return JSONResponse(res, status_code=409)
    if not res.get("error"):
        # Lo que guarda el usuario manda: la edicion en vivo de esa receta (LLM) se cierra para no pisarlo despues.
        await asyncio.to_thread(workflow_live.finish_for, name)
    return _reply(res)


@router.post("/api/wfe/editor-state")
async def api_editor_state(payload: dict[str, Any]) -> JSONResponse:
    """El editor publica la receta abierta (con sus cambios sin guardar) para que el LLM pueda editarla en vivo."""
    from atlasgeo_ai.tools import workflow_live

    res = await asyncio.to_thread(workflow_live.publish_editor, str(payload.get("name") or ""),
                                  payload.get("recipe") or {}, bool(payload.get("dirty")),
                                  str(payload.get("stamp") or ""))
    return JSONResponse({"ok": not res.get("error")}, status_code=400 if res.get("error") else 200)


@router.get("/api/wfe/stamp")
async def api_stamp(name: str = "") -> JSONResponse:
    """Huella del archivo de una receta: el editor detecta si cambio fuera de el."""
    from atlasgeo_ai.tools import workflows

    return JSONResponse({"stamp": await asyncio.to_thread(workflows.recipe_stamp, name)})


@router.post("/api/wfe/describe")
async def api_describe(payload: dict[str, Any]) -> JSONResponse:
    return _daemon_reply(await _daemon({"cmd": "describe", "tool": str(payload.get("tool") or ""),
                                        "id": str(payload.get("id") or "")}, timeout=DAEMON_QUERY_TIMEOUT_S))


def _algorithms_cache() -> Path:
    from atlasgeo_ai.paths import workflows_dir

    return workflows_dir() / "algorithms_cache.json"


def _remember_algorithms(tool: str, items: list[dict[str, Any]]) -> None:
    """Junta los algoritmos vistos de cada herramienta: con el programa cerrado se busca en esta copia."""
    cache = read_json_dict(_algorithms_cache())
    known = cache.setdefault(tool, {})
    known.update({i["id"]: i for i in items if i.get("id")})
    path = _algorithms_cache()
    if path.parent.is_dir():
        write_json(path, cache, indent=None)


def _cached_algorithms(tool: str, query: str, limit: int = 40) -> list[dict[str, Any]]:
    words = [w for w in query.lower().split() if w]
    items = list(read_json_dict(_algorithms_cache()).get(tool, {}).values())
    hits = [i for i in items if all(w in (i["id"] + " " + i.get("title", "") + " " + i.get("description", "")).lower()
                                    for w in words)]
    return sorted(hits, key=lambda i: i["id"])[:limit]


@router.get("/api/wfe/algorithms")
async def api_algorithms(tool: str = "", q: str = "") -> JSONResponse:
    """Algoritmos de UNA herramienta (run_processing -> QGIS, run_envi_task -> ENVI, rustgis_run_tool -> GeoLibre,
    run_arcpy_tool -> arcpy). Sin el programa abierto, los de la ultima vez que se buscaron."""
    resp = await _daemon({"cmd": "algorithms", "tool": tool, "query": q}, timeout=DAEMON_QUERY_TIMEOUT_S)
    if resp and resp.get("ok"):
        items = resp.get("items") or []
        try:
            await asyncio.to_thread(_remember_algorithms, tool, items)
        except OSError:
            pass
        return JSONResponse({"online": True, "items": items})
    cached = await asyncio.to_thread(_cached_algorithms, tool, q)
    reason = (resp or {}).get("error") or "El gateway no esta en ejecucion."
    return JSONResponse({"online": False, "items": cached,
                         "message": f"{reason} Se muestran los algoritmos guardados ({len(cached)})."})


@router.post("/api/wfe/export_keys")
async def api_export_keys(payload: dict[str, Any]) -> JSONResponse:
    """Nombres de los archivos que exportara una caja de codigo (claves de su EXPORT), leidos del codigo escrito, del
    archivo elegido o del script guardado; el editor ofrece enlazar cada uno."""
    from atlasgeo_ai.gateway import workflow_catalog

    return JSONResponse(await asyncio.to_thread(
        workflow_catalog.export_keys, str(payload.get("code") or ""), str(payload.get("code_file") or ""),
        str(payload.get("script_id") or "")))


@router.get("/api/wfe/lookup")
async def api_lookup(kind: str = "", q: str = "", collection: str = "") -> JSONResponse:
    """Opciones de un campo con buscador (colecciones de GEE, imagenes/tablas, bandas). Usa el catalogo publico
    local: no necesita el gateway ni la sesion de Google. La primera busqueda arma el indice (cerca de un minuto)."""
    from atlasgeo_ai.gateway import workflow_catalog

    if kind == workflow_catalog.LOOKUP_SPATIAL_TABLE:     # capas de la base local elegida en la caja
        if not collection.strip():
            return JSONResponse({"items": [], "message": "Elige primero la base."})
        from atlasgeo_ai.gateway import spatial

        try:
            import pyogrio

            path = await asyncio.to_thread(spatial.resolve_db_path, collection.strip())
            names = [str(row[0]) for row in await asyncio.to_thread(pyogrio.list_layers, path)]
        except Exception as exc:  # noqa: BLE001 - base ilegible: se explica en la lista
            return JSONResponse({"items": [], "message": f"No pude leer la base: {exc}"})
        words = q.lower().split()
        names = [n for n in names if all(w in n.lower() for w in words)]
        return JSONResponse({"items": [{"id": n, "title": n, "description": "", "group": ""}
                                       for n in names[:workflow_catalog.LOOKUP_LIMIT]]})
    if kind == workflow_catalog.LOOKUP_POSTGIS_TABLE:     # tablas con geometria de la conexion elegida en la caja
        from atlasgeo_ai.gateway import postgis

        if not collection.strip():
            return JSONResponse({"items": [], "message": "Elige primero la conexión."})
        try:
            rows = await postgis.list_layers(collection.strip())
        except Exception as exc:  # noqa: BLE001 - conexion caida: se explica en la lista
            return JSONResponse({"items": [], "message": f"No pude leer las tablas: {exc}"})
        words = q.lower().split()
        rows = [r for r in rows if all(w in str(r["table"]).lower() for w in words)]
        return JSONResponse({"items": [{"id": r["table"], "title": r["table"], "group": "",
                                        "description": f"{r.get('type') or ''} {r.get('srid') or ''}".strip()}
                                       for r in rows[:workflow_catalog.LOOKUP_LIMIT]]})
    try:
        return JSONResponse(await asyncio.to_thread(workflow_catalog.lookup, kind, q, collection))
    except OSError as exc:
        return JSONResponse({"items": [], "message": f"No pude leer el catalogo de GEE ({exc}): revisa internet."})


@router.get("/api/wfe/sources")
async def api_sources() -> JSONResponse:
    """Bases espaciales que se pueden usar como entrada de una receta (registradas por el usuario)."""
    from atlasgeo_ai.gateway import postgis, spatial

    dbs = await asyncio.to_thread(spatial.registered_dbs)
    conns = await asyncio.to_thread(postgis.registered_conns)
    return JSONResponse({"spatial_db": sorted(dbs), "postgis": sorted(conns)})


@router.get("/api/wfe/layers")
async def api_layers(source: str = "", name: str = "", schema: str = "public") -> JSONResponse:
    """Capas con geometria de una base registrada (para elegir la tabla de una entrada)."""
    from atlasgeo_ai.gateway import postgis, spatial

    try:
        if source == "postgis":
            rows = await postgis.list_layers(name, schema or "public")
            layers = [{"table": r["table"], "type": r.get("type"), "srid": r.get("srid")} for r in rows]
        elif source == "spatial_db":
            import pyogrio

            from atlasgeo_ai.tools.layer_extract import quiet_measured

            path = await asyncio.to_thread(spatial.resolve_db_path, name)

            def _list() -> Any:
                with quiet_measured():
                    return pyogrio.list_layers(path)

            listed = await asyncio.to_thread(_list)
            layers = [{"table": str(row[0]), "type": str(row[1] or "")} for row in listed if row[1]]
        else:
            return JSONResponse({"error": BAD_LAYER_SOURCE}, status_code=400)
    except Exception as exc:  # noqa: BLE001 - base caida o mal registrada: el formulario muestra el motivo
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"layers": layers})


@router.post("/api/db/layer-geojson")
async def api_db_layer_geojson(payload: dict[str, Any]) -> JSONResponse:
    """Capa de una base registrada (local o remota) en GeoJSON WGS84 para verla en un mapa: solo lectura, limitada a
    lo visible (`bbox`) y a PREVIEW_LIMIT entidades."""
    from atlasgeo_ai.tools import layer_extract

    try:
        out = await layer_extract.preview(
            str(payload.get("source") or ""), str(payload.get("name") or ""), str(payload.get("table") or ""),
            schema=str(payload.get("schema") or "public"), where=str(payload.get("where") or ""),
            bbox=payload.get("bbox") or None)
    except (layer_extract.ExtractError, KeyError, ValueError, RuntimeError, OSError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(out)


@router.get("/api/wfe/fields")
async def api_fields(source: str = "", name: str = "", table: str = "", schema: str = "public") -> JSONResponse:
    """Campos de una tabla de una base registrada (para armar el filtro campo = valor sin escribir SQL)."""
    from atlasgeo_ai.gateway import postgis, spatial

    try:
        if source == "postgis":
            rows = await postgis.table_schema(name, table, schema or "public")
            fields = [str(r["column_name"]) for r in rows]
        elif source == "spatial_db":
            import pyogrio

            from atlasgeo_ai.tools.layer_extract import quiet_measured

            path = await asyncio.to_thread(spatial.resolve_db_path, name)

            def _info() -> Any:
                with quiet_measured():
                    return pyogrio.read_info(path, table)

            info = await asyncio.to_thread(_info)
            fields = [str(f) for f in info["fields"]]
        else:
            return JSONResponse({"error": BAD_LAYER_SOURCE}, status_code=400)
    except Exception as exc:  # noqa: BLE001 - tabla o base no disponible: el formulario muestra el motivo
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"fields": [f for f in fields if f and f != "None"]})


@router.get("/api/wfe/events")
async def api_events(since: float = 0.0) -> JSONResponse:
    """Avisos de las recetas (bloques Notify, recetas detenidas o con error) posteriores a `since` (epoch)."""
    import time

    from atlasgeo_ai.tools import recipe_runner

    events = await asyncio.to_thread(recipe_runner.events_since, since)
    return JSONResponse({"events": events, "now": time.time()})


@router.post("/api/wfe/run")
async def api_run(payload: dict[str, Any]) -> JSONResponse:
    args = {k: payload.get(k) for k in ("name", "workspace", "parameters", "from_step", "confirm_overwrite")}
    return _daemon_reply(await _daemon({"cmd": "run_recipe", "args": args}, timeout=DAEMON_RUN_TIMEOUT_S))


@router.get("/api/wfe/job")
async def api_job(id: str = "") -> JSONResponse:
    from atlasgeo_ai.tools import recipe_runner

    res = await asyncio.to_thread(recipe_runner.status, id)
    return _reply(res, 404) if "state" not in res else JSONResponse(res)


@router.post("/api/wfe/cancel")
async def api_cancel(payload: dict[str, Any]) -> JSONResponse:
    from atlasgeo_ai.tools import recipe_runner

    res = await asyncio.to_thread(recipe_runner.request_cancel, str(payload.get("id") or ""))
    return _reply(res, 404)


@router.get("/api/wfe/last")
async def api_last(name: str = "") -> JSONResponse:
    """Ultima corrida de una receta (para mostrar su avance o su resultado al abrirla)."""
    from atlasgeo_ai.tools import recipe_runner, workflows

    last = await asyncio.to_thread(workflows.last_run, name) or {}
    job_id = last.get("job_id")
    if not job_id or recipe_runner.job_dir(job_id) is None:
        return JSONResponse({"job": None})
    return JSONResponse({"job": await asyncio.to_thread(recipe_runner.status, job_id)})
