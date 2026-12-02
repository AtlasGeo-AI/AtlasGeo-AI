# ==============================================================================
# SCRIPT_ID: gee_mcp_server
# DESCRIPTION: Servidor MCP de Google Earth Engine (GEE) con acceso a todo el catalogo. El calculo
#   ocurre en los servidores de Google con codigo del LLM (gee_run_code + helpers `gee.*`); el codigo
#   que el usuario conserva vive en su Code Editor y se reutiliza con `params`; a la laptop solo llega el
#   resultado exportado.
#   Region por bbox o por poligono de un archivo del usuario; vista previa en mapa antes de exportar.
#   Requiere `earthengine-api`, sesion de Google y un ID de proyecto registrado.
# INPUTS: {"bbox|region": "WGS84 o archivo de poligonos", "collection": "id de GEE", "date_start/date_end": "ISO 8601"}
# OUTPUTS: {"dict": "ruta del GeoTIFF, estadisticas, serie de tiempo, teselas de vista previa o codigo"}
# DEPENDENCIES: [earthengine-api, shapely, geopandas]
# EPSG_TARGET: EPSG:4326 (region de entrada y salida salvo `scale`)
# ==============================================================================
"""MCP de Google Earth Engine: procesar en la nube y descargar solo el resultado.

Solo registra las tools; la logica vive en el paquete `engine/` (un modulo por responsabilidad)."""

from __future__ import annotations

import asyncio
import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.op_assets import _delete_asset_impl, _follow_impl, _list_assets_impl, _scripts_remote_impl, _task_status_impl, _upload_asset_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_exports import _download_export_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_preview import _preview_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_run_code import _run_code_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_search import _search_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_timeseries import _timeseries_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_catalog import _catalog_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_export import _export_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_validate import _validate_impl
from atlasgeo_ai.tools import gee_auth, gee_lib, gee_recipes, gee_scripts_repo, gee_tracker
from atlasgeo_ai.tools.gee_recipes import INDICES

mcp = FastMCP("GEE-Server")


def _tools_summary() -> dict[str, Any]:
    """Tools del repositorio de tools (las de AtlasGeo y las que agrego el usuario); sin red, solo las de AtlasGeo."""
    repo = gee_scripts_repo.tools_repo()
    listing: list[str] | None = None
    ee, err = ee_session._get_ee()
    if repo and not err:
        found = gee_scripts_repo.browse(ee, repo.rsplit("/", 1)[1])
        listing = [s["path"] for s in found.get("scripts", [])] if not found.get("error") else None
    return gee_lib.summary(repo, listing)


@mcp.tool()
async def gee_status(workspace: str = "") -> dict[str, Any]:
    """Estado de Google Earth Engine: si esta instalado, si hay sesion de Google, el proyecto y qué
    falta. Llámala primero. Si no esta listo, explica al usuario `next_step` (iniciar sesion con
    Google es una accion suya: boton «Conectar con Google» en la WebUI o `atlasgeo gee login`).
    `ui_context` es el area y el asset del WORKSPACE de tu sesion (el gateway pasa `workspace` solo):
    cada workspace tiene los suyos y no se mezclan.
    """
    return {
        **gee_auth.status(),
        "collections": "Cualquier coleccion del catalogo de GEE o asset propio: buscala con gee_catalog.",
        "indices": sorted(INDICES),
        "recipes": len(gee_recipes.list_recipes()),
        "script_lang": gee_recipes.script_lang(),  # py | js | both: lenguaje en el que se escribe el codigo
        # tools JavaScript del repositorio de tools de AtlasGeo-AI (mascara por sensor, escenas, cobertura y las que
        # agregue el usuario): como importarlas con require
        "lib": await asyncio.to_thread(_tools_summary),
        # lo que el usuario eligio en la WebUI: area dibujada/cargada (`aoi.path` va como `region`,
        # con `aoi.region_filter` como `region_filter`) y asset propio (`asset`, como `collection` o `source`)
        "ui_context": gee_recipes.load_context(workspace),
    }


