"""Parte de AtlasAI -- MCP de ArcGIS Pro (Layer A: servidor stdio FastMCP).

Expone operaciones de geoprocesamiento de ArcGIS Pro como tools MCP para un
LLM. Este modulo JAMAS importa ``arcpy``: toda ejecucion real ocurre en un
subprocess separado (``worker.py``, Layer B) lanzado con el interprete de
``ARCPY_PYTHON_PATH`` (la instalacion de ArcGIS Pro). Por eso este archivo se
puede importar en cualquier maquina, con o sin ArcGIS Pro instalado.

Catalogo de tools:

1. ``run_arcpy_tool``       -- dispatcher generico: arcpy.<toolbox>.<tool_name>(**params).
2. ``list_arcpy_toolboxes`` -- descubrimiento: explora arcpy con dir() antes de invocar (1).
3. Tools curadas de alto valor: create_feature_class, copy_dataset,
   delete_dataset, buffer_features, clip_features, project_features,
   list_map_layers, export_layout.
4. ``health_check`` / ``ping_arcpy`` -- verificacion de disponibilidad.

Variables de entorno:

* ``ARCPY_PYTHON_PATH``        (obligatoria para ejecutar tools reales) --
  ruta al python.exe de la instalacion de ArcGIS Pro.
* ``ARCGIS_MCP_ALLOWED_ROOTS`` -- raices permitidas para rutas de archivo
  (separadas por os.pathsep). Sin esta variable, PathGuard rechaza toda
  ruta (fail-closed).
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from arcgis_mcp.bridge import (
    BridgeConfigError,
    WorkerFailure,
    WorkerProtocolError,
    WorkerTimeoutError,
    arcpy_python_path,
    run_job,
)
from arcgis_mcp import live_bridge
from arcgis_mcp.pathguard import PathAccessError, PathGuard

mcp = FastMCP(
    name="ArcGISPro_mcp",
    instructions=(
        "ArcGIS Pro (arcpy) geoprocessing through the Model Context Protocol. "
        "Call list_arcpy_toolboxes() to discover available modules/functions "
        "before invoking run_arcpy_tool() blindly. Prefer the curated tools "
        "(buffer_features, clip_features, ...) when they cover the task. To show data in ArcGIS Pro use "
        "load_layers_in_arcgis (live session via the add-in, or an .aprx opened in Pro) (adds to the live Pro session when the Atlas AI Bridge add-in is active)."
    ),
)

_DESTRUCTIVE_HINTS = ("delete", "overwrite", "truncate", "drop", "remove", "erase", "purge")

_path_guard_singleton: PathGuard | None = None


def _path_guard() -> PathGuard:
    global _path_guard_singleton
    if _path_guard_singleton is None:
        _path_guard_singleton = PathGuard.from_env()
    return _path_guard_singleton


def _looks_destructive(tool_name: str) -> bool:
    lowered = (tool_name or "").lower()
    return any(hint in lowered for hint in _DESTRUCTIVE_HINTS)


async def _call_worker(action: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
    """Invoca el worker de arcpy y traduce cualquier fallo conocido a un
    envelope de error legible para el LLM (nunca deja escapar un traceback
    crudo al cliente MCP)."""
    try:
        result = await run_job(action, params, timeout=timeout)
        return {"status": "ok", "result": result}
    except BridgeConfigError as exc:
        return {"status": "error", "error_type": "BridgeConfigError", "message": str(exc)}
    except WorkerTimeoutError as exc:
        return {"status": "error", "error_type": "WorkerTimeoutError", "message": str(exc)}
    except WorkerProtocolError as exc:
        return {"status": "error", "error_type": "WorkerProtocolError", "message": str(exc)}
    except WorkerFailure as exc:
        return {
            "status": "error",
            "error_type": exc.error.get("type", "WorkerFailure"),
            "message": str(exc),
        }
    except Exception as exc:  # noqa: BLE001 - ultima red de seguridad
        return {"status": "error", "error_type": type(exc).__name__, "message": str(exc)}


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
            resolved[key] = None if raw_value is None else str(guard.resolve(raw_value))
    except PathAccessError as exc:
        return {"status": "error", "error_type": "PathAccessError", "message": str(exc)}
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
      destructiva (delete/overwrite/truncate/drop/remove/erase/purge), se
      exige ``confirm=true``; de lo contrario la llamada se rechaza.
    * Usa ``list_arcpy_toolboxes`` primero para descubrir el ``toolbox`` y
      ``tool_name`` exactos antes de invocar esto a ciegas.
    """
    if _looks_destructive(tool_name) and not confirm:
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
    except PathAccessError as exc:
        return {"status": "error", "error_type": "PathAccessError", "message": str(exc)}

    return await _call_worker(
        "run_generic_tool",
        {"toolbox": toolbox, "tool_name": tool_name, "params": raw_params},
        timeout,
    )


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_arcpy_toolboxes(toolbox: str | None = None, timeout: float = 60.0) -> dict[str, Any]:
    """Explora los modulos/funciones disponibles de arcpy con ``dir()``.

    * Sin ``toolbox``: lista los submodulos de primer nivel de arcpy
      (management, analysis, sa, mp, ...).
    * Con ``toolbox`` (ej. "management"): lista las funciones/tools de ese
      submodulo. Usa el resultado como fuente de ``tool_name`` para
      ``run_arcpy_tool``.
    """
    return await _call_worker("list_toolbox_members", {"toolbox": toolbox}, timeout)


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
async def copy_dataset(in_path: str, out_path: str, timeout: float = 300.0) -> dict[str, Any]:
    """Copia un dataset (feature class, tabla o raster) a una nueva ubicacion."""
    return await _guarded_job(
        "curated:copy_dataset",
        resolve_paths={"in_path": in_path, "out_path": out_path},
        extra_params={},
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
#   * EN VIVO: si el add-in "Atlas AI Bridge" esta cargado en un Pro abierto (heartbeat reciente), las capas
#     se anaden al mapa activo de esa sesion. No hace falta crear ni elegir proyecto.
#   * PROYECTO: si no hay puente, se escribe un .aprx (se crea si no existe) con las capas y se abre en Pro.
# ---------------------------------------------------------------------------

_INSTALL_HINT = "Instala el puente en vivo con `atlas-ai arcgis install-addin` y reinicia ArcGIS Pro."


def _default_project_path() -> str:
    guard = _path_guard()
    if not guard.is_configured():
        raise PathAccessError("No hay raices permitidas: define ARCGIS_MCP_ALLOWED_ROOTS o registra un workspace.")
    return str(guard.roots[0] / "AtlasAI" / "AtlasAI.aprx")


def _open_in_pro(project_path: str) -> dict[str, Any]:
    if not hasattr(os, "startfile"):
        return {"opened": False, "reason": "solo disponible en Windows"}
    try:
        os.startfile(project_path)  # type: ignore[attr-defined]
        return {"opened": True}
    except OSError as exc:
        return {"opened": False, "reason": str(exc)}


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
    request_id = live_bridge.submit(resolved, map_name, layer_names, pid=pid)
    result = await asyncio.to_thread(live_bridge.wait_result, request_id, wait)
    if result is None:
        return {"status": "error", "error_type": "BridgeTimeout", "request_id": request_id,
                "message": f"El puente no respondio en {wait:.0f}s (Pro ocupado o cerrado). La peticion sigue en cola."}
    result["errors"] = list(pre_errors or []) + list(result.get("errors", []))
    ok = bool(result.get("added"))
    return {"status": "ok" if ok else "error", "mode": "live", "result": result,
            **({} if ok else {"error_type": "LayerLoadError", "message": "; ".join(e.get("error", "") for e in result.get("errors", []))})}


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
) -> dict[str, Any]:
    """Carga shapefiles, feature classes (.gdb), rasters o nubes LAS/LAZ en ArcGIS Pro.

    `mode="auto"` (defecto): si el add-in Atlas AI Bridge esta activo en un Pro abierto, las capas entran al mapa
    ACTIVO de esa sesion (sin proyectos). Si no, se escribe un proyecto `.aprx` (`project_path`, o
    `<primera raiz>/AtlasAI/AtlasAI.aprx`, creado en blanco si no existe) y se abre en Pro.
    `mode="live"` exige el puente; `mode="project"` fuerza el .aprx. Las rutas deben estar en un workspace
    registrado en Atlas (o en ARCGIS_MCP_ALLOWED_ROOTS). Si hay varias sesiones de Pro abiertas se usa la mas antigua con
    proyecto; `session_pid` elige otra (ver arcgis_bridge_status).
    """
    if mode not in ("auto", "live", "project"):
        return {"status": "error", "error_type": "ValueError", "message": "mode debe ser auto, live o project."}
    guard = _path_guard()
    try:
        resolved = [str(guard.resolve(p)) for p in data_paths]
    except PathAccessError as exc:
        return {"status": "error", "error_type": "PathAccessError", "message": str(exc)}

    target = live_bridge.heartbeat(session_pid)
    bridge_up = target is not None
    if mode in ("auto", "live") and bridge_up:
        prepared = await _resolve_datasets(resolved, layer_names)
        if isinstance(prepared, dict):
            return prepared
        live_paths, live_names, pre_errors = prepared
        if not live_paths:
            return {"status": "error", "error_type": "NoValidDatasets",
                    "message": "; ".join(e["error"] for e in pre_errors) or "No hay datasets que cargar."}
        return await _send_live(live_paths, map_name, live_names, wait=min(timeout, 60.0), pre_errors=pre_errors, pid=target["pid"])
    if mode == "live":
        return {"status": "error", "error_type": "BridgeNotActive",
                "message": "No hay un ArcGIS Pro abierto con el puente activo. " + _INSTALL_HINT}

    try:
        project = str(guard.resolve(project_path or _default_project_path()))
    except PathAccessError as exc:
        return {"status": "error", "error_type": "PathAccessError", "message": str(exc)}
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
    """Indica si el puente en vivo (add-in Atlas AI Bridge) esta activo en un ArcGIS Pro abierto."""
    live = live_bridge.sessions()
    target = live_bridge.heartbeat()
    return {"status": "ok", "bridge_alive": bool(live), "project": (target or {}).get("project"),
            "target_pid": (target or {}).get("pid"),
            "sessions": [{"pid": b.get("pid"), "project": b.get("project"), "busy": b.get("busy")} for b in live],
            **({} if live else {"how_to_enable": _INSTALL_HINT})}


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
    return {
        "status": "ok",
        "arcpy_python_path_configured": configured,
        "arcpy_python_path": python_exe,
        "allowed_roots": [str(root) for root in guard.roots],
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def ping_arcpy(timeout: float = 30.0) -> dict[str, Any]:
    """Lanza el worker de arcpy y confirma que puede importar arcpy correctamente."""
    return await _call_worker("ping", {}, timeout)


def _fail_fast_if_misconfigured() -> None:
    """Falla con un mensaje claro y SystemExit(1) si ARCPY_PYTHON_PATH no
    esta configurado, en vez de dejar que el primer tool call reviente con
    un traceback critico (ver comentario en atlas_ai/gateway/config.py)."""
    try:
        arcpy_python_path()
    except BridgeConfigError as exc:
        print(f"[arcgis_mcp] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    _fail_fast_if_misconfigured()
    mcp.run()
