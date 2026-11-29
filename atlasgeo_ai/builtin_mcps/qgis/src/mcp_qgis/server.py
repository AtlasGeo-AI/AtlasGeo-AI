#!/usr/bin/env python3
"""
QGIS MCP Server
===============
Expone operaciones de QGIS como herramientas MCP (FastMCP). Este archivo declara la API: las herramientas, los
recursos y los prompts. La logica de apoyo vive en modulos hermanos.

    LLM  ->  FastMCP (este archivo)  ->  QgisMCPClient (TCP)  ->  plugin de QGIS

Diseno
------
Pocas herramientas *componibles*: buscar algoritmos (``search_geoprocessing_tools``), ver sus parametros
(``get_algorithm_details``), ejecutarlos (``run_processing``), cargar capas y leer el proyecto. ``run_qgis_code`` es el
ultimo recurso.

Modulos de apoyo
----------------
* ``connection``          conexion TCP persistente con QGIS, reintentos y timeouts (``send``).
* ``lifespan``            arranque sin conectar y cierre limpio.
* ``confirmation``        confirmacion de acciones destructivas.
* ``snippet_runner``      fragmentos PyQGIS fijos (``snippets/``).
* ``processing_guards``   guardas de ``run_processing`` (tamano de recorte, grados, carga de salidas, orden).
* ``code_policy``         reglas de ``run_qgis_code`` (avisos, rechazo de lo delegable, canal interno, auditoria).
* ``script_persistence``  guardado de scripts reutilizables.
* ``outguard``            las salidas solo se escriben dentro de los workspaces.
* ``skills``              skills .md: descubrimiento, lectura segura y prompts.
"""

import json
import os
import re
from typing import Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations

from src.mcp_qgis import (
    code_policy,
    confirmation,
    headless,
    outguard,
    processing_guards,
    script_persistence,
    skills,
    snippet_runner,
)
from src.mcp_qgis import connection as qgis_conn   # alias: `load_postgis_layer` tiene un parametro llamado `connection`
from src.mcp_qgis.lifespan import server_lifespan

mcp = FastMCP(
    name="Qgis_mcp",
    instructions="""QGIS integration through the Model Context Protocol.
        Use tools for actions, resources for read-only data, prompts for workflows.
        Discover available geospatial skills with list_skills() before complex tasks.""",
    lifespan=server_lifespan,
)

# * ------------------------- MCP tools for QGIS control ------------------------------


@mcp.tool(
    title="Ping",
    annotations=ToolAnnotations(readOnlyHint=True),
    structured_output=True,
)
async def ping(ctx: Context) -> dict[str, Any]:
    """
    Check QGIS plugin server connectivity.

    * Use before complex commands to ensure QGIS is available.
    * Returns 'pong' if connection is active.
    """
    return await qgis_conn.send("ping")


@mcp.tool()
async def search_geoprocessing_tools(query: str):
    """
    Search QGIS processing algorithms by name.

    * Includes native tools, GRASS, SAGA, and plugins.
    * Use this to discover the exact `algorithm` ID needed to solve a spatial task.
    """
    return processing_guards.prefer_native(await qgis_conn.send("search_geoprocessing_tools", {"search": query}))


@mcp.tool()
async def get_algorithm_details(alg_id: str) -> dict[str, Any]:
    """
    Get required parameters for a specific processing algorithm.

    * Requires `alg_id` (discover this using `search_geoprocessing_tools`).
    """
    res = await qgis_conn.send("get_algorithm_details", {"alg_id": alg_id})
    if isinstance(res, dict) and any(p.get("type") == "distance" for p in res.get("parameters", []) if isinstance(p, dict)):
        res["nota_unidades"] = ("Las distancias van en las unidades del CRS de la capa de entrada: en EPSG:4326 son GRADOS. "
                                "Para metros reproyecta antes a UTM.")
    return res


