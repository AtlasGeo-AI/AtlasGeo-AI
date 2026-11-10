# ==============================================================================
# SCRIPT_ID: remote_sensing_mcp_server
# DESCRIPTION: Servidor MCP de sensores remotos sobre catálogos STAC públicos
#   (Earth Search, Planetary Computer o cualquier URL STAC): búsqueda, descarga
#   recortada o de la escena completa con metadatos, índices espectrales,
#   máscaras de nubes, detección de cambios, recorte y mosaico. Si faltan las
#   librerías el servidor arranca igual y cada tool devuelve un error accionable.
# INPUTS: {"bbox": "list[float] [minx,miny,maxx,maxy] WGS84", "bands": "dict[str, str] ruta o URL COG"}
# OUTPUTS: {"list[dict]/dict": "items STAC, rutas de los GeoTIFF generados y sus estadísticas"}
# DEPENDENCIES: [pystac-client>=0.8.0, rasterio>=1.3.0, numpy>=1.26.0]
# EPSG_TARGET: dynamic (WGS84 para el bbox de búsqueda; el CRS de las bandas para el resto)
# ==============================================================================
"""Servidor MCP de sensores remotos: solo FastMCP y las tools que ve el LLM.

La lógica vive en `catalog.py` (red: STAC, firma de URLs, escenas completas) y `raster.py` (procesamiento local).
Cada tool delega en una función `_xxx_impl` síncrona, que se prueba sin levantar el servidor.
"""

from __future__ import annotations

import asyncio
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps.remote_sensing.catalog import (
    DEFAULT_STAC_LIMIT,
    DEFAULT_STAC_URL,
    _download_scene_impl,
    _list_stac_collections_impl,
    _search_stac_impl,
)

# raster.py importa rasterio aquí, en el hilo principal: cargarlo por primera vez desde un hilo del pool de
# asyncio.to_thread puede colgar la DLL en Windows.
from atlasgeo_ai.builtin_mcps.remote_sensing.raster import (
    _apply_cloud_mask_impl,
    _change_detection_impl,
    _clip_raster_impl,
    _compute_index_impl,
    _compute_spectral_index_impl,
    _download_assets_impl,
    _merge_rasters_impl,
)

mcp = FastMCP("Remote-Sensing-Server")


