# ==============================================================================
# SCRIPT_ID: metashape_mcp_server
# DESCRIPTION: Servidor MCP de Agisoft Metashape (fotogrametria). Trabaja en TU ventana de Metashape si tiene
#   AtlasGeo Bridge (script de arranque, como el add-in de ArcGIS Pro y la extension de ENVI) o en un
#   Metashape invisible (headless). Expone proyectos, etapas del pipeline como jobs, GCP y calidad,
#   multiespectral y TODA la API (catalogo por introspeccion + llamada generica + codigo libre).
#   La logica vive en core/ (instalacion, catalogo), session/ (puente, headless, jobs), ops/ (cada tool)
#   y atlasgeo_metashape/ (codigo que corre dentro de Metashape, Python 3.9).
# INPUTS: {"project": "str ruta .psx", "chunk": "str|int etiqueta o indice", "target": "auto|live|headless"}
# OUTPUTS: {"dict": "resultado de la operacion o job_id con progreso y productos"}
# DEPENDENCIES: [Agisoft Metashape Pro 1.8+/2.x]
# EPSG_TARGET: dynamic (crs_epsg de cada operacion o el CRS del chunk)
# ==============================================================================
"""Servidor MCP de Metashape.

`target` en las tools: `auto` (tu ventana si esta conectada, si no headless), `live` (tu ventana; si no hay
ninguna abierta, AtlasGeo abre Metashape) o `headless` (invisible, no toca tu ventana). En headless hace falta
`project` (.psx); en tu ventana se usa el proyecto abierto. Las operaciones que modifican un proyecto lo guardan
al terminar si ya tiene ruta. Nunca se tocan las fotos ni se sobrescriben productos sin `overwrite=true`.
"""

from __future__ import annotations

import asyncio
from typing import Any

from mcp.types import ToolAnnotations

from atlasgeo_ai.builtin_mcps.metashape.ops import api, gcp, processing, setup
from atlasgeo_ai.builtin_mcps.metashape.ops import workflow as workflow_ops
from atlasgeo_ai.builtin_mcps.metashape.ops import multispectral as multispectral_ops
from atlasgeo_ai.builtin_mcps.metashape.ops import project as project_ops
from atlasgeo_ai.builtin_mcps.metashape.ops import tools as tools_ops
from atlasgeo_ai.builtin_mcps.metashape.session import jobs
from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP

mcp = AtlasGeoFastMCP("metashape", "Metashape-Server")
READ = ToolAnnotations(readOnlyHint=True)


# ---- instalacion y sesion ---------------------------------------------------------------------------------
@mcp.tool(annotations=READ)
async def metashape_check() -> dict[str, Any]:
    """Comprueba Metashape: ejecutable, version, licencia, GPUs, si AtlasGeo Bridge esta instalado y la sesion
    (`conectado` = tu ventana, `lanzado` = abierta por AtlasGeo, `ninguno`). Ejecutala primero."""
    return await asyncio.to_thread(setup.check_impl)


@mcp.tool()
async def metashape_open_session() -> dict[str, Any]:
    """Deja lista la ventana de Metashape: usa la tuya si tiene AtlasGeo Bridge; si no hay ninguna abierta, abre
    una (~20 s). Llamarla de nuevo no abre otra."""
    return await asyncio.to_thread(setup.open_session_impl)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def metashape_close_session() -> dict[str, Any]:
    """Cierra el Metashape que abrio AtlasGeo (se pierde lo no guardado). Tu propia ventana NUNCA se cierra.
    Usala solo si el usuario lo pide."""
    return await asyncio.to_thread(setup.close_session_impl)


@mcp.tool(annotations=READ)
async def list_photos(photos_dir: str) -> dict[str, Any]:
    """Cuenta y resume las fotos de una carpeta (formatos, tamaño total) antes de procesarlas."""
    return await asyncio.to_thread(setup.list_photos_impl, photos_dir)


# ---- proyectos ---------------------------------------------------------------------------------------------
@mcp.tool(annotations=READ)
async def metashape_project_info(project: str | None = None, chunk: str | int | None = None, detail: bool = False,
                                 target: str = "auto") -> dict[str, Any]:
    """Resumen de un proyecto: chunks, camaras (alineadas), puntos de enlace, marcadores, CRS y productos
    (nube, malla, DEM, ortomosaico con resolucion). `detail=true` agrega sensores, bandas (nombres B1..Bn para
    formulas), marcadores y transformacion raster. Sin `project` usa el abierto en tu ventana."""
    return await asyncio.to_thread(project_ops.info_impl, project, chunk, detail, target)