@mcp.tool()
async def run_processing(algorithm: str, parameter: dict = {}, load_outputs: bool = True, confirm_geographic: bool = False) -> dict:
    """
    Execute a QGIS processing algorithm (the FIRST choice: hundreds of native, GDAL, GRASS and SAGA algorithms).

    * Requires valid `algorithm` ID (find via `search_geoprocessing_tools`).
    * Requires `parameter` dict (discover exact keys via `get_algorithm_details`).
    * Returns a dictionary with generated layer IDs or output paths.
    * `load_outputs` (default true): the generated files are loaded into the project so the user SEES the result.
    * INTERMEDIATE steps: leave OUTPUT out or set it to 'TEMPORARY_OUTPUT'. The result is a temporary layer in the
      project and the output value is its layer id: pass that id as INPUT of the next step. Only the FINAL product
      gets a file path. Several final vectors go into ONE GeoPackage with `export_layers_to_gpkg`.
    """
    code_policy.reset_code_calls()
    # Las salidas solo se escriben dentro de los workspaces; la carpeta destino se crea porque gdal:* no lo hace.
    try:
        expected = outguard.prepare_outputs(parameter)
    except outguard.PathAccessError as exc:
        raise RuntimeError(f"Ruta de salida rechazada: {exc}") from exc
    await processing_guards.check_geographic_distance(algorithm, parameter, confirm_geographic)
    await processing_guards.check_clip_size(algorithm, parameter)
    processing_guards.check_gdal_formula(algorithm, parameter)
    response = await qgis_conn.send(
        "run_processing", {"algorithm": algorithm, "parameter": parameter}
    )
    outguard.verify_outputs(expected, algorithm)
    if load_outputs:
        loaded = await processing_guards.load_outputs(response, algorithm)
        if loaded and isinstance(response, dict):
            response["loaded_layers"] = loaded
    return response


@mcp.tool()
async def qgis_run_model(model_path: str, parameters: dict = {}, load_outputs: bool = True) -> dict:
    """
    Run a model from the QGIS Model Designer (.model3) AS IS with its inputs (adapter of AtlasGeo workflows:
    prefer workflow_run with the registered alias). `parameters`: {input_name: value}; an unknown name is rejected
    with the list of valid inputs. Output files must be inside a workspace. `load_outputs` loads the produced files.
    """
    if not os.path.isfile(model_path) or not model_path.lower().endswith(".model3"):
        return {"error": f"No existe el modelo .model3: {model_path}"}
    # Salidas = rutas con forma de archivo que aun no existen (las entradas existen): solo dentro de un workspace.
    try:
        expected = [outguard.confine(v) for v in (parameters or {}).values()
                    if isinstance(v, str) and outguard.output_paths({"OUTPUT": v}) and not os.path.exists(v)]
    except outguard.PathAccessError as exc:
        return {"error": f"Ruta de salida rechazada: {exc}"}
    code_policy.reset_code_calls()
    response = await snippet_runner.run_snippet(snippet_runner.build_snippet(
        "run_model", model_path=os.path.abspath(model_path), parameters=dict(parameters or {})))
    if isinstance(response, dict) and not response.get("error"):
        outguard.verify_outputs(expected, os.path.basename(model_path))
        if load_outputs:
            loaded = await processing_guards.load_outputs(response, "model:" + os.path.splitext(
                os.path.basename(model_path))[0])
            if loaded:
                response["loaded_layers"] = loaded
    return response


# --- Herramientas curadas (sin que el LLM tenga que programar PyQGIS) -----------------------------------------


@mcp.tool()
async def zoom_to_layer(layer_id: str) -> dict:
    """Centra el mapa de QGIS en una capa (usa el id de `get_project_context`)."""
    return await snippet_runner.run_snippet(snippet_runner.build_snippet("zoom_to_layer", layer_id=layer_id))