@mcp.tool()
async def gee_catalog(query: str = "", collection: str = "", kind: str = "", limit: int = 20) -> dict[str, Any]:
    """Catalogo publico de Earth Engine (mas de mil colecciones). Con `query` (palabras en INGLES, p. ej.
    'landsat 7 surface reflectance', 'precipitation daily', 'land cover') lista colecciones: id, titulo, tipo y
    fechas. Con `collection` (un id) devuelve su ficha: bandas con longitud de onda, escala y offset, roles
    espectrales (red, nir, swir... que usan los indices), banda de calidad para la mascara de nubes y la propiedad
    de % de nubes; `cloud_mask_summary` dice que se enmascara y con que metodo (qa o cloudscore). `kind`: image |
    image_collection | table. Usala ANTES de escribir codigo para no adivinar ids ni
    bandas. La primera busqueda arma el indice local (cerca de un minuto); luego es inmediata."""
    return await asyncio.to_thread(_catalog_impl, query, collection, kind, limit)


@mcp.tool()
async def gee_search(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    collection: str = "",
    max_cloud_cover: float | None = 30.0,
    limit: int = 50,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    cloud_scope: str = "auto",
) -> dict[str, Any]:
    """Cuenta y lista las escenas disponibles (fecha y % de nubes) en GEE para un area y un periodo.

    `collection`: id de cualquier coleccion de GEE (p. ej. COPERNICUS/S2_SR_HARMONIZED, LANDSAT/LE07/C02/T1_L2) o
    de un asset tuyo; si no lo sabes, buscalo con gee_catalog. Area: `bbox`
    en lon/lat WGS84, o `region` = ruta de un archivo de poligonos O el ID de una tabla de tu GEE (projects/<proyecto>/assets/<AOI>) (con `region_filter` para elegir uno,
    p. ej. el distrito). `orbit_pass` (radar con orbitProperties_pass): ASCENDING | DESCENDING. `cloud_scope`: 'auto' (por
    defecto) filtra por las nubes de la escena ENTERA y, si asi no queda ninguna, reintenta con las nubes SOBRE tu
    area; 'tile' solo las de la escena; 'aoi' filtra y reporta (`aoi_cloud`) las nubes sobre tu area, util con AOIs
    pequenos, donde la nubosidad de la escena completa descarta imagenes limpias sobre el area. Es una
    consulta ligera (no descarga nada)."""
    return await asyncio.to_thread(
        _search_impl,
        bbox,
        date_start,
        date_end,
        collection,
        max_cloud_cover,
        limit,
        region,
        region_filter,
        orbit_pass,
        cloud_scope,
    )


@mcp.tool()
async def gee_preview(
    source: str = "",
    script_id: str = "",
    variable: str = "EXPORT",
    params: dict[str, Any] | None = None,
    bands: list[str] | None = None,
    vis: dict[str, Any] | None = None,
    scale: float = 0.0,
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
    workspace: str = "",
) -> dict[str, Any]:
    """Vista previa SIN descargar: teselas de mapa (`tile_url`) y estadisticas del area (media, min, max, p2, p98)
    de una imagen de GEE, para que el usuario apruebe el resultado antes de exportarlo con gee_export. Que pintar:
    `source` = id de una imagen (catalogo o asset propio) o `script_id` = receta de fabrica o script del Code Editor
    que deja la imagen en `variable` (por defecto EXPORT; si es un diccionario, 'EXPORT.<clave>'; `params` va al
    script). Area obligatoria (`region`/`bbox`).
    `bands`: 1 banda (con paleta si es un indice) o 3 (RGB); sin `bands`, RGB si la imagen tiene red/green/blue y
    si no la primera banda. `vis` (opcional) = {bands, min, max, palette}; sin min/max se estira entre p2 y p98.
    `scale` en metros para las estadisticas (0 = automatico segun el area)."""
    return await asyncio.to_thread(
        _preview_impl, source, script_id, variable, params, bands, vis, scale, bbox, region, region_filter, workspace,
    )


