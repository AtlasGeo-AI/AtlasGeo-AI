"""Parte de AtlasGeo AI -- MCP de ArcGIS Pro (Layer A: servidor stdio FastMCP).

Expone operaciones de geoprocesamiento de ArcGIS Pro como tools MCP para un
LLM. Este modulo JAMAS importa ``arcpy``: toda ejecucion real ocurre en un
subprocess separado (``worker.py``, Layer B) lanzado con el interprete de
``ARCPY_PYTHON_PATH`` (la instalacion de ArcGIS Pro). Por eso este archivo se
puede importar en cualquier maquina, con o sin ArcGIS Pro instalado.

Catalogo de tools (32):

1. Escape hatch y descubrimiento: ``run_arcpy_tool`` (arcpy.<toolbox>.<tool_name>(**params)),
   ``list_arcpy_toolboxes`` (nombres/miembros con ``prefix``/``limit``) y ``search_arcpy_tools``.
   ``arcgis_run_model``: herramienta de una caja .atbx/.tbx del usuario (adaptador de workflows).
2. Curadas de datos (worker headless): create_feature_class, copy_dataset, delete_dataset, buffer_features,
   clip_features, project_features, define_raster_projection, georeference_raster, repair_data_sources,
   list_map_layers, export_layout.
3. Puente en vivo con el add-in (sesion abierta de Pro): load_layers_in_arcgis, arcgis_bridge_status,
   zoom_to_layer_arcgis, set_layer_symbology, set_raster_symbology, set_layer_labels, save_arcgis_project,
   create_arcgis_layout, add_map_surround, add_layout_text, add_map_grid, close_arcgis_pro.
3d. ``run_arcpy_code`` (ULTIMO recurso): Python con arcpy dentro de la sesion abierta (como run_qgis_code de QGIS)
   o sin ventana; revisado antes de ejecutarse (code_runner.py, AtlasGeoCode.pyt).
3e. Caja AtlasGeo-AI (``atlasgeo_tools.py``, ``AtlasGeo-AI.pyt``): tools reutilizables que guarda validate_script
   del gateway (``save_atlasgeo_tool_arcgis``, solo interna; plantilla en ``atlasgeo_tool_template_arcgis``) y que se
   ejecutan con ``run_arcpy_tool(toolbox='atlasgeoai', tool_name=...)``.
4. ``health_check`` / ``ping_arcpy`` -- verificacion de disponibilidad.

Variables de entorno:

* ``ARCPY_PYTHON_PATH``        (obligatoria para ejecutar tools reales) --
  ruta al python.exe de la instalacion de ArcGIS Pro.
* ``ARCGIS_MCP_ALLOWED_ROOTS`` -- raices permitidas para rutas de archivo
  (separadas por os.pathsep), ademas de las carpetas de los workspaces registrados. Sin ninguna,
  PathGuard rechaza toda ruta (fail-closed).
* ``ARCGIS_MCP_EXTRA_TOOLBOXES`` -- toolboxes adicionales (coma) a la lista permitida de ``run_arcpy_tool``.
* ``ATLASGEO_ARCGIS_LIVE_MAX_WAIT`` -- tope (s) de espera de respuesta del puente en vivo (defecto 300).
* ``ATLASGEO_ARCGIS_DEFAULT_PROJECT`` -- .aprx por defecto del modo "project" (si no, la unica raiz permitida o la raiz
  del workspace activo de AtlasGeo).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from arcgis_mcp import atlasgeo_tools, live_bridge, symbology
from arcgis_mcp.bridge import (
    BridgeConfigError,
    WorkerFailure,
    WorkerProtocolError,
    WorkerTimeoutError,
    arcpy_python_path,
    run_job,
)
from atlasgeo_ai.builtin_mcps.path_guard import PathAccessError, PathGuard

log = logging.getLogger(__name__)


def _create_server(**settings: Any) -> FastMCP:
    """Servidor con cada tool registrada en arcgispro.log; sin el paquete atlasgeo_ai funciona igual, sin ese log."""
    try:
        from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP
    except ImportError:
        return FastMCP(**settings)
    return AtlasGeoFastMCP("arcgispro", **settings)


mcp = _create_server(
    name="ArcGISPro_mcp",
    instructions=(
        "ArcGIS Pro (arcpy) geoprocessing through the Model Context Protocol. "
        "Call list_arcpy_toolboxes() or search_arcpy_tools(query) to discover available modules/functions "
        "before invoking run_arcpy_tool() blindly. Prefer the curated tools "
        "(buffer_features, clip_features, georeference_raster, define_raster_projection, "
        "repair_data_sources, ...) when they cover the task. To show data in ArcGIS Pro use "
        "load_layers_in_arcgis (live session via the add-in, or an .aprx opened in Pro) (adds to the live Pro session when the AtlasGeo AI Bridge add-in is active). "
        "For zoom, symbology, labeling, saving, print layouts (with legend/north arrow/scale bar/attribute "
        "tables via add_map_surround, and free text via add_layout_text) or closing the open session use "
        "zoom_to_layer_arcgis, set_layer_symbology (vector), set_raster_symbology, set_layer_labels, save_arcgis_project, "
        "create_arcgis_layout, "
        "add_map_surround, add_layout_text, add_map_grid and close_arcgis_pro -- these touch arcpy.mp of "
        "the LIVE session and require the AtlasGeo AI Bridge add-in active (see arcgis_bridge_status). "
        "Reusable tools saved by AtlasGeo live in the AtlasGeo-AI toolbox: run them with "
        "run_arcpy_tool(toolbox='atlasgeoai', tool_name=...) (inside the open Pro session if there is one, otherwise "
        "without a window)."
    ),
)

_DESTRUCTIVE_HINTS = (
    "delete", "overwrite", "truncate", "drop", "remove", "erase", "purge", "rename", "append", "alter", "compact",
)
# Toolboxes de arcpy que run_arcpy_tool puede invocar (el resto, p. ej. `os` reexportado, se rechaza).
_ALLOWED_TOOLBOXES = frozenset({
    "management", "analysis", "conversion", "sa", "ddd", "cartography", "mp", "da", "ia", "lr", "na", "stats",
    "topographic", "geocoding", "edit", "geometry", "intelligence", "defense", "parcel", "reports", "ga", "gapro",
    "server", "agolservices", "nax", "sfa", "geoprocessing", "aviation", "maritime",
})
# Nombres con que se conoce un toolbox y su modulo real en arcpy: 3D Analyst es `arcpy.ddd` (un identificador no
# puede empezar con un digito).
TOOLBOX_ALIASES = {"3d": "ddd"}
_MERGE_OUTPUT_KEYS = ("out", "output")

ENV_ALLOWED_ROOTS = "ARCGIS_MCP_ALLOWED_ROOTS"
_path_guard_singleton: PathGuard | None = None


def _path_guard() -> PathGuard:
    """Guarda de rutas del servidor: relee la variable y los workspaces registrados en cada consulta."""
    global _path_guard_singleton
    if _path_guard_singleton is None:
        _path_guard_singleton = PathGuard.from_env(ENV_ALLOWED_ROOTS)
    return _path_guard_singleton


def _allowed_toolboxes() -> frozenset[str]:
    extra = {t.strip().lower() for t in os.getenv("ARCGIS_MCP_EXTRA_TOOLBOXES", "").split(",") if t.strip()}
    return _ALLOWED_TOOLBOXES | extra


_PATH_STRONG_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\|\.(gdb|shp|gpkg|sqlite|mdb|aprx|lyrx|tif|tiff|img|jp2|las|laz|lasd|csv|dbf|xlsx?|json|geojson|kml|kmz)\b", re.I)
_PATH_WEAK_BAD_RE = re.compile(r"[\s'\"=<>()]")
_IN_MEMORY_RE = re.compile(r"^(in_memory|memory)([\\/]|$)", re.I)


def _looks_like_path(value: str) -> bool:
    """Heuristica: ¿este str parece una ruta de archivo/geodatabase? (para pasarlo por PathGuard)."""
    v = value.strip()
    if len(v) > 1024:
        # Una ruta absurdamente larga NO queda libre de validacion (relleno + ``..\`` para escapar de la raiz): si
        # arranca como ruta absoluta/UNC se valida (y se rechazara). El resto es texto largo (SQL, descripciones).
        return bool(re.match(r"^[A-Za-z]:[\\/]|^\\\\", v))
    if not v or _IN_MEMORY_RE.match(v):
        return False
    if _PATH_STRONG_RE.search(v):
        return True
    if "\\" in v:
        return not re.search(r"[=<>']", v)
    if "/" in v:
        return not _PATH_WEAK_BAD_RE.search(v)
    return False


_NAME_PARAM_KEYS = frozenset({"out_name", "name", "out_feature_class_name", "gdb_name", "out_layer_name"})


def _is_bare_name_param(key: str, value: Any) -> bool:
    """``out_name='t.gdb'`` es un NOMBRE (arcpy lo une a ``out_folder_path``, que si pasa por PathGuard), no una ruta.

    Solo para parametros de nombre conocidos y valores sin separadores, unidad ni ``..`` (no puede escapar de la raiz).
    """
    if str(key).lower() not in _NAME_PARAM_KEYS or not isinstance(value, str):
        return False
    v = value.strip()
    return bool(v) and not re.search(r"[\\/:]|\.\.", v)


def _iter_path_values(value: Any):
    """Cada str de `value` (recursivo en listas/dicts; partido por ';') que parece una ruta."""
    if isinstance(value, str):
        if ";" in value:      # lista de rutas: se valida cada una (la cadena entera podria colarse bajo una raiz)
            for part in value.split(";"):
                if _looks_like_path(part):
                    yield part.strip()
        elif _looks_like_path(value):
            yield value
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _iter_path_values(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_path_values(item)


def _looks_destructive(tool_name: str, params: dict[str, Any] | None = None) -> bool:
    """Nombre con Delete*/Truncate*/Rename/Append/... o Merge cuya salida ya existe en disco."""
    lowered = (tool_name or "").lower()
    if any(hint in lowered for hint in _DESTRUCTIVE_HINTS):
        return True
    # `code_block` ejecuta Python arbitrario dentro de arcpy (CalculateField...): nunca sin confirmacion explicita.
    if params and any(str(k).lower() == "code_block" and isinstance(v, str) and v.strip() for k, v in params.items()):
        return True
    if "merge" in lowered and params:
        for key, value in params.items():
            if isinstance(value, str) and str(key).lower().startswith(_MERGE_OUTPUT_KEYS) and os.path.exists(value):
                return True
    return False


def _live_wait(timeout: float) -> float:
    """Espera real por el puente: la pedida por el llamador, con tope por entorno (ATLASGEO_ARCGIS_LIVE_MAX_WAIT)."""
    try:
        cap = float(os.getenv("ATLASGEO_ARCGIS_LIVE_MAX_WAIT", "300"))
    except ValueError:
        cap = 300.0
    return max(1.0, min(float(timeout), cap if cap > 0 else 300.0))


def _failed(payload: dict[str, Any]) -> dict[str, Any]:
    """Error de una tool con la forma comun de los servidores (`error` con el mensaje), sin perder `status`,
    `error_type` y `message`, que el LLM y las skills usan para decidir el siguiente paso."""
    return {**payload, "error": payload.get("message") or payload.get("error_type") or "error"}


async def _call_worker(action: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Invoca el worker de arcpy y traduce cualquier fallo conocido a un
    envelope de error legible para el LLM (nunca deja escapar un traceback
    crudo al cliente MCP)."""
    try:
        result = await run_job(action, params, timeout=timeout)
        return {"status": "ok", "result": result}
    except BridgeConfigError as exc:
        return _failed({"status": "error", "error_type": "BridgeConfigError", "message": str(exc)})
    except WorkerTimeoutError as exc:
        return _failed({"status": "error", "error_type": "WorkerTimeoutError", "message": str(exc)})
    except WorkerProtocolError as exc:
        return _failed({"status": "error", "error_type": "WorkerProtocolError", "message": str(exc)})
    except WorkerFailure as exc:
        return _failed({
            "status": "error",
            "error_type": exc.error.get("type", "WorkerFailure"),
            "message": str(exc),
        })
    except Exception as exc:  # noqa: BLE001 - ultima red de seguridad
        return _failed({"status": "error", "error_type": type(exc).__name__, "message": str(exc)})


