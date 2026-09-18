# ==============================================================================
# SCRIPT_ID: remote_sensing_mcp_server
# DESCRIPTION: Servidor MCP de sensores remotos. Búsqueda de escenas satelitales
#   vía STAC público (Earth Search / Element84, sin credenciales) con
#   `pystac-client`, y cálculo de índices espectrales (NDVI, SAVI) sobre bandas
#   raster con `rasterio`. Si las librerías no están instaladas, el servidor
#   arranca igual (degradación elegante) y cada tool devuelve un mensaje de
#   error accionable.
# INPUTS: {"bbox": "list[float] [minx,miny,maxx,maxy] WGS84", "red_band_path/nir_band_path": "str ruta raster"}
# OUTPUTS: {"list[dict]/dict": "items STAC o estadísticas del índice calculado"}
# DEPENDENCIES: [pystac-client>=0.8.0, rasterio>=1.3.0, numpy>=1.26.0]
# EPSG_TARGET: dynamic (WGS84 para bbox de búsqueda STAC; el de las bandas para compute_index)
# ==============================================================================
"""Servidor MCP de sensores remotos (búsqueda STAC + índices espectrales).

`search_stac` usa Earth Search (Element84) por defecto, un catálogo STAC
público que NO requiere API key. `compute_index` calcula NDVI/SAVI a partir de
únicamente banda roja + NIR (índices como NDWI/NBR necesitan bandas
adicionales — verde/SWIR — y quedan fuera de esta primera versión).
"""

from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlas_ai.builtin_mcps import get_logger

log = get_logger("remote-sensing-mcp", server_name="remote_sensing")

mcp = FastMCP("Remote-Sensing-Server")

# ------------------------------------------------------------------------------
# Degradación elegante: dependencias pesadas opcionales.
# ------------------------------------------------------------------------------
try:
    import numpy as np

    _NUMPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
    _NUMPY_AVAILABLE = False

try:
    from pystac_client import Client as _StacClient

    _PYSTAC_AVAILABLE = True
except ImportError:  # pragma: no cover
    _StacClient = None  # type: ignore[assignment]
    _PYSTAC_AVAILABLE = False

try:
    import rasterio

    _RASTERIO_AVAILABLE = True
except ImportError:  # pragma: no cover
    rasterio = None  # type: ignore[assignment]
    _RASTERIO_AVAILABLE = False


_PYSTAC_ERROR = "Falta instalar 'pystac-client': pip install pystac-client."
_RASTERIO_ERROR = "Falta instalar 'rasterio': pip install rasterio (en Windows, si el wheel falla, prueba 'pip install rasterio --only-binary :all:')."
_NUMPY_ERROR = "Falta instalar 'numpy': pip install numpy."

DEFAULT_STAC_URL = "https://earth-search.aws.element84.com/v1"

_SUPPORTED_INDICES = {"ndvi", "savi"}


@mcp.tool()
async def search_stac(
    bbox: list[float],
    date_start: str,
    date_end: str,
    max_cloud_cover: float = 15.0,
    collection: str = "sentinel-2-l2a",
    stac_url: str = DEFAULT_STAC_URL,
) -> list[dict[str, Any]]:
    """Busca escenas satelitales en un catálogo STAC público (Earth Search por defecto).

    NO requiere credenciales (Earth Search/Element84 es un catálogo abierto).
    `bbox` es [minx, miny, maxx, maxy] en WGS84 (EPSG:4326, orden lon/lat).
    `date_start`/`date_end` en formato ISO 8601 (ej. "2024-01-01"). Filtra por
    `eo:cloud_cover` menor a `max_cloud_cover`. Devuelve una lista de items con
    id, fecha, cobertura de nubes y las URLs de sus assets (bandas) — usa esas
    URLs como entrada de `compute_index`.
    """
    if not _PYSTAC_AVAILABLE:
        return [{"error": "No se puede buscar en STAC. " + _PYSTAC_ERROR}]
    if len(bbox) != 4:
        return [{"error": "bbox debe tener 4 valores: [minx, miny, maxx, maxy]."}]

    try:
        client = _StacClient.open(stac_url)
        search = client.search(
            collections=[collection],
            bbox=bbox,
            datetime=f"{date_start}/{date_end}",
            query={"eo:cloud_cover": {"lt": max_cloud_cover}},
        )
        items = list(search.items())
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error consultando STAC ({stac_url}): {exc}")
        return [{"error": f"No se pudo consultar el catálogo STAC en '{stac_url}': {exc}"}]

    results: list[dict[str, Any]] = []
    for item in items:
        props = item.properties or {}
        results.append(
            {
                "id": item.id,
                "collection": item.collection_id,
                "datetime": props.get("datetime"),
                "cloud_cover": props.get("eo:cloud_cover"),
                "bbox": item.bbox,
                "assets": {name: asset.href for name, asset in item.assets.items()},
            }
        )
    log.info(f"[remote_sensing] search_stac({collection}, {stac_url}) -> {len(results)} items")
    return results


