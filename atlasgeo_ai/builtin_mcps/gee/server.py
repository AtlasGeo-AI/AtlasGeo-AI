# ==============================================================================
# SCRIPT_ID: gee_mcp_server
# DESCRIPTION: Servidor MCP de Google Earth Engine (GEE). El calculo (composites sin nubes,
#   indices, series de tiempo) ocurre en los servidores de Google; a la laptop solo llega
#   el resultado (un GeoTIFF recortado o una tabla). Region por bbox o por poligono de un
#   archivo del usuario; vista previa en mapa antes de descargar; cada analisis se guarda
#   como receta reutilizable con su codigo (JavaScript del Code Editor y Python).
#   Requiere `earthengine-api`, sesion de Google y un ID de proyecto registrado.
# INPUTS: {"bbox|region": "WGS84 o archivo de poligonos", "sensor": "str", "date_start/date_end": "ISO 8601"}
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

from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.op_assets import _delete_asset_impl, _list_assets_impl, _scripts_remote_impl, _task_status_impl, _upload_asset_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_composite import _composite_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_exports import _download_export_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_preview import _preview_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_run_code import _run_code_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_script import _script_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_search import _search_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_timeseries import _timeseries_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_catalog import _catalog_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_export import _export_impl
from atlasgeo_ai.builtin_mcps.gee.engine.op_validate import _validate_impl
from atlasgeo_ai.tools import gee_auth, gee_recipes
from atlasgeo_ai.tools.gee_recipes import INDICES

mcp = FastMCP("GEE-Server")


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
        "script_lang": gee_recipes.script_lang(),  # py | js | both: lo que el usuario quiere conservar
        # lo que el usuario eligio en la WebUI: area dibujada/cargada (`aoi.path` va como `region`,
        # con `aoi.region_filter` como `region_filter`) y asset propio (`asset`, como `sensor=asset:<id>`)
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
async def gee_composite(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    output_path: str = "",
    to_drive: bool = False,
    drive_folder: str = "",
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
    workspace: str = "",
    crs: str = "",
    as_uint8: bool = False,
) -> dict[str, Any]:
    """Compone en los servidores de Google un mosaico sin nubes del periodo (mediana por defecto) y
    descarga solo el recorte como GeoTIFF. La laptop no procesa escenas.

    Para UNA sola imagen: `scene_ids` = los `id` de gee_search (p. ej. un tile concreto) o `best_scene=true`
    (la de menos nubes del periodo). Si esa escena no cubre todo el AOI, se suman AUTOMATICAMENTE los tiles de la
    misma fecha que lo completan (la respuesta trae `coverage`: cubierto, tiles agregados y, si falta area,
    `warning`). Sin `output_path`, el GeoTIFF se guarda en `<workspace>/outputs/gee/` (el de tu sesion; el gateway
    pasa `workspace` solo); la respuesta trae `workspace` y `output_path`.

    Area: `bbox` (lon/lat WGS84) o `region` = archivo de poligonos (.geojson/.shp/.gpkg/.kml/.zip) y
    `region_filter` = texto para quedarte con un poligono (p. ej. el nombre del distrito). Si el usuario tiene un
    AOI, pasa SIEMPRE `region` (no `bbox`): GEE recorta cada escena al AOI antes de procesar y el GeoTIFF ya sale
    recortado (fuera del poligono y bajo nubes es nodata, no 0), asi que NO lo recortes de nuevo en QGIS/ENVI.
    `sensor`: sentinel2 | landsat8 | landsat9 | modis-vi | sentinel1 | asset:<id de tu asset>. `index`: ndvi, ndwi,
    mndwi, ndmi, nbr, savi, evi (opticos); vacío = `bands`. `scale` en metros (0 = nativa). `crs`: vacio = WGS84;
    'workspace' = el EPSG UTM del workspace (para medir areas/distancias); o 'EPSG:32718'. `as_uint8=true`: RGB
    de reflectancia en 8 bits (1-255, 0 = nodata; 4 veces menos peso que float32, listo para ver). Descarga
    directa: limite de Google 48 MiB; si no cabe, te dice que `scale` usar, o `to_drive=true` exporta a tu Google
    Drive sin ese limite (gee_task_status y luego gee_download_export la baja al workspace). De cada ejecucion se
    guarda solo su codigo (gee_list_recipes). Para ver el resultado en un mapa ANTES de descargar usa
    `gee_preview`; para comprobar el GeoTIFF generado, `gee_validate_output`. `orbit_pass` (solo sentinel1):
    ASCENDING | DESCENDING.
    """
    return await asyncio.to_thread(
        _composite_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        output_path,
        to_drive,
        drive_folder,
        region,
        region_filter,
        orbit_pass,
        scene_ids,
        best_scene,
        workspace,
        crs,
        as_uint8,
    )