async def _guarded_job(
    action: str,
    resolve_paths: dict[str, str | None],
    extra_params: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    """Resuelve las rutas declaradas en ``resolve_paths`` contra PathGuard
    antes de despachar el job. Si alguna ruta cae fuera de las raices
    permitidas, se devuelve un error sin llegar a lanzar el worker."""
    guard = _path_guard()
    resolved: dict[str, Any] = dict(extra_params)
    try:
        for key, raw_value in resolve_paths.items():
            if isinstance(raw_value, str) and _IN_MEMORY_RE.match(raw_value.strip()):
                resolved[key] = raw_value.strip()      # workspace 'memory'/'in_memory': RAM de arcpy, no toca disco
            else:
                resolved[key] = None if raw_value is None else str(guard.resolve(raw_value))
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})
    return await _call_worker(action, resolved, timeout)


# ---------------------------------------------------------------------------
# 1. Escape hatch generico -- el corazon de la cobertura completa de arcpy.
# ---------------------------------------------------------------------------


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def run_arcpy_tool(
    toolbox: str,
    tool_name: str,
    params: dict[str, Any] | None = None,
    path_params: list[str] | None = None,
    confirm: bool = False,
    timeout: float = 300.0,
    extensions: list[str] | None = None,
) -> dict[str, Any]:
    """Despacha cualquier funcion de arcpy: ``arcpy.<toolbox>.<tool_name>(**params)``.

    * ``toolbox`` y ``tool_name`` deben ser identificadores simples (letras,
      digitos, guion bajo; sin puntos). Se validan con una regex ANTES de
      resolverse dinamicamente, para bloquear dunders (``__class__`` etc.).
    * ``path_params``: lista de claves dentro de ``params`` cuyo valor es una
      ruta de archivo; cada una se valida contra ``ARCGIS_MCP_ALLOWED_ROOTS``
      antes de ejecutar la tool. Cualquier ruta en ``params`` que NO se
      declare aqui no pasa por PathGuard: declara siempre las rutas de
      entrada/salida relevantes.
    * Si ``tool_name`` contiene una palabra que sugiere una operacion
      destructiva (delete/overwrite/truncate/drop/remove/erase/purge/rename/append, o Merge sobre una salida
      que ya existe), se exige ``confirm=true``; de lo contrario la llamada se rechaza.
    * ``toolbox`` debe ser uno de los toolboxes de arcpy permitidos (management, analysis, conversion, sa, ddd (3D Analyst; '3d' tambien vale),
      cartography, mp, da, ia, lr, na, stats, topographic, geocoding, ...).
    * TODO valor de ``params`` que parezca una ruta (con ``\\``, ``/``, ``.gdb``, ``.shp``, ``C:``...) se valida
      contra PathGuard, este o no en ``path_params``.
    * ``extensions``: licencias a reservar (ej. ["Spatial"]); se deducen del toolbox (sa->Spatial, ddd->3D,
      ia->ImageAnalyst) y se devuelven al terminar. El resultado incluye ``messages`` (arcpy.GetMessages()).
    * Toolbox ``sa`` (algebra de mapas: Slope, Int, Con...): devuelven un raster temporal; pasa ``out_raster`` (ruta
      de salida) en ``params`` para guardarlo (no es argumento de la funcion; se valida con PathGuard).
    * Usa ``list_arcpy_toolboxes`` primero para descubrir el ``toolbox`` y
      ``tool_name`` exactos antes de invocar esto a ciegas.
    """
    toolbox = TOOLBOX_ALIASES.get(str(toolbox).strip().lower(), toolbox)
    atlasgeo_tool = str(toolbox).strip().lower() == atlasgeo_tools.ALIAS
    if not atlasgeo_tool and str(toolbox).strip().lower() not in _allowed_toolboxes():
        return _failed({
            "status": "error",
            "error_type": "ToolboxNotAllowed",
            "message": f"El toolbox {toolbox!r} no esta permitido. Permitidos: {sorted(_allowed_toolboxes())}.",
        })
    if _looks_destructive(tool_name, params) and not confirm:
        return {
            "status": "confirmation_required",
            "message": (
                f"'{tool_name}' parece una operacion destructiva. "
                "Vuelve a llamar con confirm=true si estas seguro."
            ),
        }

    raw_params = dict(params or {})
    resolve_paths: dict[str, str | None] = {}
    for key in path_params or []:
        if key in raw_params:
            resolve_paths[key] = raw_params.pop(key)

    guard = _path_guard()
    try:
        for key, raw_value in resolve_paths.items():
            raw_params[key] = None if raw_value is None else str(guard.resolve(raw_value))
        # Defensa en profundidad: cualquier otro valor que parezca ruta debe caer dentro de las raices permitidas.
        for key, value in raw_params.items():
            if key in resolve_paths:
                continue
            if _is_bare_name_param(key, value):
                continue
            for candidate in _iter_path_values(value):
                guard.resolve(candidate)
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})

    if atlasgeo_tool:
        return await _run_atlasgeo_tool(tool_name, raw_params, timeout)
    job: dict[str, Any] = {"toolbox": toolbox, "tool_name": tool_name, "params": raw_params}
    if extensions:
        job["extensions"] = [str(e) for e in extensions]
    return await _call_worker("run_generic_tool", job, timeout)