@mcp.tool()
async def gee_timeseries(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    collection: str = "",
    index: str = "",
    band: str = "",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    limit: int = 500,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
) -> dict[str, Any]:
    """Serie de tiempo del valor medio de un índice (o banda) dentro del área, escena por escena,
    calculada en Google. Devuelve una tabla pequeña (fecha, valor): ideal para tendencias de
    vegetación o agua sin descargar imágenes. Área: `bbox` o `region`/`region_filter` (polígono de
    un archivo). `collection`: id de cualquier coleccion de GEE o asset tuyo (gee_catalog). `index` (ndvi, ndwi,
    mndwi, ndmi, nbr, savi, evi) funciona en cualquier coleccion optica: las bandas se eligen por longitud de onda.
    `band`: una banda de la coleccion (se le aplica la escala del catalogo). Vacíos los dos = NDVI en ópticas.
    La máscara de nubes usa la banda de calidad de la colección. `scale` en metros (0 = 10x la resolución nativa).
    Una fila por fecha: si ese día hay varios tiles se promedian (`scenes` = cuántos).
    `orbit_pass` (radar): ASCENDING | DESCENDING."""
    return await asyncio.to_thread(
        _timeseries_impl,
        bbox,
        date_start,
        date_end,
        collection,
        index,
        band,
        max_cloud_cover,
        mask_clouds,
        scale,
        limit,
        region,
        region_filter,
        orbit_pass,
    )