@mcp.tool()
async def gee_preview(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    """Vista previa SIN descargar: el resultado se ve como capa de mapa (teselas de Google) en la
    pestaña «Google Earth Engine» de la WebUI, con estadísticas del área y el código equivalente.
    Devuelve `tile_url`, `stats` (media/mín/máx), `js` (Code Editor) y `python`, y guarda la receta.
    Úsala antes de `gee_composite`: el usuario aprueba el resultado y luego se descarga. `index` vacío = NDVI
    en sensores ópticos (y la primera banda en radar/MODIS). `orbit_pass` (solo sentinel1): ASCENDING | DESCENDING.
    """
    return await asyncio.to_thread(
        _preview_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        orbit_pass,
        scene_ids,
        best_scene,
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
async def gee_script(
    bbox: list[float] | None = None,
    date_start: str = "",
    date_end: str = "",
    sensor: str = "sentinel2",
    index: str = "",
    bands: list[str] | None = None,
    reducer: str = "median",
    max_cloud_cover: float | None = 30.0,
    mask_clouds: bool = True,
    scale: float = 0.0,
    region: str = "",
    region_filter: str = "",
    lang: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    """Devuelve el código equivalente del análisis y lo guarda (una sola vez, indexado). `lang`: 'py'
    (Python con earthengine-api), 'js' (Code Editor de GEE) o 'both'; vacío = la preferencia del usuario
    (WebUI → GEE → Código). `scene_ids` / `best_scene`: el código usa solo esas escenas (igual que en
    gee_composite) en vez del periodo completo. No ejecuta nada en Google."""
    return await asyncio.to_thread(
        _script_impl,
        bbox,
        date_start,
        date_end,
        sensor,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        lang,
        orbit_pass,
        scene_ids,
        best_scene,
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
    save: bool = True,
) -> dict[str, Any]:
    """EJECUTA tu propio codigo de Earth Engine (el calculo corre en los servidores de Google; no hace
    falta QGIS). `lang`: 'py' (earthengine-api) o 'js' (JavaScript del Code Editor, via Node); vacio = la
    preferencia del usuario (WebUI → GEE → Código): NO la fijes tu salvo que el usuario lo pida. El codigo se
    guarda solo en el editor de AtlasGeo ANTES de ejecutarse (ver `saved_script`). UN SCRIPT POR ANALISIS: mete la exploracion (tamano del AOI, n de escenas) al INICIO del
    mismo script (en Python: `n = col.size().getInfo()` y `raise` si es 0, al inicio, NO en una llamada
    aparte) y verifica el formato de salida antes de calcular. Para saber cuantas escenas hay SIN escribir codigo
    usa gee_search (no deja archivos). El area del AOI ya viene en la respuesta (`aoi_area_km2`). REUTILIZAR: si el codigo ya existe (list_generated_scripts, ids `gee_run_*`), pasa
    `script_id` en vez de `code` (JS o Python, sin reenviar el codigo). Lo que cambia entre corridas (area via
    `region`/`bbox`, fechas, % de nubes, umbrales, bandas) NO se reescribe: pasalo en `params` ({"date_start":
    "2025-01-01", "cloud_max": 20}); el codigo lo lee de `PARAMS` (Python: PARAMS.get('cloud_max', 30); JS:
    PARAMS.cloud_max ?? 30), asi que escribe el script parametrizado desde el principio. El PROCESO no se
    sobrescribe: solo si tiene un error, `script_id` + `code` + `edit=true` lo corrige en su sitio. Variables ya definidas: `ee`, `AOI` (ee.Geometry de
    `region`/`bbox`, o None), `OUTPUT_DIR` (<workspace>/outputs/gee). Python ademas: `download_image(img,
    nombre, scale, region=None)` (GeoTIFF), `download_table(fc, nombre, fmt='GeoJSON'|'GPKG'|'SHP'|'CSV'|'KML')` y `result = ...`
    para devolver un valor; solo se permiten imports de ee/math/json/re/datetime/numpy... HELPERS `gee` (de AtlasGeo;
    NO es `ee`, la API oficial: gee.* son solo estos helpers, para cualquier coleccion del catalogo, en Python y JS;
    en JS el id debe ir como texto en el codigo o en PARAMS):
    `gee.collection(id, date_start, date_end, region=AOI, max_cloud=None, mask_clouds=True, cloud_method='auto')`
    (en JS el segundo argumento es un objeto {date_start, date_end, ...}) devuelve la coleccion filtrada, sin nubes
    y con las bandas de rol red/nir/swir... en reflectancia; `gee.index(img, 'ndvi')`,
    `gee.mask_clouds(img, id, method='auto'|'qa'|'cloudscore', threshold=None)` ('qa' = banda de calidad de la
    coleccion, 'cloudscore' = Cloud Score+ en Sentinel-2; si la coleccion no tiene mascara, `warnings` lo avisa),
    `gee.to_reflectance(img, id)`, `gee.add_roles(img, id)`, `gee.card(id)` y `gee.export(obj, name,
    destination='auto', format='', scale=..., crs='', region=AOI, drive_folder='', bucket='', asset_id='')` (los
    mismos destinos y formatos que gee_export; en JS sin descarga local). Usalos en vez de escribir a
    mano mascaras, escalas o nombres de banda. JS: `Map`, `print`,
    `Export.*` (inicia la tarea y devuelve su task_id) y `ui` son adaptados (Map/ui no hacen nada). Usalo
    solo cuando gee_composite/gee_timeseries no puedan expresar la logica (umbrales, SAR, clases, vectorizado).
    SOLO RESULTADOS: GEE no tiene capas temporales locales, asi que TODO el proceso (indices, umbral, mascara,
    reduceToVectors, areas) va dentro de GEE y descargas UNICAMENTE el producto final (download_image del .tif
    final y/o download_table del vector final). No descargues pasos intermedios ni vectorices en QGIS lo que
    puedes vectorizar aqui. Vector grande (>5000 elementos): Export.table a Drive en vez de download_table."""
    return await asyncio.to_thread(
        _run_code_impl, code, lang, bbox, region, region_filter, timeout, workspace, script_id, params, edit, save
    )


@mcp.tool()
async def gee_export(
    source: str = "",
    script_id: str = "",
    variable: str = "EXPORT",
    params: dict[str, Any] | None = None,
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
    """EXPORTA un resultado de Earth Engine: imagen o tabla. Que exportar: `source` = id de una imagen o tabla
    (catalogo de GEE o asset propio, p. ej. USGS/SRTMGL1_003) o `script_id` = script Python guardado de
    gee_run_code que deja el resultado en la variable `variable` (por defecto EXPORT); `params` va al script
    (PARAMS), asi el mismo script sirve para otra zona o fecha sin reescribirlo. `destination`: auto (descarga al
    workspace si cabe; si no, Drive) | local | drive | gcs (requiere `bucket`) | asset (`asset_id` o el nombre, en
    tu proyecto; nunca sobrescribe). `format` imagen: tif (por defecto), cog, tif_zip (un tif por banda), npy,
    tfrecord. Tabla: geojson (por defecto), csv, kml, kmz, shp, gpkg (solo local), tfrecord. Imagen: `scale` en
    metros y area (`region`/`bbox` o el AOI de la sesion) son obligatorios; `crs` vacio = WGS84, 'workspace' = el
    EPSG del workspace. Local va a <workspace>/outputs/gee/; un archivo existente solo se reemplaza con
    overwrite=true y confirmacion del usuario. Dentro de un script usa gee.export(...) con los mismos argumentos."""
    return await asyncio.to_thread(
        _export_impl, source, script_id, variable, params, name, destination, format, scale, crs, bbox, region,
        region_filter, drive_folder, bucket, asset_id, overwrite, workspace,
    )


@mcp.tool()
async def gee_list_assets(parent: str = "", limit: int = 200) -> dict[str, Any]:
    """Lista los assets que el usuario tiene en su proyecto/cuenta de Earth Engine (imagenes, colecciones,
    tablas, carpetas). Sin `parent` recorre sus raices (2 niveles); con `parent` (id de una carpeta o
    coleccion) lista solo ese nivel. Los marcados `usable` se pasan tal cual como `sensor='asset:<id>'`
    a gee_search/gee_composite/gee_preview. Solo lee metadatos."""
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
async def gee_list_code_editor_scripts(repo: str = "", path: str = "") -> dict[str, Any]:
    """Lista los scripts JS del repositorio git del Code Editor de Earth Engine del usuario (`repo` =
    users/<usuario>/<repo>; vacio = el que configuro en la WebUI). Con `path` devuelve el codigo de ese
    script. Solo lectura."""
    return await asyncio.to_thread(_scripts_remote_impl, "read" if path else "list", path, "", repo, False)


@mcp.tool()
async def gee_push_script(path: str = "", code: str = "", repo: str = "", overwrite: bool = False, script_id: str = "") -> dict[str, Any]:
    """Sube UN script JS al Code Editor de Earth Engine del usuario (commit + push a su repositorio git).
    `path` = nombre o `carpeta/nombre.js`; sin carpeta va a `atlasgeo/`. No sobrescribe un script existente
    salvo `overwrite=true` (pide confirmacion al usuario antes) y nunca toca otros archivos. Para subir el JS
    que genero gee_script, pasa ese codigo en `code`. Si el script YA esta guardado en AtlasGeo (gee_sentinel1_vv,
    gee_run_*, ...), pasa solo `script_id` (sin `code`): se lee de disco y `path` queda por defecto igual al id."""
    return await asyncio.to_thread(_scripts_remote_impl, "push", path, code, repo, overwrite, script_id)


@mcp.tool()
async def gee_delete_asset(asset_id: str) -> dict[str, Any]:
    """Borra UN asset de tu proyecto de Earth Engine (tabla, imagen o coleccion; nunca carpetas). Es
    irreversible: pide confirmacion al usuario con el ID exacto antes de llamarla."""
    return await asyncio.to_thread(_delete_asset_impl, asset_id)


@mcp.tool()
async def gee_list_recipes(name: str = "") -> dict[str, Any]:
    """Lista el código GEE guardado (JS y Python; solo código, nunca resultados) para reutilizarlo sin
    programar de nuevo. Con `name` devuelve el código. Úsalo como base y vuelve a lanzar el cálculo con
    gee_composite/gee_timeseries pasando los parámetros que contiene.
    """
    if name:
        try:
            return gee_recipes.load_recipe(name)
        except ValueError as exc:
            return {"error": str(exc)}
    return {
        "recipes": gee_recipes.list_recipes(),
        "folder": str(gee_recipes.recipes_dir()),
    }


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
    `load_region` al recibir un `region=`) dejaba la carga de la DLL colgada para siempre: gee_composite
    no respondia nunca aunque `gee_status` si. Importadas aqui, las herramientas solo reutilizan el modulo.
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
    mcp.run()