@mcp.tool()
async def set_raster_style(
    layer_id: str, mode: str = "rgb", bands: list[int] | None = None,
    min_value: float | None = None, max_value: float | None = None, color_ramp: str = "Viridis",
    sample_size: int = 250000,
) -> dict:
    """Aplica simbologia a un raster sin programar: `mode` = 'rgb' (bands=[R,G,B]), 'gray' (bands=[B]) o
    'pseudocolor' (bands=[B], `color_ramp` de QGIS: Viridis, Spectral, RdYlGn...). Sin min/max usa un estiramiento
    del 2 al 98 % de la capa (calculado sobre una muestra de `sample_size` pixeles para no congelar QGIS).
    Ideal para ver composiciones y resultados de indices."""
    if mode not in ("rgb", "gray", "pseudocolor"):
        return {"error": "mode debe ser rgb, gray o pseudocolor"}
    return await snippet_runner.run_snippet(snippet_runner.build_snippet(
        "set_raster_style", layer_id=layer_id, mode=mode, bands=list(bands or []),
        min_value=min_value, max_value=max_value, color_ramp=color_ramp,
        sample_size=max(1000, int(sample_size))))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_raster_info(layer_id: str, sample_size: int = 250000) -> dict:
    """Informacion de un raster cargado (tamano, bandas, CRS, resolucion, NoData y estadisticas por banda)
    sin programar. Usa el id de `get_project_context`. Las estadisticas son APROXIMADAS (muestra de
    `sample_size` pixeles) para no congelar QGIS en rasters grandes."""
    return await snippet_runner.run_snippet(snippet_runner.build_snippet("get_raster_info", layer_id=layer_id, sample_size=max(1000, int(sample_size))))


@mcp.tool()
async def load_layers(items: list[dict]) -> dict:
    """Carga varias capas de una vez: items = [{"path": "...", "name": "..."}]. Para ver resultados al terminar."""
    loaded, errors = [], []
    for it in items[:30]:
        try:
            res = await qgis_conn.send("load_layer_from_path", {"path": str(it["path"]), "name": str(it.get("name") or os.path.basename(str(it["path"])))})
        except Exception as exc:  # noqa: BLE001
            res = {"error": str(exc)}
        (loaded if isinstance(res, dict) and res.get("layer_id") else errors).append({"path": it.get("path"), **(res if isinstance(res, dict) else {})})
    return {"loaded": loaded, "errors": errors}


@mcp.tool()
async def export_layers_to_gpkg(gpkg_path: str, items: list[dict], overwrite: bool = False) -> dict:
    """Guarda varias capas VECTORIALES como capas de UN SOLO GeoPackage (en vez de un .gpkg por capa).
    items = [{"layer_id": "<id de get_project_context o de run_processing>", "name": "nombre de la capa en el gpkg"}]
    (o {"path": "archivo.shp|gpkg", "name": ...}). Usalo al final: los pasos intermedios van como salida temporal
    y solo los vectores finales se escriben aqui. `overwrite=true` reemplaza el .gpkg si ya existe; si no, anade
    las capas al existente."""
    if not items:
        return {"error": "items vacio"}
    gpkg_path, rejected = outguard.confined_output(gpkg_path)
    if rejected:
        return rejected
    return await snippet_runner.run_snippet(snippet_runner.build_snippet("export_layers_to_gpkg", gpkg_path=gpkg_path, items=list(items[:60]), overwrite=bool(overwrite)))


@mcp.tool()
async def export_map_image(path: str) -> dict:
    """Guarda en PNG lo que se ve ahora en el lienzo de QGIS (para revisar un resultado o adjuntarlo a un informe)."""
    path, rejected = outguard.confined_output(path)
    if rejected:
        return rejected
    return await snippet_runner.run_snippet(snippet_runner.build_snippet("export_map_image", path=path))


@mcp.tool()
async def set_vector_labels(
    layer_id: str, field: str = "", expression: bool = False, size: float = 10.0,
    color: str = "#000000", halo: bool = True, enabled: bool = True,
) -> dict:
    """Pone (o quita) etiquetas a una capa vectorial sin programar. `field` = nombre de un campo, o una expresion
    de QGIS si `expression=true` (p. ej. "nombre" || ' ' || round("area_ha", 1)). `halo` dibuja un contorno
    blanco para que se lea sobre cualquier fondo. `enabled=false` apaga las etiquetas."""
    return await snippet_runner.run_snippet(snippet_runner.build_snippet(
        "set_vector_labels", layer_id=layer_id, field=field, expression=bool(expression), size=float(size),
        color=color, halo=bool(halo), enabled=bool(enabled)))