@mcp.tool()
async def compute_index(
    red_band_path: str,
    nir_band_path: str,
    index: str = "ndvi",
    output_path: str = "",
) -> dict[str, Any]:
    """Calcula un índice espectral (NDVI o SAVI) a partir de bandas roja e infrarroja cercana.

    Lee ambas bandas con `rasterio` (deben tener la misma grilla/tamaño —
    típico si vienen de la misma escena), calcula el índice pixel a pixel,
    guarda el resultado como GeoTIFF de una banda en `output_path` (si se
    omite, se genera junto a `red_band_path` con sufijo `_<index>.tif`) y
    devuelve estadísticas (mínimo, máximo, media, píxeles nodata). Índices que
    requieren bandas adicionales (NDWI, NBR, EVI) NO están implementados aún.
    """
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede calcular el índice. " + _RASTERIO_ERROR}
    if not _NUMPY_AVAILABLE:
        return {"error": "No se puede calcular el índice. " + _NUMPY_ERROR}

    idx = index.strip().lower()
    if idx not in _SUPPORTED_INDICES:
        return {
            "error": (
                f"Índice '{index}' no soportado con solo banda roja+NIR. "
                f"Soportados: {sorted(_SUPPORTED_INDICES)}. NDWI/NBR/EVI requieren "
                "bandas adicionales (verde/SWIR) y no están implementados."
            )
        }
    if not os.path.isfile(red_band_path):
        return {"error": f"No existe el archivo: {red_band_path}"}
    if not os.path.isfile(nir_band_path):
        return {"error": f"No existe el archivo: {nir_band_path}"}

    try:
        with rasterio.open(red_band_path) as red_src:
            red = red_src.read(1).astype("float32")
            profile = red_src.profile.copy()
        with rasterio.open(nir_band_path) as nir_src:
            nir = nir_src.read(1).astype("float32")

        if red.shape != nir.shape:
            return {
                "error": (
                    f"Las bandas tienen tamaños distintos: red={red.shape} nir={nir.shape}. "
                    "Deben venir de la misma escena/grilla."
                )
            }

        denom = nir + red
        with np.errstate(divide="ignore", invalid="ignore"):
            if idx == "ndvi":
                result = (nir - red) / denom
            else:  # savi
                soil_l = 0.5
                result = ((nir - red) / (denom + soil_l)) * (1 + soil_l)

        nodata_mask = denom == 0
        result = np.where(nodata_mask, np.nan, result).astype("float32")

        out_path = output_path or _default_index_output(red_band_path, idx)
        profile.update(dtype="float32", count=1, nodata=float("nan"))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        with rasterio.open(out_path, "w", **profile) as dst:
            dst.write(result, 1)

        valid = result[~np.isnan(result)]
        return {
            "index": idx,
            "output_path": out_path,
            "shape": list(result.shape),
            "min": round(float(valid.min()), 4) if valid.size else None,
            "max": round(float(valid.max()), 4) if valid.size else None,
            "mean": round(float(valid.mean()), 4) if valid.size else None,
            "nodata_pixel_count": int(nodata_mask.sum()),
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en compute_index({red_band_path}, {nir_band_path}): {exc}")
        return {"error": f"Falló el cálculo del índice: {exc}"}


def _default_index_output(red_band_path: str, index: str) -> str:
    base, _ext = os.path.splitext(red_band_path)
    return f"{base}_{index}.tif"


if __name__ == "__main__":
    mcp.run(transport="stdio")