@mcp.tool()
async def metashape_open_project(path: str, read_only: bool = False) -> dict[str, Any]:
    """Abre un proyecto .psx en TU ventana de Metashape (o en una que abre AtlasGeo). Falla si tu proyecto
    abierto tiene cambios sin guardar (no se descartan)."""
    return await asyncio.to_thread(project_ops.open_impl, path, read_only)


@mcp.tool()
async def metashape_create_project(path: str, chunk_label: str | None = None, crs_epsg: int | None = None,
                                   overwrite: bool = False, target: str = "auto") -> dict[str, Any]:
    """Crea un proyecto .psx vacio con un chunk (CRS opcional, p. ej. 32718). No sobrescribe sin overwrite.
    Metashape cambia el CRS del chunk al del EXIF al cargar fotos; add_photos lo restaura (y convierte)."""
    return await asyncio.to_thread(project_ops.create_impl, path, chunk_label, crs_epsg, overwrite, target)


@mcp.tool()
async def metashape_import_raster(path: str, project: str | None = None, raster_type: str = "orthomosaic",
                                  crs_epsg: int | None = None, new_chunk: bool = False,
                                  chunk_label: str | None = None, chunk: str | int | None = None,
                                  options: dict[str, Any] | None = None, target: str = "auto",
                                  timeout: float = 1800.0) -> dict[str, Any]:
    """Importa un GeoTIFF existente como `orthomosaic` o `dem` en el proyecto (chunk nuevo con
    `new_chunk=true`). El proyecto debe estar guardado (.psx). `options`: argumentos extra de importRaster."""
    return await asyncio.to_thread(project_ops.import_raster_impl, project, path, raster_type, crs_epsg, new_chunk,
                                   chunk_label, chunk, options, target, timeout)


# ---- procesamiento (jobs) ----------------------------------------------------------------------------------
@mcp.tool()
async def metashape_run_stage(stage: str, project: str | None = None, chunk: str | int | None = None,
                              quality: str = "medium", photos_dir: str | None = None, multispectral: bool = False,
                              crs_epsg: int | None = None, product: str | None = None, path: str | None = None,
                              overwrite: bool = False, options: dict[str, Any] | None = None,
                              target: str = "auto", calibracion_fija: bool = False, geoide: str | None = None,
                              altura_fotos: str = "auto") -> dict[str, Any]:
    """Ejecuta UNA etapa sobre un proyecto como job (devuelve job_id; usa get_job_status).

    stage: add_photos (photos_dir, multispectral, crs_epsg) | align (calibracion_fija) | optimize | depth_maps |
    point_cloud |
    mesh | texture | tiled_model | dem | orthomosaic | classify_ground | export (product = dem | orthomosaic |
    point_cloud | model | tiled_model | report | reference, path). quality: low|medium|high|ultra.
    `options`: argumentos extra de la llamada de Metashape (enums por nombre, p. ej.
    {"filter_mode": "AggressiveFiltering"}, {"keypoint_limit": 60000}); ver get_metashape_api_details.
    `calibracion_fija=true` (align): fija la calibracion del EXIF; usala en vuelos solo nadir con poco relieve,
    donde la autocalibracion hace derivar la focal (si ya estaba alineado, realinea).
    CRS (add_photos): el GPS del EXIF es WGS84 geografico y Metashape pone ese CRS al chunk. Prioridad: `crs_epsg`
    > el CRS proyectado que ya tenia el chunk (p. ej. uno compuesto puesto a mano) > la zona UTM del workspace;
    siempre convirtiendo las posiciones de las camaras, para que el DEM y el ortomosaico salgan en metros.
    `geoide` (EGM2008 | EGM96) da cotas sobre el nivel del mar: chunk 'EPSG::<utm>+<vertical>' en cualquier zona.
    `altura_fotos`: elipsoidal | nivel_mar | auto. En 'auto' el geoide solo se aplica si Metashape ya reconocio el
    tipo de altura de las fotos; si no, queda solo UTM y avisa (aplicarlo a una altura que ya era sobre el nivel del
    mar la hunde ~20-40 m). Pregunta al usuario el tipo de altura de su dron si no lo sabes."""
    params = {"quality": quality, "photos_dir": photos_dir, "multispectral": multispectral, "crs_epsg": crs_epsg,
              "product": product, "path": path, "overwrite": overwrite, "options": options,
              "calibracion_fija": calibracion_fija or None, "geoide": geoide, "altura_fotos": altura_fotos}
    return await asyncio.to_thread(processing.run_stage_impl, project, stage, chunk, params, target)