@mcp.tool()
async def gee_run_code(
    code: str = "",
    lang: str = "",
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
    timeout: float = 600.0,
    workspace: str = "",
    script_id: str = "",
    params: dict[str, Any] | None = None,
    edit: bool = False,
    export_destination: str = "",
    export_format: str = "",
    export_scale: float = 0.0,
    export_crs: str = "",
    export_name: str = "",
    export_drive_folder: str = "",
    export_bucket: str = "",
    export_asset_id: str = "",
    overwrite: bool = False,
    script_name: str = "",
) -> dict[str, Any]:
    """EJECUTA codigo de Earth Engine (el calculo corre en los servidores de Google; no hace falta QGIS). `lang`:
    'py' (earthengine-api) o 'js' (JavaScript del Code Editor, via Node); vacio = la preferencia del usuario (WebUI ->
    GEE -> Codigo): NO la fijes tu salvo que el usuario lo pida. El codigo NO se guarda en local: mientras corre queda
    en un temporal y, si es JavaScript y corre bien, se sube solo (en segundo plano) a `script_name` =
    <repo>/<carpeta>/<nombre> de un repositorio del usuario (la carpeta se crea; sin script_name NO se sube: pregunta
    al usuario donde guardarlo; nunca en el repositorio de tools de AtlasGeo-AI), con AOI y PARAMS de esa corrida para
    que se abra y corra alla; la respuesta trae `saved_script.script_id` para reutilizarlo. JAVASCRIPT SE ESCRIBE
    CON `ee` EXPLICITO, completo como en el Code Editor: ee.ImageCollection(id), filterBounds/filterDate, filtro de
    nubes de la escena, mascara de nubes por pixel (S2: banda SCL o QA60), escala a reflectancia y nombres de banda
    reales; NO uses gee.* en JS (no existe en el Code Editor y ese script no se sube). En JS NO reescribas la mascara
    de nubes, la busqueda de escenas ni el mosaico: importa las tools del repositorio de tools con require (rutas en
    gee_status().lib, agrupadas: preproceso/nubes, escenas/buscar, mosaicos/cobertura y las que agregue el usuario):
    nubes.<sensor> (sentinel2, landsat89, landsat457: preparar(img) = sin nubes, reflectancia y
    bandas blue..swir2), buscar.escenas(sensor, aoi, inicio, fin, max_nubes) (nubes de la escena y, si no queda
    ninguna, sobre el area) y cobertura.mosaico(escenas, sensor, aoi, {scale: PARAMS.scale}) (UNA fecha: la escena con menos nubes sobre el
    area, rellenada solo con tiles del mismo dia con mascara estricta; huecos < 15 % del area quedan con la nube de la
    base, si no sin dato; fechas anteriores solo si el usuario lo pide: {fechas_anteriores: true, max_dias: 5, inicio};
    bandas calidad y fecha por pixel, propiedades fecha_base, cobertura_pct y composicion_pct; reportalas) o
    cobertura.mediana (solo si la fecha no importa). Para otro sensor, usa su banda de calidad a mano. ESTANDAR de todo
    script: el area de influencia se toma de AOI (JS: `var aoi = AOI;`), lo que cambia entre corridas (fechas, % de
    nubes, umbrales) se lee del diccionario PARAMS (Python: PARAMS.get('cloud_max', 30); JS: PARAMS.cloud_max ?? 30),
    la resolucion de los productos tambien (PARAMS.scale en metros: pasala a la lib, {scale: PARAMS.scale}; sin
    export_scale se exporta a PARAMS.scale; preguntala al usuario si no la dio) y el resultado final va en la variable
    EXPORT (un resultado, o un diccionario {nombre: resultado} para varios
    archivos: EXPORT = {'ndvi': ndvi, 'agua': agua}). REUTILIZAR: ANTES de escribir, find_tool_for_task('<la tarea>') responde
    directo: si ya existe un analisis que la resuelve te da su script_id y como ejecutarlo (usalo tal cual); si no, la
    ruta de las tools para importarlas. No listes los repositorios para buscar; empieza el script con un comentario `// <que hace>`, que es su
    descripcion en el cerebro, y al terminar pasa su ruta como script_id a log_execution. Las recetas de fabrica (gee_list_recipes) y los
    scripts de los repositorios del usuario (gee_list_code_editor_scripts) se ejecutan con `script_id` (receta, o
    <repo>/<carpeta>/<nombre> como lo diga el usuario: 'KriptomGis/Analisis/ndvi') sin reenviar el codigo, con
    `params` y `region`/`bbox` nuevos. GUARDAR un script sin correrlo: gee_push_script; mover o borrar:
    gee_move_script / gee_delete_script. CORREGIR un script del Code Editor
    (solo si el PROCESO tiene un error): `script_id` + `code` + edit=true; si corre bien, se sube corregido.
    UN SCRIPT POR ANALISIS: mete la exploracion (n de escenas) al INICIO del mismo script (Python: `n =
    col.size().getInfo()` y `raise` si es 0); para contar escenas SIN codigo usa gee_search. El area del AOI viene en
    la respuesta (`aoi_area_km2`). Variables ya definidas: `ee`, `AOI` (ee.Geometry de `region`/`bbox`, o None),
    `OUTPUT_DIR` (<workspace>/outputs/gee) y `PARAMS`. Python ademas: `result = ...` para devolver un valor; solo se
    permiten imports de ee/math/json/re/datetime/numpy... HELPERS `gee` SOLO EN PYTHON (de AtlasGeo; NO es `ee`;
    para cualquier coleccion del catalogo):
    `gee.collection(id, date_start, date_end, region=AOI, max_cloud=None, mask_clouds=True, cloud_method='auto')`
    devuelve la coleccion filtrada, sin nubes
    y con las bandas de rol red/nir/swir... en reflectancia; `gee.index(img, 'ndvi')`,
    `gee.mask_clouds(img, id, method='auto'|'qa'|'cloudscore', threshold=None)` ('qa' = banda de calidad de la
    coleccion, 'cloudscore' = Cloud Score+ en Sentinel-2; si la coleccion no tiene mascara, `warnings` lo avisa),
    `gee.to_reflectance(img, id)`, `gee.add_roles(img, id)` y `gee.card(id)`. Usalos en vez de escribir a mano
    mascaras, escalas o nombres de banda. JS: `Map`, `print`, `Export.*` y `ui` son adaptados (Map/ui no hacen
    nada). Es la forma de hacer cualquier analisis (compuestos, indices, umbrales, SAR, clases, vectorizado); para
    una serie de un indice o banda basta gee_timeseries. EXPORTAR: deja el resultado en EXPORT y llena
    `export_destination` (auto | local | drive | gcs | asset) con `export_format` (imagen: tif, cog, tif_zip, npy,
    tfrecord; tabla: geojson, csv, kml, kmz, shp, gpkg, tfrecord), `export_scale` (m; vacio = PARAMS.scale; obligatorio en imagenes),
    `export_crs` ('workspace' = su EPSG), `export_name` (con un diccionario sale un archivo por entrada,
    `<export_name>_<clave>`, y la respuesta trae export.files.<clave>) y, segun el destino, `export_drive_folder`,
    `export_bucket` o `export_asset_id`: se exporta al terminar, en Python y en JavaScript (tambien local), sin
    calcular dos veces; un archivo existente solo se reemplaza con overwrite=true y confirmacion del usuario.
    gee_preview(script_id) pinta ese mismo EXPORT. SOLO RESULTADOS: GEE no tiene capas temporales locales, asi que
    TODO el proceso (indices, umbral, mascara, reduceToVectors, areas) va dentro de GEE y exportas UNICAMENTE el
    producto final. No vectorices en QGIS lo que puedes vectorizar aqui."""
    export = {
        "destination": export_destination, "format": export_format, "scale": export_scale, "crs": export_crs,
        "name": export_name, "drive_folder": export_drive_folder, "bucket": export_bucket, "asset_id": export_asset_id,
        "overwrite": overwrite,
    } if str(export_destination or "").strip() else None
    return await asyncio.to_thread(
        _run_code_impl, code, lang, bbox, region, region_filter, timeout, workspace, script_id, params, edit, (),
        export, script_name,
    )