@mcp.tool()
async def export_qgis_layout(
    path: str, title: str = "", layer_ids: list[str] | None = None, paper: str = "A4",
    orientation: str = "landscape", dpi: int = 150, scale: float | None = None,
    legend: bool = True, scalebar: bool = True,
) -> dict:
    """Crea un mapa impreso (titulo, mapa, leyenda y barra de escala) y lo guarda como PDF o imagen segun la
    extension de `path` (.pdf, .png, .jpg). Sin `layer_ids` usa las capas visibles y el encuadre actual del lienzo;
    con `layer_ids` se encuadra a esas capas. `scale` fija la escala (p. ej. 25000). `paper`: A4, A3, A2..."""
    if orientation not in ("landscape", "portrait"):
        return {"error": "orientation debe ser landscape o portrait"}
    path, rejected = outguard.confined_output(path)
    if rejected:
        return rejected
    return await snippet_runner.run_snippet(snippet_runner.build_snippet(
        "export_qgis_layout", path=path, title=title, layer_ids=list(layer_ids or []), paper=paper,
        landscape=orientation == "landscape", dpi=int(dpi), scale=scale, legend=bool(legend),
        scalebar=bool(scalebar)))


@mcp.tool()
async def get_project_context() -> list[dict]:
    """
    Return a snapshot of the active QGIS project state.

    * Call this FIRST to understand loaded data (layers, fields, CRS).
    * Returns a list with ID, name, type, CRS, extent and fields for all loaded layers.
    * Vectors add `geometry_type` and `feature_count`; rasters add `size` and `bands`.
    * `is_temporary=true` marks memory layers (intermediate results); see `remove_temporary_layers`.
    """
    return await qgis_conn.send("get_project_context", {})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_layer_features(
    layer_id: str,
    limit: int = 10,
    offset: int = 0,
    filter_expression: str = "",
    include_geometry: bool = False,
) -> dict:
    """
    Read rows from a vector layer's attribute table.

    * Requires `layer_id` (obtain from `get_project_context`).
    * Use `limit` (max 100 recommended) and `offset` for pagination.
    * Use QGIS syntax in `filter_expression` to filter features (e.g. "area > 10").
    * Set `include_geometry` to True ONLY if WKT geometry is explicitly needed.
    """
    return await qgis_conn.send(
        "get_layer_features",
        {
            "layer_id": layer_id,
            "limit": limit,
            "offset": offset,
            "filter_expression": filter_expression,
            "include_geometry": include_geometry,
        },
    )


@mcp.tool()
async def load_layer_from_path(path: str, name: str) -> dict:
    """
    Load a local spatial file (vector or raster) into the QGIS canvas.

    * Requires an absolute file `path`.
    * Formats are auto-detected (.shp, .gpkg, .geojson, .tif, etc).
    * Makes data immediately visible to the user.
    """
    return await qgis_conn.send("load_layer_from_path", {"path": path, "name": name})


_PG_NAME = re.compile(r"^[\w$ .\-]{1,63}$")