@mcp.tool()
async def process_photos(photos_dir: str, output_dir: str, name: str = "proyecto", quality: str = "medium",
                         products: list[str] | None = None, crs_epsg: int | None = None, overwrite: bool = False,
                         multispectral: bool = False, use_sun_sensor: bool = False,
                         target: str = "headless", calibracion_fija: bool = False, geoide: str | None = None,
                         altura_fotos: str = "auto") -> dict[str, Any]:
    """Pipeline completo en segundo plano: fotos -> proyecto nuevo -> alinear -> nube densa -> DEM -> ortomosaico ->
    exportar. Devuelve job_id (usa get_job_status). `products`: dem, orthomosaic, point_cloud, report (default
    todos). `multispectral=true` agrupa las bandas por captura y calibra la reflectancia con paneles (y sensor de
    sol con use_sun_sensor). `calibracion_fija=true`: calibracion del EXIF fija (vuelos solo nadir con poco
    relieve: evita que la focal derive). Sin `crs_epsg` usa la zona UTM del workspace (el GPS del EXIF es WGS84
    geografico). `geoide` y `altura_fotos`: como en metashape_run_stage(add_photos). Por defecto headless;
    `target='live'` lo hace en tu ventana. Las fotos nunca se modifican; la salida va a `output_dir`."""
    return await asyncio.to_thread(processing.process_photos_impl, photos_dir, output_dir, name, quality, products,
                                   crs_epsg, overwrite, multispectral, use_sun_sensor, target, calibracion_fija,
                                   geoide, altura_fotos)


@mcp.tool()
async def metashape_run_workflow(workflow: str, project: str | None = None, chunk: str | int | None = None,
                                 desde_paso: int = 1, target: str = "auto", solo_validar: bool = False,
                                 forzar: bool = False, reporte: bool = True,
                                 calibracion_fija: bool = False) -> dict[str, Any]:
    """Ejecuta un workflow del usuario (Batch Process de Metashape: alias de workflow_list o ruta al .xml) TAL CUAL,
    como job fase por fase (get_job_status muestra cada paso). Antes lo valida contra lo que ya tiene el proyecto
    (orden y dependencias); si un paso fallaria no lo lanza (forzar=true para insistir). `solo_validar=true` solo
    revisa. Tras un error, corrige y retoma con `desde_paso` = el paso fallido. Al terminar deja junto al .psx el
    reporte PDF de Metashape y el resumen de AtlasGeo (reporte=false para omitirlos). Si AlignPhotos hace derivar la
    focal mas de 25 % del EXIF (bloque degenerado, DEM aplastado) el paso falla: retoma con `calibracion_fija=true`
    (fija la calibracion del EXIF antes de alinear; no cambia los parametros de la receta)."""
    return await asyncio.to_thread(workflow_ops.run_impl, workflow, project, chunk, desde_paso, target, solo_validar,
                                   forzar, reporte, calibracion_fija)


@mcp.tool(annotations=READ)
async def get_job_status(job_id: str) -> dict[str, Any]:
    """Estado de un job: state (running|done|error|cancelled|stalled), etapa, % y, al terminar, el resultado
    (rutas de productos generados)."""
    return await asyncio.to_thread(jobs.status, job_id)


@mcp.tool(annotations=READ)
async def list_jobs() -> list[dict[str, Any]]:
    """Lista los jobs de Metashape conocidos con su estado actual."""
    return await asyncio.to_thread(jobs.list_all)


@mcp.tool()
async def cancel_job(job_id: str) -> dict[str, Any]:
    """Cancela un job en curso (headless: termina su proceso; en tu ventana: se detiene en el siguiente avance)."""
    return await asyncio.to_thread(jobs.cancel, job_id)


# ---- GCP y calidad -----------------------------------------------------------------------------------------
@mcp.tool()
async def metashape_import_markers(path: str, project: str | None = None, chunk: str | int | None = None,
                                   columns: str = "nxyz", delimiter: str = ",", skip_rows: int = 0,
                                   crs_epsg: int | None = None, accuracy_m: float | None = None,
                                   accuracy_z_m: float | None = None, check_points: list[str] | None = None,
                                   target: str = "auto", timeout: float = 600.0) -> dict[str, Any]:
    """Importa puntos de control (GCP) desde CSV/TXT como marcadores. `columns` en notacion de Metashape
    (n=etiqueta, x/y/z=coordenadas). `check_points`: etiquetas que quedan como puntos de CHEQUEO (fuera del
    ajuste, miden la exactitud real). Luego hay que ubicarlos en las fotos y optimizar (stage='optimize')."""
    params = {"columns": columns, "delimiter": delimiter, "skip_rows": skip_rows, "crs_epsg": crs_epsg,
              "accuracy_m": accuracy_m, "accuracy_z_m": accuracy_z_m, "check_points": check_points}
    return await asyncio.to_thread(gcp.import_markers_impl, project, path, chunk, params, target, timeout)