async def _run_atlasgeo_tool(tool_name: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Tool de la caja AtlasGeo-AI (``run_arcpy_tool(toolbox='atlasgeoai')``; las rutas de ``params`` ya pasaron por
    PathGuard). Con ArcGIS Pro abierto y el puente activo corre DENTRO de la sesion (sus salidas se anaden al mapa
    activo); si no, en el worker de arcpy sin ventana."""
    job = {"toolbox": str(atlasgeo_tools.ensure_toolbox()), "tool": tool_name, "alias": atlasgeo_tools.ALIAS,
           "params": params}
    beat = live_bridge.heartbeat()
    if beat is not None and not live_bridge.is_outdated(beat.get("bridge_version"), RUN_CODE_MIN_BRIDGE):
        return await _run_code_live(atlasgeo_tools.live_run_code(), job, beat["pid"], timeout)
    outcome = await _call_worker("curated:run_toolbox_tool", job, timeout)
    return {**outcome, "mode": "headless"}


async def _refresh_live_toolbox(timeout: float = 60.0) -> dict[str, Any] | None:
    """Pide a la sesion abierta de Pro que anada o recargue la caja AtlasGeo-AI (tras guardar una tool). None si no hay
    Pro abierto; un aviso si su puente es anterior a la accion."""
    beat = live_bridge.heartbeat()
    if beat is None:
        return None
    if live_bridge.is_outdated(beat.get("bridge_version"), atlasgeo_tools.REFRESH_MIN_BRIDGE):
        return {"status": "skipped", "message": "El puente de ArcGIS Pro no recarga la caja AtlasGeo-AI: " + _INSTALL_HINT}
    return await _run_live_action(atlasgeo_tools.REFRESH_ACTION, {}, beat["pid"], timeout)


def _registered_workflow(path: str) -> bool:
    """La caja es un workflow que el usuario registro (puede vivir fuera de los workspaces: solo se lee)."""
    try:
        from atlasgeo_ai.tools import workflows
    except Exception:  # noqa: BLE001 - sin paquete atlasgeo_ai: solo valen las raices permitidas
        return False
    target = os.path.normcase(os.path.abspath(path))
    return any(os.path.normcase(p) == target for p in workflows.registered_paths("arcgis"))


@mcp.tool()
async def arcgis_run_model(toolbox: str, tool: str, params: dict[str, Any] | None = None,
                           timeout: float = 1800.0) -> dict[str, Any]:
    """Ejecuta una herramienta de una caja de ArcGIS Pro del usuario (.atbx/.tbx: modelo de ModelBuilder o script)
    TAL CUAL, con ``params`` = {nombre_parametro: valor}. Adaptador de los workflows de AtlasGeo: usa workflow_run con
    el alias registrado. La caja debe estar registrada como workflow o dentro de un workspace; toda ruta de
    ``params`` (entradas y salidas) pasa por PathGuard."""
    if not os.path.isfile(toolbox) or not toolbox.lower().endswith((".atbx", ".tbx")):
        return _failed({"status": "error", "error_type": "NotFound", "message": f"No existe la caja .atbx/.tbx: {toolbox}"})
    guard = _path_guard()
    try:
        if not _registered_workflow(toolbox):
            guard.resolve(toolbox)
        for key, value in (params or {}).items():
            if _is_bare_name_param(key, value):
                continue
            for candidate in _iter_path_values(value):
                guard.resolve(candidate)
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})
    job = {"toolbox": os.path.abspath(toolbox), "tool": tool, "params": dict(params or {})}
    return await _call_worker("curated:run_toolbox_tool", job, timeout)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_arcpy_toolboxes(
    toolbox: str | None = None, prefix: str | None = None, limit: int = 0, timeout: float = 60.0
) -> dict[str, Any]:
    """Explora los modulos/funciones disponibles de arcpy con ``dir()``.

    * Sin ``toolbox``: SOLO los nombres de los toolboxes de primer nivel de arcpy
      (management, analysis, sa, mp, ...).
    * Con ``toolbox`` (ej. "management"): lista las funciones/tools de ese
      submodulo. Usa el resultado como fuente de ``tool_name`` para
      ``run_arcpy_tool``.
    * ``prefix``: solo nombres que empiecen asi (ej. "Buffer"); ``limit``: maximo de nombres (0 = todos). La
      respuesta trae ``total`` y ``truncated``. Para buscar por texto usa ``search_arcpy_tools``.
    """
    return await _call_worker(
        "list_toolbox_members", {"toolbox": toolbox, "prefix": prefix, "limit": int(limit or 0)}, timeout
    )


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def search_arcpy_tools(query: str, timeout: float = 60.0) -> dict[str, Any]:
    """Busca herramientas de geoprocesamiento de arcpy por nombre o por su descripcion, en todos los
    toolboxes (management, analysis, sa, mp, ...). Equivalente a ``search_geoprocessing_tools`` de QGIS.

    Usa el resultado (``toolbox`` + ``tool_name``) en ``get_arcpy_tool_details`` y luego en ``run_arcpy_tool``.
    """
    return await _call_worker("curated:search_tools", {"query": query}, timeout)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_arcpy_tool_details(toolbox: str, tool_name: str, timeout: float = 60.0) -> dict[str, Any]:
    """Que hace una herramienta de arcpy y sus parametros (nombre, tipo, entrada/salida, obligatorio y descripcion),
    leidos de su propia documentacion. Llamala antes de ``run_arcpy_tool`` para pasarle los ``params`` correctos.
    Equivalente a ``get_algorithm_details`` de QGIS. Ej.: toolbox='analysis', tool_name='PairwiseDissolve'."""
    return await _call_worker("curated:tool_details", {"toolbox": toolbox, "tool_name": tool_name}, timeout)


# ---------------------------------------------------------------------------
# 3. Tools curadas de alto valor, con contrato explicito.
# ---------------------------------------------------------------------------


@mcp.tool()
async def create_feature_class(
    out_path: str,
    geometry_type: str = "POLYGON",
    spatial_reference: str | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Crea una feature class vacia en una geodatabase o shapefile folder.

    * ``out_path``: ruta completa de salida, ej. ``C:/gis/datos.gdb/mi_capa``.
    * ``geometry_type``: POINT, MULTIPOINT, POLYGON, POLYLINE o MULTIPATCH.
    * ``spatial_reference``: codigo EPSG (ej. "4326") o nombre de sistema de
      referencia; opcional.
    """
    return await _guarded_job(
        "curated:create_feature_class",
        resolve_paths={"out_path": out_path},
        extra_params={"geometry_type": geometry_type, "spatial_reference": spatial_reference},
        timeout=timeout,
    )


@mcp.tool()
async def copy_dataset(in_path: str, out_path: str, convert: bool = False, timeout: float = 300.0) -> dict[str, Any]:
    """Copia un dataset (feature class, tabla o raster) a una nueva ubicacion.

    ``Copy`` de ArcGIS no cruza workspaces distintos (p. ej. GeoPackage -> gdb). Si pasa, el error lo indica y sugiere
    ``db_migrate`` (o QGIS ``gdal:convertformat``); con ``convert=true`` se intenta la conversion nativa de arcpy
    (ExportFeatures / ExportTable / CopyRaster), que es opcional."""
    return await _guarded_job(
        "curated:copy_dataset",
        resolve_paths={"in_path": in_path, "out_path": out_path},
        extra_params={"convert": bool(convert)},
        timeout=timeout,
    )


@mcp.tool()
async def export_layers_to_gpkg(
    gpkg_path: str, items: list[dict[str, str]], overwrite: bool = False, timeout: float = 600.0
) -> dict[str, Any]:
    """Guarda varias clases de entidad FINALES como capas de UN SOLO GeoPackage (estandar abierto, en vez de un
    archivo por capa). items = [{"path": "<feature class o capa; los pasos intermedios en 'memory\\nombre'>",
    "name": "nombre de la capa en el gpkg"}]. `overwrite=true` reemplaza el .gpkg si existe; si no, anade
    capas al existente. Solo los resultados finales se escriben: los intermedios quedan en el workspace 'memory'."""
    if not items:
        return _failed({"status": "error", "message": "items vacio"})
    guard = _path_guard()
    resolved_items: list[dict[str, str]] = []
    try:
        for it in items[:60]:
            raw = str(it["path"])
            path = raw if _IN_MEMORY_RE.match(raw.strip()) else str(guard.resolve(raw))
            resolved_items.append({"path": path, "name": str(it.get("name") or "")})
    except (KeyError, PathAccessError) as exc:
        return _failed({"status": "error", "error_type": type(exc).__name__, "message": str(exc)})
    return await _guarded_job(
        "curated:export_layers_to_gpkg",
        resolve_paths={"gpkg_path": gpkg_path},
        extra_params={"items": resolved_items, "overwrite": bool(overwrite)},
        timeout=timeout,
    )


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def delete_dataset(path: str, confirm: bool = False, timeout: float = 120.0) -> dict[str, Any]:
    """Elimina PERMANENTEMENTE un dataset (feature class, tabla, raster, gdb).

    Requiere ``confirm=true``; esta accion no se puede deshacer.
    """
    if not confirm:
        return {
            "status": "confirmation_required",
            "message": f"Se eliminara '{path}' de forma permanente. Vuelve a llamar con confirm=true.",
        }
    return await _guarded_job(
        "curated:delete_dataset",
        resolve_paths={"path": path},
        extra_params={},
        timeout=timeout,
    )


@mcp.tool()
async def buffer_features(in_path: str, out_path: str, distance: str, timeout: float = 300.0) -> dict[str, Any]:
    """Genera poligonos de buffer alrededor de las geometrias de entrada.

    * ``distance``: valor con unidad (ej. "100 Meters") o el nombre de un campo.
    """
    return await _guarded_job(
        "curated:buffer_features",
        resolve_paths={"in_path": in_path, "out_path": out_path},
        extra_params={"distance": distance},
        timeout=timeout,
    )


@mcp.tool()
async def clip_features(in_path: str, clip_path: str, out_path: str, timeout: float = 300.0) -> dict[str, Any]:
    """Recorta (clip) las geometrias de ``in_path`` con la extension de ``clip_path``."""
    return await _guarded_job(
        "curated:clip_features",
        resolve_paths={"in_path": in_path, "clip_path": clip_path, "out_path": out_path},
        extra_params={},
        timeout=timeout,
    )


@mcp.tool()
async def project_features(
    in_path: str, out_path: str, out_coor_system: str, timeout: float = 300.0
) -> dict[str, Any]:
    """Reproyecta un dataset a otro sistema de coordenadas.

    * ``out_coor_system``: codigo EPSG (ej. "32718" para UTM 18S) o nombre.
    """
    return await _guarded_job(
        "curated:project_features",
        resolve_paths={"in_path": in_path, "out_path": out_path},
        extra_params={"out_coor_system": out_coor_system},
        timeout=timeout,
    )


@mcp.tool()
async def define_raster_projection(
    raster_path: str, spatial_reference: str, timeout: float = 60.0
) -> dict[str, Any]:
    """Asigna un sistema de coordenadas a un raster que no tiene uno declarado (no reproyecta datos,
    solo declara el CRS sobre las coordenadas ya existentes). Para reproyectar un raster que YA tiene
    CRS usa ``run_arcpy_tool`` con ``management.ProjectRaster``.
    """
    return await _guarded_job(
        "curated:define_raster_projection",
        resolve_paths={"raster_path": raster_path},
        extra_params={"spatial_reference": spatial_reference},
        timeout=timeout,
    )


@mcp.tool()
async def georeference_raster(
    in_path: str,
    out_path: str,
    source_control_points: list[list[float]],
    target_control_points: list[list[float]],
    transform_type: str = "POLYORDER1",
    spatial_reference: str | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Georreferencia un raster sin coordenadas (foto/escaneo) contra puntos de control conocidos, igual
    que la barra Georreferenciacion de ArcGIS Pro (``arcpy.management.Warp``).

    * ``source_control_points``: puntos en pixeles de la imagen de entrada, ej. ``[[120, 340], ...]``.
    * ``target_control_points``: sus coordenadas del mundo real correspondientes, en el mismo orden.
      Minimo 3 pares.
    * ``transform_type``: POLYORDER1 (afin, por defecto), POLYORDER2, POLYORDER3, SPLINE o ADJUST.
    * ``spatial_reference``: si se indica, declara ese CRS sobre el raster resultante (``DefineProjection``).
    """
    return await _guarded_job(
        "curated:georeference_raster",
        resolve_paths={"in_path": in_path, "out_path": out_path},
        extra_params={
            "source_control_points": source_control_points,
            "target_control_points": target_control_points,
            "transform_type": transform_type,
            "spatial_reference": spatial_reference,
        },
        timeout=timeout,
    )


@mcp.tool()
async def repair_data_sources(
    project_path: str, old_path: str, new_path: str, timeout: float = 120.0
) -> dict[str, Any]:
    """Repara rutas de datos rotas en un proyecto ``.aprx``: reemplaza ``old_path`` por ``new_path`` en
    todas las capas/tablas del proyecto y reporta las que sigan rotas tras el reemplazo. Guarda el
    proyecto si el reemplazo tuvo efecto.

    * ``old_path``/``new_path``: rutas o prefijos de conexion tal como los usa ArcGIS Pro (ej. una
      carpeta o geodatabase que se movio de lugar).
    """
    guard = _path_guard()
    try:
        resolved_project = str(guard.resolve(project_path))
        resolved_new = str(guard.resolve(new_path))
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})
    # Editar en disco un .aprx que Pro tiene abierto se pisa con su proximo guardado (o corrompe el cambio).
    for session in live_bridge.sessions():
        if _same_path(session.get("project"), resolved_project):
            return _failed({
                "status": "error", "error_type": "ProjectOpenInPro", "pid": session.get("pid"),
                "message": f"El proyecto '{resolved_project}' esta abierto en ArcGIS Pro (pid {session.get('pid')}): "
                           "reparar el archivo en disco entraria en conflicto con la sesion. Cierra el proyecto en Pro "
                           "(close_arcgis_pro con save=true, o desde Pro) y repite.",
            })
    return await _call_worker(
        "curated:repair_data_sources",
        {"project_path": resolved_project, "old_path": old_path, "new_path": resolved_new},
        timeout,
    )


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_map_layers(
    project_path: str, map_name: str | None = None, timeout: float = 60.0
) -> dict[str, Any]:
    """Lista los mapas y capas de un proyecto ``.aprx`` de ArcGIS Pro."""
    return await _guarded_job(
        "curated:list_map_layers",
        resolve_paths={"project_path": project_path},
        extra_params={"map_name": map_name},
        timeout=timeout,
    )


@mcp.tool()
async def export_layout(
    project_path: str,
    layout_name: str,
    out_path: str,
    out_format: str = "PDF",
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Exporta un layout de un proyecto ``.aprx`` a PDF/PNG/JPEG/TIFF."""
    return await _guarded_job(
        "curated:export_layout",
        resolve_paths={"project_path": project_path, "out_path": out_path},
        extra_params={"layout_name": layout_name, "out_format": out_format},
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# 3b. Cargar capas en ArcGIS Pro (equivalente a load_layer de QGIS).
# arcpy corre fuera de Pro y no puede tocar la ventana abierta ("CURRENT" solo existe dentro de Pro).
# Por eso hay dos caminos, y load_layers_in_arcgis elige solo:
#   * EN VIVO: si el add-in "AtlasGeo AI Bridge" esta cargado en un Pro abierto (heartbeat reciente), las capas
#     se anaden al mapa activo de esa sesion. No hace falta crear ni elegir proyecto.
#   * PROYECTO: si no hay puente, se escribe un .aprx (se crea si no existe) con las capas y se abre en Pro.
# ---------------------------------------------------------------------------

_INSTALL_HINT = "Instala el puente en vivo con `atlasgeo arcgis install-addin` y reinicia ArcGIS Pro."


def _same_path(a: Any, b: Any) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _active_workspace_root(roots: tuple, preferred: str | None = None) -> str | None:
    """Carpeta del workspace ``preferred`` (el FOCO de la sesion, que pasa el gateway) si cae dentro de las raices
    permitidas; si no, la del primer workspace ACTIVO de AtlasGeo que lo haga (None si no hay)."""
    try:
        from atlasgeo_ai.core.config_store import AtlasConfig

        cfg = AtlasConfig()
        workspaces = cfg.list_workspaces()
        names = list(cfg.get_active_workspaces())
        if preferred and preferred in workspaces:
            names.insert(0, preferred)
        for name in names:
            path = str((workspaces.get(name) or {}).get("path", "")).strip()
            if not path:
                continue
            for root in roots:
                if _same_path(path, root) or os.path.normcase(os.path.abspath(path)).startswith(
                        os.path.normcase(str(root)) + os.sep):
                    return path
    except Exception:  # noqa: BLE001 - sin paquete atlasgeo_ai o sin config: se usa otra regla
        log.debug("sin paquete atlasgeo_ai o sin config: se usa otra regla", exc_info=True)
    return None


def _default_project_path(workspace: str | None = None) -> str:
    """.aprx por defecto del modo project, de forma DETERMINISTA: env ATLASGEO_ARCGIS_DEFAULT_PROJECT; si no, la unica
    raiz permitida; si hay varias, la carpeta del workspace activo. Con varias raices y sin workspace activo se
    pide project_path explicito (antes se tomaba roots[0], que dependia del orden de registro)."""
    explicit = os.getenv("ATLASGEO_ARCGIS_DEFAULT_PROJECT", "").strip()
    if explicit:
        return explicit
    guard = _path_guard()
    if not guard.is_configured():
        raise PathAccessError("No hay raices permitidas: define ARCGIS_MCP_ALLOWED_ROOTS o registra un workspace.")
    base = None
    if len(guard.roots) == 1:
        base = str(guard.roots[0])
    else:
        base = _active_workspace_root(guard.roots, workspace)
    if base is None:
        raise PathAccessError(
            "Hay varias raices permitidas y ningun workspace activo: indica project_path (ruta del .aprx) "
            "o define ATLASGEO_ARCGIS_DEFAULT_PROJECT."
        )
    return os.path.join(base, "AtlasGeo AI", "AtlasGeoAI.aprx")


def _pro_running() -> bool:
    """True si hay un proceso ArcGISPro.exe en marcha (con o sin el add-in)."""
    from atlasgeo_ai.core.procs import running

    return bool(running(("ArcGISPro.exe",)))


def _open_in_pro(project_path: str) -> dict[str, Any]:
    """Abre el .aprx en Pro, salvo que ya haya una instancia: ``os.startfile`` lanzaria una SEGUNDA instancia por
    llamada. Siempre devuelve la ruta para que el usuario lo abra a mano."""
    if not hasattr(os, "startfile"):
        return {"opened": False, "path": project_path, "reason": "solo disponible en Windows"}
    if _pro_running():
        return {"opened": False, "path": project_path,
                "reason": "ArcGIS Pro ya esta abierto (sin el puente activo): no se lanza otra instancia. "
                          "Abre el proyecto desde Pro: " + project_path}
    try:
        os.startfile(project_path)  # type: ignore[attr-defined]
        return {"opened": True, "path": project_path}
    except OSError as exc:
        return {"opened": False, "path": project_path, "reason": str(exc)}


_CONTAINER_HINTS = (".gpkg", ".gdb", ".sqlite", ".mdb")


async def _resolve_datasets(paths: list[str], layer_names: list[str] | None) -> tuple[list[str], list[str], list[dict]] | dict[str, Any]:
    """Los datasets dentro de un contenedor (a.gpkg\\capa, a.gdb\\fc, o el contenedor entero) no existen como archivo:
    arcpy los traduce a rutas de catalogo validas (p. ej. a.gpkg\\main.capa) antes de enviarlos al mapa."""
    if not any(h in p.lower() for p in paths for h in _CONTAINER_HINTS):
        return paths, list(layer_names or []), []
    outcome = await _call_worker("curated:resolve_datasets", {"data_paths": paths}, 120.0)
    if outcome.get("status") != "ok":
        return outcome
    names = layer_names or []
    per_input: dict[str, int] = {}
    for item in outcome["result"]["resolved"]:
        per_input[item["input"]] = per_input.get(item["input"], 0) + 1
    by_input = {path: (names[i] if i < len(names) else "") for i, path in enumerate(paths)}
    resolved = outcome["result"]["resolved"]
    return ([r["path"] for r in resolved],
            [by_input.get(r["input"], "") if per_input[r["input"]] == 1 else "" for r in resolved],
            outcome["result"]["errors"])


async def _send_live(resolved: list[str], map_name: str | None, layer_names: list[str] | None, wait: float,
                     pre_errors: list[dict] | None = None, pid: int | None = None) -> dict[str, Any]:
    request_id = live_bridge.submit(resolved, map_name, layer_names, pid=pid, ttl=wait)
    result = await asyncio.to_thread(live_bridge.wait_result, request_id, wait)
    if result is None:
        cancelled = live_bridge.cancel(request_id)
        return _failed({"status": "error", "error_type": "BridgeTimeout", "request_id": request_id, "cancelled": cancelled,
                "message": f"El puente no respondio en {wait:.0f}s (Pro ocupado o cerrado). "
                           + ("La peticion se cancelo: no se ejecutara mas tarde." if cancelled else
                              "Pro ya la habia tomado: puede terminar de aplicarse (comprueba el mapa antes de repetirla).")})
    result["errors"] = list(pre_errors or []) + list(result.get("errors", []))
    if result.get("added"):
        return {"status": "ok", "mode": "live", "result": result}
    return _failed({"status": "error", "mode": "live", "result": result, "error_type": "LayerLoadError",
                    "message": "; ".join(e.get("error", "") for e in result.get("errors", []))})


@mcp.tool()
async def load_layers_in_arcgis(
    data_paths: list[str],
    project_path: str | None = None,
    map_name: str | None = None,
    layer_names: list[str] | None = None,
    open_in_pro: bool = True,
    mode: str = "auto",
    session_pid: int | None = None,
    timeout: float = 300.0,
    workspace: str | None = None,
) -> dict[str, Any]:
    """Carga shapefiles, feature classes (.gdb), rasters o nubes LAS/LAZ en ArcGIS Pro.

    `mode="auto"` (defecto): si el add-in AtlasGeo AI Bridge esta activo en un Pro abierto, las capas entran al mapa
    ACTIVO de esa sesion (sin proyectos). Si no, se escribe un proyecto `.aprx` (`project_path`, o
    `AtlasGeo AI/AtlasGeoAI.aprx` dentro del workspace activo / unica raiz permitida; creado en blanco si no existe) y se
    abre en Pro, salvo que Pro ya este abierto (entonces solo se devuelve la ruta).
    `mode="live"` exige el puente; `mode="project"` fuerza el .aprx. Las rutas deben estar en un workspace
    registrado en AtlasGeo (o en ARCGIS_MCP_ALLOWED_ROOTS). Si hay varias sesiones de Pro abiertas se usa la mas antigua con
    proyecto; `session_pid` elige otra (ver arcgis_bridge_status).
    """
    if mode not in ("auto", "live", "project"):
        return _failed({"status": "error", "error_type": "ValueError", "message": "mode debe ser auto, live o project."})
    guard = _path_guard()
    try:
        resolved = [str(guard.resolve(p)) for p in data_paths]
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})

    target = live_bridge.heartbeat(session_pid)
    bridge_up = target is not None
    if mode in ("auto", "live") and bridge_up:
        prepared = await _resolve_datasets(resolved, layer_names)
        if isinstance(prepared, dict):
            return prepared
        live_paths, live_names, pre_errors = prepared
        if not live_paths:
            return _failed({"status": "error", "error_type": "NoValidDatasets",
                    "message": "; ".join(e["error"] for e in pre_errors) or "No hay datasets que cargar."})
        return await _send_live(live_paths, map_name, live_names, wait=_live_wait(timeout), pre_errors=pre_errors, pid=target["pid"])
    if mode == "live":
        return _failed({"status": "error", "error_type": "BridgeNotActive",
                "message": "No hay un ArcGIS Pro abierto con el puente activo. " + _INSTALL_HINT})

    try:
        project = str(guard.resolve(project_path or _default_project_path(workspace)))
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})
    outcome = await _call_worker(
        "curated:add_layers_to_project",
        {"project_path": project, "data_paths": resolved, "map_name": map_name, "layer_names": layer_names or []},
        timeout,
    )
    if outcome.get("status") == "ok":
        outcome["mode"] = "project"
        if open_in_pro and outcome["result"].get("added"):
            if bridge_up:
                # Abrir otro .aprx con Pro ya en marcha lanza/cambia sesiones y puede dejar sin puente a la actual.
                outcome["opened_in_pro"] = {"opened": False, "reason": "hay una sesion de Pro con el puente activo; no se abre "
                                            "otro proyecto para no interrumpirla. Abrelo tu si lo necesitas: " + project}
            else:
                outcome["opened_in_pro"] = _open_in_pro(project)
        outcome["tip"] = "Para cargar directo en la sesion abierta, sin proyectos: " + _INSTALL_HINT
    return outcome


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def arcgis_bridge_status() -> dict[str, Any]:
    """Indica si el puente en vivo (add-in AtlasGeo AI Bridge) esta activo en un ArcGIS Pro abierto."""
    live = live_bridge.sessions()
    target = live_bridge.heartbeat()
    expected = live_bridge.expected_bridge_version()
    sessions = []
    for b in live:
        version = b.get("bridge_version") or b.get("version")
        sessions.append({"pid": b.get("pid"), "project": b.get("project"), "busy": b.get("busy"),
                         "bridge_version": version, "outdated": live_bridge.is_outdated(version, expected)})
    return {"status": "ok", "bridge_alive": bool(live), "project": (target or {}).get("project"),
            "target_pid": (target or {}).get("pid"), "bridge_dir": str(live_bridge.bridge_dir()),
            "bridge_version_expected": expected, "sessions": sessions,
            **({"warning": "El add-in en ejecucion es mas viejo que el del repo: " + _INSTALL_HINT}
               if any(x["outdated"] for x in sessions) else {}),
            **({} if live else {"how_to_enable": _INSTALL_HINT})}