@mcp.tool()
async def load_postgis_layer(
    connection: str, schema: str, table: str, geom_column: str = "geom", name: str = "", key_column: str = "", sql: str = ""
) -> dict:
    """
    Load a PostGIS table into the QGIS canvas WITHOUT exporting it to a file first.

    * `connection` = name of a PostgreSQL connection SAVED in QGIS (Browser > PostgreSQL); it usually has the same name as
      the one registered in AtlasGeo. Credentials stay in QGIS: never ask for or send a password.
    * `schema`, `table`, `geom_column` (default 'geom'); `key_column` = primary key if the table has none (views).
    * `sql` = optional filter, only the WHERE condition (e.g. "uso = 'bosque'"), no ';'.
    * Needs the AtlasGeo plugin updated in QGIS (reinstall it if QGIS answers 'Unknown command type').
    """
    for label, value in (("connection", connection), ("schema", schema), ("table", table), ("geom_column", geom_column),
                         ("key_column", key_column)):
        if value and not _PG_NAME.match(value):
            return {"status": "error", "message": f"{label} no es un nombre valido: {value!r}"}
    if ";" in sql or len(sql) > 500:
        return {"status": "error", "message": "sql debe ser solo una condicion WHERE (sin ';', maximo 500 caracteres)"}
    return await qgis_conn.send("load_postgis_layer", {
        "connection": connection, "schema": schema, "table": table, "geom_column": geom_column,
        "name": name or f"{schema}.{table}", "key_column": key_column, "sql": sql,
    })


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def remove_layer(ctx: Context, layer_id: str, confirm: bool = False) -> dict:
    """
    Remove a layer from the active project without deleting its source file.

    * Requires `layer_id` (obtain from `get_project_context`).
    * Destructive action to the project state: triggers a user confirmation prompt.
    * If the client cannot show the prompt, the call is REJECTED unless `confirm=true`: ask the user first,
      then repeat the call with `confirm=true`.
    """
    confirmed = await confirmation.confirm_destructive(
        ctx,
        f"Remove layer '{layer_id}' from the project? "
        "The file on disk will NOT be deleted, but unsaved changes to the layer will be lost.",
        confirm,
    )
    if not confirmed:
        return {
            "status": "cancelled",
            "message": "Operation not confirmed. Ask the user and repeat the call with confirm=true.",
        }
    return await qgis_conn.send("remove_layer", {"layer_id": layer_id})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def remove_temporary_layers(ctx: Context, confirm: bool = False) -> dict:
    """
    Remove from the project ALL temporary layers (memory results of intermediate run_processing steps).

    * Files on disk are never touched; layers saved to a file (`is_temporary=false` in `get_project_context`) stay.
    * Use it after the final product was written, so the project does not pile up buffers/reprojections.
    * Destructive to the project state: asks for confirmation; without a prompt it needs `confirm=true`.
    """
    confirmed = await confirmation.confirm_destructive(
        ctx, "Remove ALL temporary (memory) layers from the project? Layers saved to files are kept.", confirm
    )
    if not confirmed:
        return {"status": "cancelled", "message": "Operation not confirmed. Ask the user and repeat the call with confirm=true."}
    return await qgis_conn.send("remove_temporary_layers", {})


@mcp.tool()
async def save_project(path: str = "") -> dict:
    """
    Save the active QGIS project to disk.

    * Provide an absolute `path` (.qgz or .qgs) to save as a new file.
    * Omit `path` to silently overwrite the existing project file.
    """
    if path:
        path, rejected = outguard.confined_output(path)
        if rejected:
            return {"status": "error", "message": rejected["error"]}
    return await qgis_conn.send("save_project", {"path": path})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def delete_file(ctx: Context, path: str, confirm: bool = False) -> dict:
    """
    Permanently delete a file from the filesystem.

    * THIS CANNOT BE UNDONE.
    * Use ONLY when explicitly instructed by the user to delete a file.
    * If the client cannot show a confirmation prompt, the call is REJECTED unless `confirm=true`: ask the
      user first, then repeat the call with `confirm=true`.
    """
    confirmed = await confirmation.confirm_destructive(
        ctx,
        f"⚠️  PERMANENTLY DELETE '{path}' from disk?\n"
        "This action CANNOT be undone. The file will be gone forever.",
        confirm,
    )
    if not confirmed:
        return {
            "status": "cancelled",
            "message": "Deletion not confirmed. Ask the user and repeat the call with confirm=true.",
        }
    return await qgis_conn.send("delete_file", {"path": path, "confirm": True})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def show_message(
    text: str,
    level: str = "info",
    duration: int = 5,
) -> dict:
    """
    Display a temporary visual notification in the QGIS UI.

    * Use this to inform the user about workflow progress (e.g. 'Processing layers...').
    * Valid `level` options: 'info', 'warning', 'error', 'success'.
    """
    return await qgis_conn.send(
        "show_message", {"text": text, "level": level, "duration": duration}
    )