@mcp.tool()
async def metashape_detect_markers(project: str | None = None, chunk: str | int | None = None,
                                   target_type: str = "CircularTarget12bit", tolerance: int = 50,
                                   options: dict[str, Any] | None = None, target: str = "auto") -> dict[str, Any]:
    """Detecta dianas codificadas en las fotos y crea marcadores (job). target_type: CircularTarget12bit,
    CircularTarget14bit, CircularTarget16bit, CircularTarget20bit, CrossTarget, AprilTag36h11..."""
    return await asyncio.to_thread(gcp.detect_markers_impl, project, chunk, target_type, tolerance, options, target)


@mcp.tool(annotations=READ)
async def metashape_quality(project: str | None = None, chunk: str | int | None = None,
                            target: str = "auto") -> dict[str, Any]:
    """Metricas de calidad: % de camaras alineadas, puntos de enlace, error de reproyeccion (px), incertidumbre,
    RMSE X/Y/Z de puntos de control y de CHEQUEO por marcador, error de posiciones de camara y resolucion de
    DEM/ortomosaico. Para juzgar si el resultado cumple la exactitud pedida."""
    return await asyncio.to_thread(gcp.quality_impl, project, chunk, target)


# ---- multiespectral ----------------------------------------------------------------------------------------
@mcp.tool()
async def metashape_calibrate_reflectance(project: str | None = None, chunk: str | int | None = None,
                                          use_panels: bool = True, use_sun_sensor: bool = False,
                                          locate_panels: bool = True, target: str = "auto") -> dict[str, Any]:
    """Calibra la reflectancia de un proyecto multiespectral (job): ubica los paneles por su QR y/o usa el sensor
    de irradiancia (sol) y normaliza los valores a reflectancia (float). Antes de construir el ortomosaico."""
    return await asyncio.to_thread(multispectral_ops.calibrate_impl, project, chunk, use_panels, use_sun_sensor,
                                   locate_panels, target)


@mcp.tool()
async def metashape_export_index(formula: str | list[str], path: str, project: str | None = None,
                                 chunk: str | int | None = None, overwrite: bool = False,
                                 options: dict[str, Any] | None = None, target: str = "auto") -> dict[str, Any]:
    """Exporta un indice de bandas del ortomosaico a GeoTIFF (job), p. ej. NDVI '(B5-B3)/(B5+B3)'. Las bandas se
    llaman B1..Bn (ver metashape_project_info detail=true). No cambia lo que ves en tu ventana."""
    return await asyncio.to_thread(multispectral_ops.export_index_impl, project, chunk, formula, path, overwrite,
                                   options, target)


@mcp.tool()
async def metashape_export_bands(path: str, project: str | None = None, chunk: str | int | None = None,
                                 overwrite: bool = False, save_alpha: bool = False,
                                 options: dict[str, Any] | None = None, target: str = "auto") -> dict[str, Any]:
    """Exporta el ortomosaico con todas sus bandas a GeoTIFF (job; reflectancia si se calibro)."""
    return await asyncio.to_thread(multispectral_ops.export_bands_impl, project, chunk, path, overwrite, save_alpha,
                                   options, target)


# ---- toda la API -------------------------------------------------------------------------------------------
@mcp.tool(annotations=READ)
async def search_metashape_api(query: str, limit: int = 15, kind: str | None = None) -> dict[str, Any]:
    """Busca en la API de Metashape instalada (clases, metodos, propiedades, enums) por nombre o descripcion
    (en ingles funciona mejor: 'orthomosaic', 'reflectance', 'export point cloud', 'gradual selection').
    La primera vez genera el catalogo (~10 s). Equivale a search_geoprocessing_tools de QGIS."""
    return await asyncio.to_thread(api.search_impl, query, limit, kind)