# ---------------------------------------------------------------------------
# 3c. Simbologia, etiquetado, guardado, layout y cierre sobre la sesion EN VIVO de ArcGIS Pro.
# arcpy (worker headless) no puede tocar arcpy.mp de una sesion abierta ("CURRENT" solo existe dentro de
# Pro); estas tools solo funcionan con el puente en vivo activo (ver arcgis_bridge_status).
# ---------------------------------------------------------------------------


async def _run_live_action(action: str, payload: dict[str, Any], session_pid: int | None, timeout: float,
                           min_bridge: str | None = None) -> dict[str, Any]:
    """Envia una accion al add-in de la sesion abierta y espera su resultado. ``min_bridge``: version del add-in que
    la introdujo (con uno anterior se avisa en vez de mandar una peticion que no entenderia)."""
    target = live_bridge.heartbeat(session_pid)
    if target is None:
        return _failed({"status": "error", "error_type": "BridgeNotActive",
                "message": "No hay un ArcGIS Pro abierto con el puente activo. " + _INSTALL_HINT})
    if min_bridge and live_bridge.is_outdated(target.get("bridge_version"), min_bridge):
        return _failed({"status": "error", "error_type": "BridgeOutdated",
                "message": f"El puente de ArcGIS Pro ({target.get('bridge_version') or 'sin version'}) no tiene esta "
                           f"funcion: necesita la {min_bridge}. " + _INSTALL_HINT})
    wait = _live_wait(timeout)
    request_id = live_bridge.submit_action(action, payload, pid=target["pid"], ttl=wait)
    result = await asyncio.to_thread(live_bridge.wait_result, request_id, wait)
    if result is None:
        cancelled = live_bridge.cancel(request_id)
        return _failed({"status": "error", "error_type": "BridgeTimeout", "request_id": request_id, "cancelled": cancelled,
                "message": f"El puente no respondio en {wait:.0f}s (Pro ocupado, con un dialogo abierto, o cerrado). "
                           + ("La peticion se cancelo: no se ejecutara mas tarde." if cancelled else
                              "Pro ya la habia tomado: puede terminar de aplicarse (comprueba el estado antes de repetirla).")})
    errors = result.get("errors") or []
    ok = bool(result.get("ok")) and not errors
    if ok:
        return {"status": "ok", "result": result}
    return _failed({"status": "error", "result": result, "error_type": "LiveBridgeError",
                    "message": "; ".join(e.get("error", "") for e in errors) or result.get("message")
                    or "La operacion no se pudo completar."})