@mcp.tool()
async def run_qgis_code(code: str, reason: str = "", script_name: str = "") -> dict:
    """
    LAST RESORT. Before writing PyQGIS use: search_geoprocessing_tools -> get_algorithm_details -> run_processing
    (loads results automatically), load_layer_from_path / load_layers, set_raster_style, set_vector_labels,
    export_qgis_layout, zoom_to_layer, get_raster_info, export_map_image. Only when none covers the task.

    `reason` is REQUIRED: one sentence saying which tool you tried and what it lacks. Short code that only does
    what a tool already does is rejected with the name of the tool to call instead.

    Execute arbitrary Python code inside the live QGIS environment.
    Substantial reusable code (>= 20 lines) is saved once; pass `script_name` to name it explicitly.
    """
    internal = code_policy.is_internal_call(code, reason)     # validate_script / run_generated_script del gateway (autenticado)
    if code_policy.strict_mode() and not internal:
        tools = code_policy.delegable_tools(code)
        if tools:
            code_policy.audit("rejected_delegable", tools=tools, reason=reason, code=code[:400])
            return {
                "status": "rejected",
                "error": "Ese codigo ya lo resuelve una herramienta curada; no se ejecuto. Usa: " + ", ".join(tools) + ".",
                "use_instead": tools,
            }
        problem = code_policy.reason_problem(reason)
        if problem:
            code_policy.audit("rejected_reason", reason=reason, code=code[:400])
            return {"status": "rejected", "error": problem}
    try:
        response = await qgis_conn.send(headless.CODE_COMMAND, {"code": code})
    except RuntimeError as exc:        # error de ejecucion en QGIS (con traceback acotado): se audita y se propaga
        code_policy.audit("executed", reason=reason, lines=len(code.splitlines()), failed=True, error=str(exc)[:400], code=code[:400])
        raise
    failed = not isinstance(response, dict) or bool(response.get("error"))
    code_policy.audit("executed", reason=reason, lines=len(code.splitlines()), failed=failed, code=code[:400])

    if isinstance(response, dict):
        hints = code_policy.code_hints(code)
        # Los scripts internos del gateway (validate_script / run_generated_script) ya los gestiona el gateway.
        saved = {} if (failed or internal) else script_persistence.persist_if_reusable(code, reason, script_name)
        if saved:
            response["script"] = saved
        if hints:
            response["hints"] = hints

    return response


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def get_health_status() -> dict:
    """
    Get QGIS system health, memory usage, and active task count.
    """
    return await qgis_conn.send("get_health_status")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_active_tasks() -> dict:
    """
    List currently running background tasks in QGIS and their progress.
    """
    res = await qgis_conn.send("list_active_tasks")
    tasks = res if isinstance(res, list) else (res or {}).get("tasks", [])
    return {"tasks": tasks, "count": len(tasks)}


# ---------------------------------------------------------------------------
# MCP Resources — live, read-only views of the current QGIS state
# The LLM can read these like files without consuming tool-call budget.
# ---------------------------------------------------------------------------


@mcp.resource(
    "qgis://project",
    name="QGIS Project State",
    mime_type="application/json",
)
async def resource_project() -> str:
    """
    Live static snapshot of the active QGIS project state.

    * Returns layers, paths, IDs, and metadata in read-only mode.
    * Analogous to calling `get_project_context`.
    """
    try:
        data = await qgis_conn.send("get_project_context", {})
        return json.dumps(data, ensure_ascii=False, indent=2)
    except Exception as exc:
        return json.dumps({"error": str(exc)})


@mcp.resource(
    "qgis://selection/{layer_id}",
    name="Selected Features",
    mime_type="application/json",
)
async def resource_selection(layer_id: str) -> str:
    """
    Read active user feature selection on the QGIS canvas.

    * Inject a valid layer ID into `{layer_id}` (obtain from `get_project_context`).
    """
    try:
        data = await qgis_conn.send("get_selection", {"layer_id": layer_id})
        return json.dumps(data, ensure_ascii=False, indent=2)
    except Exception as exc:
        return json.dumps({"error": str(exc)})


# * ------- MCP Tools for Skills — Autonomous skill discovery by the LLM ---------------


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def list_skills() -> dict:
    """
    List all predefined geospatial skills and recipes available recursively.

    * Check this for complex or vague tasks to see if a workflow is already implemented.
    """
    return skills.list_all()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def read_skill(skill_path: str) -> dict:
    """
    Read the exact markdown instruction steps for a specific skill.

    * Requires a `skill_path` (relative path) obtained from `list_skills`.
    * Invoke this BEFORE attempting complex geoprocessing if a matching skill exists.
    """
    return skills.read(skill_path)


# * --------- MCP Prompts — Dynamic loading of workflows from the skills directory -------

skills.register_prompts(mcp)


if __name__ == "__main__":
    mcp.run()
