# ==============================================================================
# SCRIPT_ID: views_webui_routes_atlas_tools
# DESCRIPTION: /api/atlas-tools: las tools de la caja AtlasGeo-AI de cada programa (fichas de ~/.atlasgeo/tools/), su
#   importacion desde un .py elegido por el usuario y su retirada. Importar usa la misma logica que
#   `atlasgeo tools import`: el daemon del gateway la prueba con los datos de prueba y solo la guarda si funciona.
#   Una capa de prueba de una base: QGIS la lee directamente; para el resto se copia a un GeoPackage temporal que se
#   borra al terminar la prueba.
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON"}
# DEPENDENCIES: [fastapi, tools.tool_registry, tools.tool_import]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlasgeo_ai.tools import tool_import, tool_registry

router = APIRouter()


@router.get("/api/atlas-tools")
async def api_atlas_tools() -> JSONResponse:
    """Tools instaladas (con programa, grupo y como ejecutarlas), los programas que tienen caja AtlasGeo-AI (se les
    importan tools) y los que guardan tools desde su propia pestaña (Colab: solo se listan y se quitan)."""
    from atlasgeo_ai.builtin_mcps.colab.engine import scripts as colab_scripts

    tools = [{**tool_registry.summary(card), "name": card.get("name"), "path": card.get("path"),
              "updated": card.get("updated")} for card in tool_registry.iter_tools()]
    servers = {server: spec.label for server, spec in tool_import.toolbox_servers().items()}
    return JSONResponse({"tools": tools, "servers": servers,
                         "listed_only": {colab_scripts.SERVER: colab_scripts.TOOLS_LABEL}})


@router.post("/api/atlas-tools/inspect")
async def api_atlas_tools_inspect(payload: dict[str, Any]) -> JSONResponse:
    """Lo que se muestra antes de importar un .py: programa, nombre, clases, imports y parametros declarados."""
    info = tool_import.prepare(str(payload.get("path") or ""), payload.get("server") or None)
    if "error" in info:
        return JSONResponse({"error": info["error"]}, status_code=400)
    info.pop("code")
    return JSONResponse({**info, "notice": tool_import.TRUST_NOTICE})


@router.post("/api/atlas-tools/import")
async def api_atlas_tools_import(payload: dict[str, Any]) -> JSONResponse:
    """Prueba la tool con los datos de prueba y, si funciona, la guarda en la caja AtlasGeo-AI de su programa."""
    if payload.get("confirmed") is not True:
        return JSONResponse({"error": "Confirma que es codigo de confianza antes de importarlo."}, status_code=400)
    info = tool_import.prepare(str(payload.get("path") or ""), payload.get("server") or None)
    if "error" in info:
        return JSONResponse({"error": info["error"]}, status_code=400)
    test = payload.get("test_parameters") or {}
    if not isinstance(test, dict):
        return JSONResponse({"error": "test_parameters debe ser un objeto {parametro: valor}."}, status_code=400)
    try:
        res = await tool_import.request_import(info["name"], info["code"], info["server"], test,
                                               bool(payload.get("overwrite")))
    finally:
        _discard_test_copies(test)          # la copia de una capa de prueba solo vive lo que dura la prueba
    if res is None:
        return JSONResponse({"error": tool_import.NO_GATEWAY}, status_code=503)
    if not res.get("saved"):
        return JSONResponse({"error": res.get("error") or "No se guardo la tool."}, status_code=422)
    return JSONResponse({key: res.get(key) for key in ("tool_id", "server", "card", "test_result", "replaced_version",
                                                       "rustgis_notice") if res.get(key) is not None})


STALE_TEST_COPY_S = 3600              # copias de prueba de una importacion cancelada: se borran pasada una hora


def _discard_test_copies(values: dict[str, Any]) -> None:
    """Borra las copias temporales de capas de prueba que uso una importacion (solo las de _test_data/)."""
    from atlasgeo_ai.paths import tool_test_data_dir

    folder = tool_test_data_dir().resolve()
    for value in values.values():
        path = Path(str(value))
        if path.suffix.lower() == ".gpkg" and path.resolve().parent == folder:
            path.unlink(missing_ok=True)


def _purge_stale_copies(folder: Path) -> None:
    for path in folder.glob("*.gpkg") if folder.is_dir() else []:
        if time.time() - path.stat().st_mtime > STALE_TEST_COPY_S:
            path.unlink(missing_ok=True)


@router.post("/api/atlas-tools/test-layer")
async def api_atlas_tools_test_layer(payload: dict[str, Any]) -> JSONResponse:
    """Dato de prueba desde una base registrada. QGIS lee una capa de un GeoPackage/SpatiaLite local directamente
    (`base.gpkg|layername=capa`): no se copia nada. En los demas casos (PostGIS, otros programas) la capa se copia a
    un GeoPackage temporal en ~/.atlasgeo/tools/_test_data/ que se borra al terminar la prueba."""
    from atlasgeo_ai.gateway import spatial
    from atlasgeo_ai.paths import tool_test_data_dir
    from atlasgeo_ai.tools import layer_extract

    source, name, table = (str(payload.get(k) or "") for k in ("source", "name", "table"))
    if source == "spatial_db" and payload.get("server") == "qgis" and table:
        try:
            db = await asyncio.to_thread(spatial.resolve_db_path, name)
        except (ValueError, OSError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse({"path": f"{Path(db).as_posix()}|layername={table}", "source": f"{name}.{table}",
                             "copied": False})
    folder = tool_test_data_dir()
    _purge_stale_copies(folder)
    output = folder / f"{layer_extract.safe_name(name)}_{layer_extract.safe_name(table)}.gpkg"
    try:
        res = await layer_extract.extract(source, name, table, {"path": str(folder), "name": "datos de prueba"},
                                          schema=str(payload.get("schema") or "public"), output=output,
                                          replace=True)   # datos de prueba de una tool: copia descartable
    except (layer_extract.ExtractError, ValueError, KeyError, RuntimeError, OSError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"path": res["path"], "features": res["features"], "source": res["source"], "copied": True})


@router.post("/api/atlas-tools/remove")
async def api_atlas_tools_remove(payload: dict[str, Any]) -> JSONResponse:
    """Quita una tool de su caja: su codigo queda archivado en _versions/."""
    res = tool_registry.remove(str(payload.get("tool_id") or ""), payload.get("server") or None)
    if "error" in res:
        return JSONResponse({"error": res["error"]}, status_code=404)
    return JSONResponse(res)