@mcp.tool()
async def zoom_to_layer_arcgis(
    layer: str, map_name: str | None = None, session_pid: int | None = None, timeout: float = 60.0
) -> dict[str, Any]:
    """Centra y ajusta la escala de la vista activa a la extension de una capa, en la sesion EN VIVO de
    ArcGIS Pro. Requiere el puente activo y que el mapa de la capa tenga una vista abierta.
    (Solo ArcGIS Pro. En QGIS se usa `zoom_to_layer`; el sufijo evita que el router las confunda.)
    """
    return await _run_live_action("zoom_to_layer", {"layer": layer, "map": map_name}, session_pid, timeout)


@mcp.tool()
async def set_layer_symbology(
    layer: str,
    fill_color: list[int] | None = None,
    outline_color: list[int] | None = None,
    outline_width: float | None = None,
    field: str | None = None,
    field_colors: dict[str, list[int]] | None = None,
    map_name: str | None = None,
    session_pid: int | None = None,
    timeout: float = 60.0,
    mode: str | None = None,
    color_ramp: str | None = None,
    colors: list[list[int]] | None = None,
    invert: bool = False,
    classes: int = 5,
    method: str = "natural_breaks",
    breaks: list[float] | None = None,
) -> dict[str, Any]:
    """Simbologia de una capa VECTORIAL en el mapa activo de la sesion EN VIVO de ArcGIS Pro (rasters:
    ``set_raster_symbology``). Requiere el puente activo (ver ``arcgis_bridge_status``).

    * ``layer``: nombre exacto de la capa en la tabla de contenido.
    * ``mode``='single': un solo simbolo de ``fill_color``. Es el modo por defecto sin ``field``.
    * ``mode``='unique_values': un color por cada valor de ``field``, tomados de la rampa; ``field_colors`` fija
      colores concretos ({"Bosque": [46,125,50]}). Es el modo por defecto con ``field``.
    * ``mode``='graduated': colores graduados de un ``field`` NUMERICO en ``classes`` clases (2-32) por ``method`` =
      natural_breaks, quantile, equal_interval, geometrical_interval o standard_deviation; ``breaks`` = limites
      superiores propios (clasificacion manual, reemplaza classes y method).
    * Rampa: ``color_ramp`` = nombre de una rampa de los estilos de Pro (p. ej. "Yellow to Red", "Greens (5 Classes)")
      o ``colors`` = 2 o mas colores [r,g,b] de inicio a fin; ``invert`` la invierte. Sin ninguno, la de Pro.
    * Colores [r,g,b] o [r,g,b,a] (0-255). ``fill_color`` es el relleno del modo single; ``outline_color`` y
      ``outline_width`` (pt) se aplican a todas las clases (en lineas, ``outline_width`` es el grosor).
    """
    try:
        request = symbology.vector_request(layer, mode, field, field_colors, fill_color, outline_color, outline_width,
                                           color_ramp, colors, invert, classes, method, breaks)
    except symbology.SymbologyError as exc:
        return _failed({"status": "error", "error_type": "InvalidSymbology", "message": str(exc)})
    min_bridge = symbology.SYMBOLOGY_MIN_BRIDGE if symbology.needs_new_bridge(request) else None
    return await _run_live_action("set_symbology", {"layer": layer, "map": map_name, **request},
                                  session_pid, timeout, min_bridge)