@mcp.tool()
async def gee_export(
    source: str = "",
    name: str = "",
    destination: str = "auto",
    format: str = "",
    scale: float = 0.0,
    crs: str = "",
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
    drive_folder: str = "",
    bucket: str = "",
    asset_id: str = "",
    overwrite: bool = False,
    workspace: str = "",
) -> dict[str, Any]:
    """EXPORTA un dato de Earth Engine tal cual, sin escribir codigo: `source` = id de una imagen o tabla del
    catalogo de GEE o de un asset propio (p. ej. USGS/SRTMGL1_003), recortado al area. Lo que procesa un script NO
    va aqui: se exporta desde gee_run_code con su seccion Exportar (export_destination...). `destination`: auto
    (descarga al workspace si cabe; si no, Drive) | local | drive | gcs (requiere `bucket`) | asset (`asset_id` o el
    nombre, en tu proyecto; nunca sobrescribe). `format` imagen: tif (por defecto), cog, tif_zip (un tif por banda),
    npy, tfrecord. Tabla: geojson (por defecto), csv, kml, kmz, shp, gpkg (solo local), tfrecord. Imagen: `scale` en
    metros y area (`region`/`bbox` o el AOI de la sesion) son obligatorios; `crs` vacio = WGS84, 'workspace' = el
    EPSG del workspace. Local va a <workspace>/outputs/gee/; un archivo existente solo se reemplaza con
    overwrite=true y confirmacion del usuario."""
    return await asyncio.to_thread(
        _export_impl, source, name, destination, format, scale, crs, bbox, region, region_filter, drive_folder,
        bucket, asset_id, overwrite, workspace,
    )


@mcp.tool()
async def gee_list_assets(parent: str = "", limit: int = 200) -> dict[str, Any]:
    """Lista los assets que el usuario tiene en su proyecto/cuenta de Earth Engine (imagenes, colecciones,
    tablas, carpetas). Sin `parent` recorre sus raices (2 niveles); con `parent` (id de una carpeta o
    coleccion) lista solo ese nivel. Los marcados `usable` se pasan tal cual: `collection=<id>` en gee_search y
    gee_timeseries, `source=<id>` en gee_preview y gee_export, o dentro de un script. Solo lee metadatos."""
    return await asyncio.to_thread(_list_assets_impl, parent, limit)


@mcp.tool()
async def gee_upload_asset(path: str, name: str = "", bucket: str = "") -> dict[str, Any]:
    """Sube un archivo del workspace como asset de TU proyecto de Earth Engine. Vectores: .geojson (tal cual),
    .shp, .gpkg, .kml, .csv (con columnas lon/lat) se leen, se pasan a GeoJSON en WGS84 y se suben como tabla.
    Rasters: .tif/.tiff pasan por un bucket de Google Cloud Storage tuyo (`bucket`, obligatorio solo para
    GeoTIFF). `name` = nombre del asset (o `carpeta/nombre`, o el ID completo); vacio = nombre del archivo.
    Nunca sobrescribe. La ingestion corre en Google: devuelve `task_id` (gee_task_status) y el asset aparece en
    gee_list_assets al COMPLETARSE; dile al usuario el task_id, no sondees."""
    return await asyncio.to_thread(_upload_asset_impl, path, name, bucket)


@mcp.tool()
async def gee_list_code_editor_scripts(path: str = "") -> dict[str, Any]:
    """Repositorios del Code Editor de Earth Engine del usuario y los que sigue (`followed`=true: de un colega, solo
    lectura, se nombran users/<u>/<repo>). Sin `path`: los repositorios (`tools`=true marca el de tools de
    AtlasGeo-AI, el resto son analisis). Con `<repo>` o `<repo>/<carpeta>`: sus scripts a cualquier
    profundidad (`ref` de cada uno). Con `<repo>/<carpeta>/<nombre>`: su codigo. El usuario dice que script usar
    ("el ndvi de KriptomGis/Analisis"); si no lo encuentras, lista y preguntale. Solo lectura."""
    return await asyncio.to_thread(_scripts_remote_impl, "browse", path)