@mcp.tool(annotations=READ)
async def get_metashape_api_details(name: str) -> dict[str, Any]:
    """Firma, argumentos (tipo y descripcion) y retorno de un miembro de la API (p. ej. 'Chunk.buildDem',
    'Chunk.raster_transform', 'DataSource'). Llamala antes de call_metashape_method."""
    return await asyncio.to_thread(api.details_impl, name)


@mcp.tool()
async def call_metashape_method(method: str, object_path: str = "chunk", args: list[Any] | None = None,
                                kwargs: dict[str, Any] | None = None, value: Any = None, set_property: bool = False,
                                project: str | None = None, chunk: str | int | None = None, target: str = "auto",
                                as_job: bool = False, timeout: float = 900.0) -> dict[str, Any]:
    """Llama CUALQUIER metodo de la API sobre un objeto, o lee/escribe una propiedad (`set_property=true` +
    `value`). `object_path`: chunk | document | app | chunk.sensors[0] | chunk.point_cloud | chunk.markers[2]...
    Enums por nombre ("ElevationData", "Metashape.ReferenceFormatCSV"); CRS como {"epsg": 32718}.
    Ej.: method='buildContours', kwargs={"interval": 1}. `as_job=true` para llamadas largas.
    Antes busca si hay una tool especifica (metashape_run_stage, metashape_quality...)."""
    return await asyncio.to_thread(api.call_impl, object_path, method, args, kwargs, value, set_property, project,
                                   chunk, target, as_job, timeout)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
async def run_metashape_code(code: str, project: str | None = None, chunk: str | int | None = None,
                             target: str = "auto", timeout: float = 900.0) -> dict[str, Any]:
    """ULTIMO RECURSO: antes usa las tools especificas y call_metashape_method. Ejecuta Python dentro de
    Metashape con `Metashape`, `doc`, `chunk`, `progress(pct)` disponibles; `print` se captura y la variable
    `result` se devuelve. Al terminar guarda el proyecto si tiene ruta. No sobrescribas datos originales (escribe en una carpeta de salida)."""
    return await asyncio.to_thread(api.run_code_impl, code, project, chunk, target, timeout)


# ---- tools reutilizables de AtlasGeo-AI (menu AtlasGeo-AI > Tools) -----------------------------------------
@mcp.tool(annotations=READ)
async def atlasgeo_tool_template_metashape() -> dict[str, Any]:
    """Plantilla comentada de una tool de AtlasGeo-AI para Metashape (una clase con `parameters` y
    `execute(self, ctx, params)`). Usala para convertir un proceso que se va a repetir en tool: escribela con esta
    estructura y guardala con validate_script(server='metashape', save=true, test_parameters=...)."""
    return {"template": tools_ops.template(),
            "save_with": "validate_script(server='metashape', script_id=<nombre de la clase>, script=<codigo>, "
                         "save=true, test_parameters={..., 'project': <.psx>, 'chunk': <chunk>})",
            "run_with": tools_ops.run_with("<nombre>")}


@mcp.tool()
async def save_atlasgeo_tool_metashape(code: str, tool_name: str, test_parameters: dict[str, Any] | None = None,
                                       overwrite: bool = False, reason: str = "") -> dict[str, Any]:
    """INTERNA del gateway: la llama validate_script(server='metashape', save=true). Valida la tool en Metashape sin
    ventana (proyecto en solo lectura) y la instala en el menu AtlasGeo-AI > Tools. Llamada directa: se rechaza."""
    from atlasgeo_ai.tools import internal_call

    if internal_call.check(code, reason) != internal_call.SIGNED:
        return {"saved": False, "error": "Usa validate_script(server='metashape', save=true, test_parameters=...): el "
                                         "gateway revisa el codigo antes de guardarlo como tool."}
    return await asyncio.to_thread(tools_ops.save_impl, tool_name, code, dict(test_parameters or {}), bool(overwrite))


@mcp.tool()
async def run_metashape_tool(tool: str, params: dict[str, Any] | None = None, project: str | None = None,
                             chunk: str | int | None = None, target: str = "auto",
                             timeout: float = 1800.0) -> dict[str, Any]:
    """Ejecuta una tool guardada de AtlasGeo-AI (las muestra list_generated_scripts / find_tool_for_task) con sus
    `params`. En tu ventana si esta conectada (sobre el proyecto abierto); si no, sin ventana con `project` (.psx).
    Guarda el proyecto al terminar si tiene ruta."""
    return await asyncio.to_thread(tools_ops.run_impl, tool, dict(params or {}), project, chunk, target, timeout)


if __name__ == "__main__":
    mcp.run(transport="stdio")