@mcp.tool()
async def set_raster_symbology(
    layer: str,
    mode: str = "stretch",
    bands: list[int] | None = None,
    stretch_type: str | None = None,
    min_percent: float | None = None,
    max_percent: float | None = None,
    std_devs: float | None = None,
    color_ramp: str | None = None,
    colors: list[list[int]] | None = None,
    invert: bool = False,
    field: str | None = None,
    classes: int = 5,
    method: str = "natural_breaks",
    breaks: list[float] | None = None,
    value_colors: dict[str, list[int]] | None = None,
    map_name: str | None = None,
    session_pid: int | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Simbologia de una capa RASTER en el mapa activo de la sesion EN VIVO de ArcGIS Pro (vectores:
    ``set_layer_symbology``). Requiere el puente activo (ver ``arcgis_bridge_status``).

    * ``mode``='stretch': una banda estirada sobre una rampa (DEM, NDVI, pendientes...). ``bands``=[B] (desde 1,
      por defecto la 1). ``stretch_type`` = percent_clip (``min_percent``/``max_percent`` recortados en cada
      extremo), minimum_maximum, standard_deviation (``std_devs``), histogram_equalize o none.
    * ``mode``='rgb': composicion de bandas, ``bands``=[R,G,B] (por defecto [1,2,3]); admite los mismos estiramientos.
    * ``mode``='classify': clases de los valores en ``classes`` (2-32) por ``method`` = natural_breaks, quantile,
      equal_interval, geometrical_interval o standard_deviation; ``breaks`` = limites superiores propios.
    * ``mode``='unique_values': un color por valor (rasters de clases o coberturas); ``value_colors`` fija colores
      concretos ({"1": [0,100,0]}). ``field``: campo de la tabla del raster que se usa (por defecto Value).
    * Rampa (stretch, classify, unique_values): ``color_ramp`` = nombre de una rampa de los estilos de Pro
      (p. ej. "Elevation #1", "Red-Yellow-Green (Continuous)") o ``colors`` = 2 o mas colores [r,g,b] de inicio a
      fin; ``invert`` la invierte. Sin ninguno, la de Pro (gris en stretch).
    """
    try:
        request = symbology.raster_request(mode, bands, stretch_type, min_percent, max_percent, std_devs, color_ramp,
                                           colors, invert, field, classes, method, breaks, value_colors)
    except symbology.SymbologyError as exc:
        return _failed({"status": "error", "error_type": "InvalidSymbology", "message": str(exc)})
    return await _run_live_action("set_raster_symbology", {"layer": layer, "map": map_name, **request},
                                  session_pid, timeout, symbology.SYMBOLOGY_MIN_BRIDGE)


@mcp.tool()
async def set_layer_labels(
    layer: str,
    enabled: bool = True,
    label_field: str | None = None,
    font_size: float = 10.0,
    text_color: list[int] | None = None,
    map_name: str | None = None,
    session_pid: int | None = None,
    timeout: float = 60.0,
    halo: bool = True,
    halo_color: list[int] | None = None,
    halo_size: float = 1.5,
) -> dict[str, Any]:
    """Activa/desactiva el etiquetado de una capa en el mapa activo de la sesion EN VIVO de ArcGIS Pro.

    Requiere el puente activo. ``label_field``: campo a mostrar como etiqueta (crea/reemplaza la primera
    clase de etiquetas de la capa); si se omite, solo cambia la visibilidad de las etiquetas ya
    configuradas. ``text_color``: [r,g,b] o [r,g,b,a], por defecto negro.

    ``halo`` (mascara de texto, por defecto activa): contorno de ``halo_color`` ([r,g,b], blanco por defecto) y
    ``halo_size`` puntos alrededor de las letras para que se lean sobre cualquier fondo; ``halo=false`` lo quita.
    """
    return await _run_live_action(
        "set_labels",
        {"layer": layer, "map": map_name, "enabled": enabled, "label_field": label_field,
         "font_size": font_size, "text_color": text_color,
         "halo": halo, "halo_color": halo_color, "halo_size": halo_size},
        session_pid, timeout,
    )


@mcp.tool()
async def save_arcgis_project(
    project_path: str | None = None, session_pid: int | None = None, timeout: float = 60.0,
    workspace: str | None = None,
) -> dict[str, Any]:
    """Guarda el proyecto ``.aprx`` abierto en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo.

    Si el proyecto aun NO tiene titulo (``Untitled``), se guarda en ``project_path`` sin abrir el dialogo "Guardar
    como" de Pro; por defecto ``<workspace en foco>/AtlasGeo AI/AtlasGeoAI.aprx`` (``workspace``: nombre del
    workspace; el gateway pasa el de la sesion). Un proyecto que ya tiene ruta se guarda donde esta (``project_path``
    se ignora)."""
    try:
        target = str(_path_guard().resolve(project_path)) if project_path else None
        if target is None:
            try:
                target = str(_path_guard().resolve(_default_project_path(workspace)))
            except PathAccessError:
                target = None        # sin workspace claro: el add-in pedira project_path solo si el proyecto no tiene titulo
    except PathAccessError as exc:
        return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})
    return await _run_live_action("save_project", {"project_path": target}, session_pid, timeout)


@mcp.tool()
async def create_arcgis_layout(
    layout_name: str,
    map_name: str | None = None,
    page_width: float = 29.7,
    page_height: float = 21.0,
    page_units: str = "Centimeters",
    session_pid: int | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Crea (o reutiliza si ya existe un layout con ese nombre) un layout de impresion con un marco de
    mapa y lo abre en vista de diseno, en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo.

    ``page_units``: Centimeters (defecto), Millimeters, Inches o Points.
    """
    return await _run_live_action(
        "create_layout",
        {"layout_name": layout_name, "map": map_name, "page_width": page_width, "page_height": page_height,
         "page_units": page_units},
        session_pid, timeout,
    )