@mcp.tool()
async def gee_follow_repo(repo: str, write: bool = False, unfollow: bool = False) -> dict[str, Any]:
    """Registra un repositorio del Code Editor que OTRO usuario (un colega) compartio con el usuario: `repo` =
    users/<u>/<repo> o el enlace accept_repo que le enviaron; `write`=true solo si se lo compartieron con escritura
    (preguntale el modo). Desde ahi AtlasGeo rastrea sus scripts y tools, los ofrece en find_tool_for_task y los usa
    con 'users/<u>/<repo>:<ruta>' (gee_run_code o require); solo guarda en el si es de escritura. unfollow=true lo
    quita y borra sus referencias del cerebro. Hazlo solo si el usuario lo pide."""
    return await asyncio.to_thread(_follow_impl, repo, write, unfollow)


@mcp.tool()
async def gee_push_script(path: str, code: str, overwrite: bool = False, tool: bool = False) -> dict[str, Any]:
    """Guarda UN script JS en `path` = <repo>/<carpeta>/<nombre> de un repositorio del usuario (commit + push; la
    carpeta se crea si no existe; pregunta al usuario donde si no lo dijo). Sigue el estandar (`var aoi = AOI;`,
    PARAMS, EXPORT) para que gee_run_code(script_id=<path>, params=...) lo reutilice. El repositorio de tools de
    AtlasGeo-AI solo admite tools reutilizables: tool=true y path = <repo de tools>/<grupo>/<nombre>; un analisis
    nunca va ahi. No sobrescribe salvo overwrite=true (pide confirmacion al usuario antes)."""
    return await asyncio.to_thread(_scripts_remote_impl, "push", path, code, "", overwrite, tool)


@mcp.tool()
async def gee_move_script(source: str, target: str, overwrite: bool = False, tool: bool = False) -> dict[str, Any]:
    """Mueve o renombra un script (`source` y `target` = <repo>/<carpeta>/<nombre>), tambien a otra carpeta (se crea) o
    a otro repositorio. Cambia el repositorio del usuario: confirma con el el origen y el destino antes. Hacia el
    repositorio de tools solo una tool reutilizable (tool=true, <grupo>/<nombre>)."""
    return await asyncio.to_thread(_scripts_remote_impl, "move", source, "", target, overwrite, tool)


@mcp.tool()
async def gee_delete_script(path: str) -> dict[str, Any]:
    """Borra UN script (`path` = <repo>/<carpeta>/<nombre>) del repositorio del usuario; queda en el historial git.
    Pide confirmacion al usuario con la ruta exacta antes de llamarla."""
    return await asyncio.to_thread(_scripts_remote_impl, "delete", path)


@mcp.tool()
async def gee_delete_asset(asset_id: str) -> dict[str, Any]:
    """Borra UN asset de tu proyecto de Earth Engine (tabla, imagen o coleccion; nunca carpetas). Es
    irreversible: pide confirmacion al usuario con el ID exacto antes de llamarla."""
    return await asyncio.to_thread(_delete_asset_impl, asset_id)


@mcp.tool()
async def gee_list_recipes(name: str = "", query: str = "") -> dict[str, Any]:
    """Recetas de FABRICA de GEE para reutilizar sin programar (gee_index_composite, gee_rgb_composite,
    gee_water_mask, gee_annual_series: compuestos de indice o RGB, agua y series anuales para cualquier coleccion
    optica). `query` filtra por nombre o descripcion. Con `name` devuelve su codigo y sus `params` (nombre, tipo,
    valor por defecto). Para usarla no reenvies el codigo: gee_run_code(script_id=<name>, params={...}, region=...) o
    gee_preview(script_id=<name>, ...). No se editan. Los scripts del usuario estan en su Code Editor
    (gee_list_code_editor_scripts).
    """
    if name:
        try:
            return gee_recipes.load_recipe(name)
        except ValueError as exc:
            return {"error": str(exc)}
    return {"recipes": gee_recipes.list_recipes(query), "tools_repo": gee_scripts_repo.tools_repo()}