@mcp.tool()
async def search_stac(
    bbox: list[float],
    date_start: str,
    date_end: str,
    max_cloud_cover: float | None = 15.0,
    collection: str = "sentinel-2-l2a",
    stac_url: str = DEFAULT_STAC_URL,
    limit: int = DEFAULT_STAC_LIMIT,
    assets: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Busca escenas satelitales en un catálogo STAC público. Sin credenciales.

    `stac_url`: `earth-search` (default: Sentinel-2 L1C/L2A, Landsat C2 L2, Sentinel-1, DEM,
    NAIP) o `planetary-computer` (Sentinel-2 L2A, Landsat C2 L1/L2, HLS, MODIS, Sentinel-3,
    Sentinel-5P, ASTER, DEM...). También acepta la URL de cualquier catálogo STAC. Con
    Planetary Computer las URLs de los assets ya vienen FIRMADAS (token anónimo y gratuito),
    listas para `download_assets`/`clip_raster`. Para ver qué colecciones hay en un catálogo
    usa `list_stac_collections`.

    `bbox` es [minx, miny, maxx, maxy] en WGS84 (EPSG:4326, orden lon/lat).
    `date_start`/`date_end` en formato ISO 8601 (ej. "2024-01-01"). Filtra por
    `eo:cloud_cover` menor a `max_cloud_cover` (se ignora en colecciones sin nubes: radar,
    DEM, MODIS, Sentinel-3/5P; pasa `null` para no filtrar). Devuelve una lista de items con
    id, fecha, cobertura de nubes, las URLs de sus assets (bandas) y `asset_info` (scale/offset/
    nodata que declara el catálogo: pásalos a `compute_spectral_index`). Usa esas URLs en
    `download_assets` (recorta al área de interés) y luego `compute_spectral_index`.

    `limit` (default 50, máx. 500) acota las escenas devueltas. `assets` = nombres de los
    assets a incluir (p. ej. ["red", "nir", "scl"]); sin él solo van las bandas/datos útiles
    (se omiten miniaturas, previews, tilejson y metadatos); `["*"]` devuelve todos.

    Cada item trae `tile` y `covers_bbox`: si es false el área se sale de esa escena — descarga
    también la escena del tile vecino (misma fecha) y únelas con `merge_rasters`.
    Si trae `needs_calibration` (Landsat nivel 1, Sentinel-2 L1C, Sentinel-1 GRD) NO calcules
    índices: baja la escena completa con `download_scene` y calíbrala en ENVI. Si trae
    `access_note`, esos assets no se pueden leer sin cuenta de AWS: repite en planetary-computer.
    """
    return await asyncio.to_thread(
        _search_stac_impl, bbox, date_start, date_end, max_cloud_cover, collection, stac_url, limit, assets)


@mcp.tool()
async def list_stac_collections(stac_url: str = DEFAULT_STAC_URL, query: str = "") -> list[dict[str, Any]]:
    """Lista las colecciones de un catálogo STAC (id, título y descripción corta) para elegir
    el `collection` de `search_stac`. `stac_url`: `earth-search`, `planetary-computer` o una URL.
    `query` filtra por texto en el id o título (ej. "modis", "landsat", "sentinel")."""
    return await asyncio.to_thread(_list_stac_collections_impl, stac_url, query)


@mcp.tool()
async def compute_index(
    red_band_path: str,
    nir_band_path: str,
    index: str = "ndvi",
    output_path: str = "",
    scale: float = 1.0,
    offset: float = 0.0,
    nodata: float | None = None,
    bbox: list[float] | None = None,
    bbox_crs: str = "EPSG:4326",
) -> dict[str, Any]:
    """Calcula un índice espectral (NDVI o SAVI) a partir de bandas roja e infrarroja cercana.

    Lee ambas bandas (archivo o URL COG) con `rasterio` (si tienen distinta resolución se
    remuestrean a la más fina), calcula el índice pixel a pixel,
    guarda el resultado como GeoTIFF de una banda en `output_path` (si se
    omite, se genera junto a `red_band_path` con sufijo `_<index>.tif`) y
    devuelve estadísticas (mínimo, máximo, media, píxeles nodata). `scale`/`offset`/`nodata`
    como en `compute_spectral_index` (importantes para SAVI). `bbox` (en `bbox_crs`, default WGS84)
    limita el cálculo a esa área: úsalo siempre con URLs COG (sin él se leería la escena entera y se
    rechaza). Índices que requieren bandas adicionales (NDWI, NBR, EVI...) usa `compute_spectral_index`.
    """
    return await asyncio.to_thread(
        _compute_index_impl, red_band_path, nir_band_path, index, output_path, scale, offset, nodata, bbox, bbox_crs)


@mcp.tool()
async def compute_spectral_index(
    index: str,
    bands: dict[str, str],
    output_path: str = "",
    scale: float = 1.0,
    offset: float = 0.0,
    nodata: float | None = None,
    bbox: list[float] | None = None,
    bbox_crs: str = "EPSG:4326",
) -> dict[str, Any]:
    """Calcula un índice espectral con las bandas que necesite y lo guarda como GeoTIFF.

    Índices: ndvi, savi (red+nir), ndwi/mndwi (green+nir | green+swir), ndmi (nir+swir),
    nbr (nir+swir2: SWIR2, p. ej. B12 de Sentinel-2), ndre (nir+rededge), evi (nir+red+blue). `bands` mapea el nombre de
    cada banda a su ruta (o URL COG), p. ej. {"nir": "B08.tif", "red": "B04.tif"}.
    Deben cubrir la misma zona (usa clip_raster/download_assets con el mismo bbox); si tienen
    distinta resolución (p. ej. B11 de 20 m con B08 de 10 m) se remuestrean solas (vecino más
    cercano) a la grilla de la banda más fina. `asset_info` de search_stac trae scale/offset/nodata.
    `scale`/`offset` convierten DN a reflectancia si hace falta — importante para EVI/SAVI. Usa los de
    `asset_info`; sin él, Sentinel-2 L2A baseline 04.00 o posterior (desde 2022) es scale=0.0001 y
    offset=-0.1 en planetary-computer, pero offset=0 en earth-search (ya lo entrega restado). Los
    píxeles NoData (máscara o valor declarado en el archivo) salen como NoData y NO reciben
    scale/offset; si el archivo no declara NoData,
    indícalo con `nodata` (en Sentinel-2 es 0). `bbox` (en `bbox_crs`, default WGS84) limita el
    cálculo a esa área: con URLs COG lee solo esa ventana (sin él se rechaza si es la escena entera).
    Si la salida trae `warning`, las bandas parecían DN sin escalar: repite con `scale`.
    """
    return await asyncio.to_thread(
        _compute_spectral_index_impl, index, bands, output_path, scale, offset, nodata, bbox, bbox_crs)


@mcp.tool()
async def clip_raster(
    input_path: str, output_path: str, bbox: list[float], bbox_crs: str = "EPSG:4326"
) -> dict[str, Any]:
    """Recorta un raster (archivo o URL COG) por `bbox=[minx,miny,maxx,maxy]` y guarda un
    GeoTIFF nuevo. `bbox_crs` es el CRS del bbox (default WGS84); se reproyecta solo al
    CRS del raster. Con URLs COG solo se descarga la ventana pedida (rápido y liviano)."""
    return await asyncio.to_thread(_clip_raster_impl, input_path, output_path, bbox, bbox_crs)


@mcp.tool()
async def download_assets(
    assets: dict[str, str],
    output_dir: str,
    bbox: list[float] | None = None,
    bbox_crs: str = "EPSG:4326",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Descarga bandas de una escena STAC a GeoTIFF local, recortadas al `bbox` (WGS84).

    `assets` = {nombre: href} tomado de la salida de search_stac (p. ej.
    {"red": item["assets"]["red"], "nir": item["assets"]["nir"]}). Con `bbox` solo baja
    la ventana del área de interés (no la escena completa). Cada banda queda en
    `<output_dir>/<nombre>.tif`; no sobrescribe salvo overwrite=true.
    """
    return await asyncio.to_thread(_download_assets_impl, assets, output_dir, bbox, bbox_crs, overwrite)


@mcp.tool()
async def download_scene(
    item_id: str,
    collection: str,
    output_dir: str,
    stac_url: str = DEFAULT_STAC_URL,
    assets: list[str] | None = None,
    max_gb: float = 3.0,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Descarga una escena COMPLETA tal como la publica el catálogo: bandas enteras (sin recortar
    ni reescalar) y TODOS sus archivos de metadatos (MTL/ANG de Landsat, manifest y XML de
    calibración/ruido de Sentinel-1...), con sus nombres y carpetas originales.

    Úsala cuando la imagen necesita calibración radiométrica o corrección atmosférica (nivel 1:
    `needs_calibration` en search_stac) o cuando el usuario quiere el producto original: la
    corrección se hace después en ENVI con esos metadatos, nunca con coeficientes supuestos.
    Para índices sobre productos ya corregidos (nivel 2) usa `download_assets` con bbox.

    `item_id` y `collection` salen de search_stac (mismo `stac_url`). `assets` limita las
    bandas (los metadatos van siempre). Si la escena supera `max_gb` no descarga nada y
    devuelve el peso de cada banda. Puede tardar varios minutos.
    """
    return await asyncio.to_thread(
        _download_scene_impl, item_id, collection, output_dir, stac_url, assets, max_gb, overwrite)


@mcp.tool()
async def merge_rasters(input_paths: list[str], output_path: str) -> dict[str, Any]:
    """Une (mosaico) varios rasters de la MISMA banda/índice en un GeoTIFF: típico cuando el
    área de interés cruza dos escenas/tiles de Sentinel-2. Los que estén en otro CRS se
    reproyectan al del primero. Donde se solapan gana el primero. Hazlo antes de
    `compute_spectral_index` o `change_detection`."""
    return await asyncio.to_thread(_merge_rasters_impl, input_paths, output_path)


@mcp.tool()
async def apply_cloud_mask(
    band_path: str, scl_path: str, output_path: str, mask_classes: list[int] | None = None,
    mask_type: str = "auto",
) -> dict[str, Any]:
    """Enmascara nubes/sombras de una banda o índice con la capa de calidad de la escena.

    `scl_path` es esa capa (descárgala con download_assets junto a las bandas, mismo bbox):
    - Sentinel-2 L2A: asset `scl` (clases). Por defecto sombra (3), nube media/alta (8, 9) y
      cirro (10), igual que gee_composite; añade 11 para nieve/hielo.
    - Landsat C2: asset `qa_pixel` (bits). Por defecto nube dilatada (1), cirro (2), nube (3)
      y sombra (4); añade 5 para nieve.
    - HLS: asset `Fmask` (bits). Por defecto cirro (0), nube (1), adyacente (2) y sombra (3).
    `mask_type` = auto (lo detecta por el archivo) | scl | qa_pixel | fmask; `mask_classes`
    son clases en SCL y números de bit en los otros dos. Los píxeles enmascarados quedan como
    NaN y no entran en índices ni en detección de cambios. La capa de calidad se remuestrea
    sola a la grilla de la banda.
    """
    return await asyncio.to_thread(
        _apply_cloud_mask_impl, band_path, scl_path, output_path, mask_classes, mask_type)


@mcp.tool()
async def change_detection(
    before_path: str, after_path: str, output_path: str = "", threshold: float = 0.1,
    before_scale: float = 1.0, after_scale: float = 1.0,
) -> dict[str, Any]:
    """Detecta cambios entre dos fechas de un mismo índice/banda (mismo tamaño de grilla).

    Calcula diferencia = después - antes y clasifica: pérdida (< -threshold), sin cambio
    y ganancia (> threshold). Guarda un GeoTIFF de 2 bandas (diferencia y clase) y
    devuelve % de pérdida/ganancia (y hectáreas si el CRS es proyectado). Típico:
    NDVI de dos años -> deforestación/regeneración; NDWI -> cambios de agua.
    Las dos capas deben estar en las mismas unidades: `before_scale`/`after_scale` las
    multiplican antes de restar (p. ej. 0.0001 para un NDVI de MODIS guardado x10000). Si la
    salida trae `warning`, las unidades no coincidían.
    """
    return await asyncio.to_thread(
        _change_detection_impl, before_path, after_path, output_path, threshold, before_scale, after_scale)


if __name__ == "__main__":
    mcp.run(transport="stdio")