@mcp.tool()
async def add_map_surround(
    layout_name: str,
    surround_type: str,
    layer: str | None = None,
    map_name: str | None = None,
    map_frame: str | None = None,
    x: float | None = None,
    y: float | None = None,
    width: float | None = None,
    height: float | None = None,
    session_pid: int | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Agrega leyenda, norte, barra de escala o tabla de atributos a un layout existente, en la sesion EN
    VIVO de ArcGIS Pro. Requiere el puente activo y que el layout ya tenga un marco de mapa (create_arcgis_layout).

    * ``surround_type``: "legend", "north_arrow", "scale_bar" o "table".
    * ``layer``: obligatorio solo para "table" (la capa cuya tabla de atributos se muestra).
    * ``map_frame``: nombre del marco de mapa destino si el layout tiene mas de uno; por defecto el primero.
    * ``x``/``y``/``width``/``height``: posicion y tamano en pagina (unidades del layout); si se omiten se
      usa una posicion por defecto razonable segun el tipo.
    """
    return await _run_live_action(
        "add_map_surround",
        {"layout_name": layout_name, "surround_type": surround_type, "layer": layer, "map": map_name,
         "map_frame": map_frame, "x": x, "y": y, "width": width, "height": height},
        session_pid, timeout,
    )


@mcp.tool()
async def add_layout_text(
    layout_name: str,
    text: str,
    x: float | None = None,
    y: float | None = None,
    font_size: float = 18.0,
    text_color: list[int] | None = None,
    session_pid: int | None = None,
    timeout: float = 60.0,
    halo: bool = True,
    halo_color: list[int] | None = None,
    halo_size: float = 1.5,
) -> dict[str, Any]:
    """Agrega un texto libre (titulo, nota, mensaje) a un layout existente, en la sesion EN VIVO de
    ArcGIS Pro. Requiere el puente activo. Sin ``x``/``y`` se ubica centrado cerca del borde superior.

    ``halo`` (mascara de texto, por defecto activa): contorno de ``halo_color`` ([r,g,b], blanco por defecto) y
    ``halo_size`` puntos alrededor de las letras para que se lean sobre el mapa; ``halo=false`` lo quita.
    """
    return await _run_live_action(
        "add_layout_text",
        {"layout_name": layout_name, "text": text, "x": x, "y": y, "font_size": font_size, "text_color": text_color,
         "halo": halo, "halo_color": halo_color, "halo_size": halo_size},
        session_pid, timeout,
    )


@mcp.tool()
async def add_map_grid(
    layout_name: str,
    grid_spacing: float,
    grid_type: str = "measured",
    grid_name: str | None = None,
    map_frame: str | None = None,
    session_pid: int | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Agrega una grilla de coordenadas o graticula al marco de mapa de un layout existente, en la sesion
    EN VIVO de ArcGIS Pro. Requiere el puente activo y que el layout ya tenga un marco de mapa
    (create_arcgis_layout).

    * ``grid_type``: "measured" (grilla en el sistema de coordenadas proyectado del mapa, por defecto) o
      "graticule" (lineas de latitud/longitud).
    * ``grid_spacing``: intervalo entre lineas, en unidades del mapa (measured) o grados (graticule).
    * ``map_frame``: nombre del marco de mapa destino si el layout tiene mas de uno; por defecto el primero.
    """
    return await _run_live_action(
        "add_map_grid",
        {"layout_name": layout_name, "grid_type": grid_type, "grid_spacing": grid_spacing,
         "grid_name": grid_name, "map_frame": map_frame},
        session_pid, timeout,
    )


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def close_arcgis_pro(
    save: bool = False, confirm: bool = False, session_pid: int | None = None, timeout: float = 30.0,
    discard_changes: bool = False,
) -> dict[str, Any]:
    """Cierra ArcGIS Pro (la sesion con el puente activo).

    Requiere ``confirm=true``: corta la sesion del usuario de inmediato, sin mas avisos. Usa
    ``save=true`` para guardar el proyecto abierto justo antes de cerrar. Con ``save=false`` y cambios sin
    guardar, Pro mostraria un dialogo que bloquea el cierre: el add-in lo informa en vez de colgarse, salvo
    que pases ``discard_changes=true`` para descartarlos de forma explicita.
    """
    if not confirm:
        return {
            "status": "confirmation_required",
            "message": "Esto cierra ArcGIS Pro de inmediato. Vuelve a llamar con confirm=true "
                       "(anade save=true para guardar antes de cerrar).",
        }
    return await _run_live_action(
        "close_pro",
        {"save": save, **({"discard_changes": True} if discard_changes and not save else {})},
        session_pid, timeout,
    )


# ---------------------------------------------------------------------------
# 3d. Codigo propio con arcpy (ULTIMO recurso): en vivo (dentro de Pro, ve el proyecto abierto) o sin ventana.
# ---------------------------------------------------------------------------

_CODE_TOOLBOX = Path(__file__).resolve().parent / "AtlasGeoCode.pyt"   # la ejecuta el add-in (accion run_code)
RUN_CODE_MIN_BRIDGE = "1.8.0"          # primera version del add-in con la accion run_code
_MIN_REASON_WORDS = 5


def _code_problem(code: str, reason: str) -> str | None:
    """Por que no se ejecuta este codigo (None si se puede): sin codigo, sin `reason` o con llamadas peligrosas."""
    if not code.strip():
        return "Falta `code`: el Python con arcpy que quieres ejecutar."
    if len(" ".join((reason or "").split()).split()) < _MIN_REASON_WORDS:
        return ("Falta `reason`: explica en una frase (>= 5 palabras) que herramienta probaste (run_arcpy_tool, "
                "set_layer_symbology, set_layer_labels, create_arcgis_layout...) y que le falta para esta tarea.")
    try:
        from atlasgeo_ai.executor.ast_inspector import inspect as ast_inspect
    except ImportError:
        return "No se puede revisar el codigo (falta el paquete atlasgeo_ai): no se ejecuta sin revision."
    violations = ast_inspect(code)
    if violations:
        return "El codigo no pasa la revision de seguridad: " + "; ".join(v.message for v in violations)
    return None


def _code_outcome(raw: dict[str, Any], mode: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Respuesta de run_arcpy_code: igual en los dos modos (output, result, error y traceback si fallo)."""
    out: dict[str, Any] = {"status": "ok" if raw.get("ok") else "error", "mode": mode,
                           **{k: v for k, v in (extra or {}).items() if v is not None}}
    for key in ("output", "result", "error", "traceback"):
        if raw.get(key) not in (None, ""):
            out[key] = raw[key]
    if not raw.get("ok"):
        out.setdefault("error_type", "CodeError")
        out["message"] = raw.get("error") or "El codigo fallo."
        return _failed(out)
    return out


async def _run_code_live(code: str, args: dict[str, Any], session_pid: int | None, timeout: float) -> dict[str, Any]:
    folder = live_bridge.bridge_dir() / "code"
    folder.mkdir(parents=True, exist_ok=True)
    stem = uuid.uuid4().hex
    files = {k: folder / f"{stem}{ext}" for k, ext in (("code", ".py"), ("request", ".json"), ("result", ".result.json"))}
    try:
        files["code"].write_text(code, encoding="utf-8")
        files["request"].write_text(json.dumps({"code_file": str(files["code"]), "args": args,
                                                "result_file": str(files["result"])}, ensure_ascii=False), encoding="utf-8")
        bridge = await _run_live_action("run_code", {"toolbox": str(_CODE_TOOLBOX), "request_file": str(files["request"])},
                                        session_pid, timeout)
        try:
            raw = json.loads(files["result"].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return bridge                   # no llego a ejecutarse (puente caido, sin proyecto, timeout...)
    finally:
        for f in files.values():
            with contextlib.suppress(OSError):
                f.unlink(missing_ok=True)
    info = bridge.get("result") or {}
    return _code_outcome(raw, "live", {"project": info.get("project")})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def run_arcpy_code(
    code: str,
    reason: str = "",
    args: dict[str, Any] | None = None,
    mode: Literal["auto", "live", "headless"] = "auto",
    project: str | None = None,
    session_pid: int | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """ULTIMO RECURSO. Antes usa run_arcpy_tool (cualquier herramienta de arcpy; search_arcpy_tools para encontrarla),
    las tools curadas (buffer_features, clip_features, project_features...) y las del mapa abierto
    (load_layers_in_arcgis, set_layer_symbology, set_layer_labels, create_arcgis_layout, add_map_surround...).

    Ejecuta Python con arcpy, igual que run_qgis_code en QGIS. `reason` es OBLIGATORIO: una frase con la tool que
    probaste y que le falta. El codigo pasa una revision de seguridad (sin os.system, subprocess, eval/exec...).

    * mode="live" (o "auto" con ArcGIS Pro abierto y el puente activo): corre DENTRO de Pro. `PROJECT` es el
      proyecto abierto (arcpy.mp.ArcGISProject("CURRENT")) y `MAP` su mapa activo: puedes leer y cambiar las capas
      cargadas, su simbologia, definiciones y layouts.
    * mode="headless" (o "auto" sin Pro abierto): corre en el Python de ArcGIS Pro sin ventana; con `project`
      (.aprx) tambien hay `PROJECT`/`MAP` (guarda con PROJECT.save()).
    * `args`: datos para el codigo (`ARGS`). Lo que imprimes vuelve en `output`; asigna `_result` para devolver
      datos estructurados.
    """
    problem = _code_problem(code, reason)
    if problem:
        return {"status": "rejected", "error_type": "CodeRejected", "message": problem}
    if args is not None and not isinstance(args, dict):
        return _failed({"status": "error", "error_type": "InvalidArgs", "message": "`args` debe ser un objeto {nombre: valor}."})
    beat = None if project else live_bridge.heartbeat(session_pid)
    if mode == "live" or (mode == "auto" and beat is not None):
        if beat is None:
            return _failed({"status": "error", "error_type": "BridgeNotActive",
                    "message": "No hay un ArcGIS Pro abierto con el puente activo. " + _INSTALL_HINT})
        if live_bridge.is_outdated(beat.get("bridge_version"), RUN_CODE_MIN_BRIDGE):
            return _failed({"status": "error", "error_type": "BridgeOutdated",
                    "message": f"El puente de ArcGIS Pro es anterior a {RUN_CODE_MIN_BRIDGE} y no ejecuta codigo. "
                               + _INSTALL_HINT})
        return await _run_code_live(code, args or {}, beat["pid"], timeout)
    resolved: dict[str, Any] = {"code": code, "args": args or {}}
    if project:
        try:
            resolved["project"] = str(_path_guard().resolve(project))
        except PathAccessError as exc:
            return _failed({"status": "error", "error_type": "PathAccessError", "message": str(exc)})
    outcome = await _call_worker("run_code", resolved, timeout)
    if outcome["status"] != "ok":
        return {**outcome, "mode": "headless"}
    return _code_outcome(outcome["result"], "headless", {"project": resolved.get("project")})


# ---------------------------------------------------------------------------
# 3e. Tools reutilizables de la caja AtlasGeo-AI (las guarda validate_script del gateway).
# ---------------------------------------------------------------------------


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def atlasgeo_tool_template_arcgis() -> dict[str, Any]:
    """Plantilla comentada de una tool de la caja AtlasGeo-AI de ArcGIS Pro (una herramienta de caja de Python
    con sus reglas). Usala para convertir un proceso que se va a repetir en tool: escribela con esta estructura y
    guardala con validate_script(server='arcgispro', save=true, test_parameters=...)."""
    return {"template": atlasgeo_tools.template(),
            "save_with": "validate_script(server='arcgispro', script_id=<nombre de la clase>, script=<codigo>, "
                         "save=true, test_parameters={...})",
            "run_with": atlasgeo_tools.run_with("<nombre>")}


@mcp.tool()
async def save_atlasgeo_tool_arcgis(code: str, tool_name: str, test_parameters: dict[str, Any] | None = None,
                                    overwrite: bool = False, reason: str = "") -> dict[str, Any]:
    """INTERNA del gateway: la llama validate_script(server='arcgispro', save=true). Valida la tool con arcpy y la
    instala en la caja AtlasGeo-AI. Llamada directa: se rechaza."""
    from atlasgeo_ai.tools import internal_call

    if internal_call.check(code, reason) != internal_call.SIGNED:
        return {"saved": False, "error": "Usa validate_script(server='arcgispro', save=true, test_parameters=...): el "
                                         "gateway revisa el codigo antes de guardarlo como tool."}
    out = await atlasgeo_tools.save(tool_name, code, dict(test_parameters or {}), _call_worker,
                                    overwrite=bool(overwrite))
    if out.get("saved"):
        refreshed = await _refresh_live_toolbox()
        if refreshed is not None:
            out["arcgis_pro"] = refreshed
    return out


# ---------------------------------------------------------------------------
# 4. Verificacion de disponibilidad.
# ---------------------------------------------------------------------------


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def health_check() -> dict[str, Any]:
    """Verifica la configuracion del servidor sin lanzar el worker de arcpy
    (rapido: no arranca ArcGIS Pro). Usa ``ping_arcpy`` para confirmar que
    arcpy realmente responde."""
    try:
        python_exe = arcpy_python_path()
        configured = True
    except BridgeConfigError:
        python_exe = None
        configured = False
    guard = _path_guard()
    report: dict[str, Any] = {
        "status": "ok" if configured else "error",
        "arcpy_python_path_configured": configured,
        "arcpy_python_path": python_exe,
        "allowed_roots": [str(root) for root in guard.roots],
    }
    if not configured:
        report["error_type"] = "BridgeConfigError"
        report["message"] = ("ARCPY_PYTHON_PATH no esta configurado o no apunta a un python.exe existente: "
                             "las tools que usan arcpy no funcionaran (el puente en vivo si).")
        return _failed(report)
    return report


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def ping_arcpy(timeout: float = 30.0) -> dict[str, Any]:
    """Lanza el worker de arcpy y confirma que puede importar arcpy correctamente."""
    return await _call_worker("ping", {}, timeout)


def _fail_fast_if_misconfigured() -> None:
    """Falla con un mensaje claro y SystemExit(1) si ARCPY_PYTHON_PATH no
    esta configurado, en vez de dejar que el primer tool call reviente con
    un traceback critico (ver comentario en atlasgeo_ai/gateway/config.py)."""
    try:
        arcpy_python_path()
    except BridgeConfigError as exc:
        print(f"[arcgis_mcp] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    _fail_fast_if_misconfigured()
    mcp.run()