@mcp.tool()
async def gee_task_status(task_id: str = "") -> dict[str, Any]:
    """Estado de una exportación iniciada con gee_export o gee.export (Drive, Cloud Storage o asset):
    READY, RUNNING, COMPLETED o FAILED. Sin `task_id` lista las últimas tareas del proyecto. El usuario ya ve
    el estado en la WebUI (GEE > Exportaciones): consúltala solo si te lo pide o para diagnosticar un fallo."""
    return await asyncio.to_thread(_task_status_impl, task_id)


@mcp.tool()
async def gee_validate_output(
    path: str,
    bbox: list[float] | None = None,
    region: str = "",
    region_filter: str = "",
) -> dict[str, Any]:
    """Comprueba un resultado descargado (el `output_path` de gee_export o gee_download_export). VECTOR (.geojson,
    .gpkg, .zip de shapefile, .kml, .csv de GEE): elementos, CRS, geometrias invalidas o vacias y, con AOI, el % fuera
    de el. GEOTIFF: CRS, tamano de pixel,
    tipo de dato, nodata, estadisticas por banda y, si pasas el AOI (`region`/`bbox`), el % de pixeles con dato
    dentro del AOI y fuera de el (debe ser ~0 si esta recortado), mas una lista `issues` con lo que esta mal
    (sin recorte, huecos, ceros falsos, CRS sin EPSG). Solo lectura; el archivo debe estar en un workspace."""
    return await asyncio.to_thread(_validate_impl, path, bbox, region, region_filter)


@mcp.tool()
async def gee_download_export(
    task_id: str = "", name: str = "", output_dir: str = "", workspace: str = ""
) -> dict[str, Any]:
    """Baja a tu workspace (`<workspace>/outputs/gee/`) los archivos de una exportacion a Drive ya COMPLETED (de
    gee_export o gee.export, en cualquier formato: GeoTIFF y sus teselas, CSV, GeoJSON, KML/KMZ, las piezas de un
    shapefile, TFRecord): pasa su `task_id` (o `name` = descripcion de la tarea). Usa la
    misma sesion de Google que Earth Engine. Sirve cuando el resultado no cabe en la descarga directa (48 MiB) o
    cuando quieres tener en local lo que exportaste a Drive. Luego valida con gee_validate_output."""
    return await asyncio.to_thread(_download_export_impl, task_id, name, output_dir, workspace)


def _preload_native() -> None:
    """Importa en el hilo principal las librerias con extensiones C (numpy/shapely/geopandas/ee).

    Con transporte stdio, importarlas por primera vez desde el hilo de `asyncio.to_thread` (lo que hacia
    `load_region` al recibir un `region=`) dejaba la carga de la DLL colgada para siempre: las tools con
    `region` no respondian nunca aunque `gee_status` si. Importadas aqui, las herramientas solo reutilizan el modulo.
    """
    for mod in (
        "numpy",
        "shapely.geometry",
        "shapely.ops",
        "pandas",
        "pyproj",
        "pyogrio",
        "pyogrio.raw",
        "geopandas",
        "ee",
    ):
        try:
            __import__(mod)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - opcional: sin ellas la herramienta devuelve su error normal
            log.warning(f"[gee] no se pudo precargar {mod}: {exc}")
    try:
        __import__("fiona")  # motor alternativo de geopandas (si esta instalado)
    except Exception:  # noqa: BLE001
        pass
    # `gpd.read_file` importa perezoso sus drivers: una lectura de prueba aqui evita que ocurra por
    # primera vez dentro de asyncio.to_thread (mismo cuelgue de DLL).
    try:
        import json as _json
        import tempfile

        import geopandas as gpd

        with tempfile.TemporaryDirectory() as tmp:
            probe = os.path.join(tmp, "probe.geojson")
            with open(probe, "w", encoding="utf-8") as fh:
                _json.dump(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {},
                                "geometry": {"type": "Point", "coordinates": [0, 0]},
                            }
                        ],
                    },
                    fh,
                )
            gpd.read_file(probe)
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[gee] no se pudo precargar la lectura de vectores: {exc}")


if __name__ == "__main__":
    _preload_native()
    # El cerebro se entera solo de lo que se sube al Code Editor (a mano o de un colega): un pedido por repositorio.
    gee_tracker.start_background(ee_session._get_ee)
    mcp.run()
