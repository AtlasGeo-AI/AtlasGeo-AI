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

import asyncio
import os
from typing import Any, Callable

from mcp.server.fastmcp import FastMCP

from atlas_ai.builtin_mcps import get_logger
from atlas_ai.builtin_mcps.geo_env import use_bundled_geo_data

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) rompen rasterio: usar sus datos propios.
use_bundled_geo_data()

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
PLANETARY_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
_PC_API = "https://planetarycomputer.microsoft.com/api"

# Nombres cortos para `stac_url` (tambien se acepta cualquier URL de catalogo STAC).
STAC_CATALOGS = {
    "earth-search": DEFAULT_STAC_URL,
    "planetary-computer": PLANETARY_STAC_URL,
    "pc": PLANETARY_STAC_URL,
}

# Colecciones sin `eo:cloud_cover` (radar, DEM, termico/MODIS, atmosfera): el filtro de nubes las vaciaria.
_NO_CLOUD_PREFIXES = ("modis", "sentinel-1", "sentinel-3", "sentinel-5p", "cop-dem", "nasadem", "alos-dem", "naip", "aster")

_SUPPORTED_INDICES = {"ndvi", "savi"}

# Token de lectura (SAS) de Planetary Computer por contenedor de Azure: anonimo y gratuito; dura ~45 min.
_PC_TOKEN_TTL_S = 20 * 60
_pc_token_cache: dict[str, tuple[float, str]] = {}


def _resolve_stac_url(stac_url: str) -> str:
    """Acepta un alias (`earth-search`, `planetary-computer`, `pc`) o una URL completa."""
    return STAC_CATALOGS.get((stac_url or "").strip().lower(), (stac_url or "").strip() or DEFAULT_STAC_URL)


def _is_planetary(stac_url: str) -> bool:
    return "planetarycomputer.microsoft.com" in stac_url


def _http_get_json(url: str, timeout: float = 20.0) -> dict[str, Any]:
    import json
    import urllib.request

    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - URL fija de Planetary Computer
        return json.loads(resp.read().decode("utf-8"))


def _append_query(href: str, token: str) -> str:
    return href + ("&" if "?" in href else "?") + token


def _needs_pc_signing(href: str) -> bool:
    """Blobs de Azure (donde vive Planetary Computer) sin firma SAS."""
    return (isinstance(href, str) and href.startswith("https://") and ".blob.core.windows.net" in href
            and "sig=" not in href)


def _pc_token_for(href: str) -> str | None:
    """Token SAS del contenedor de Azure de `href` (cacheado). None si el servicio no responde."""
    import time
    import urllib.parse

    parts = urllib.parse.urlsplit(href)
    account = parts.netloc.split(".")[0]
    container = parts.path.lstrip("/").split("/")[0]
    key = f"{account}/{container}"
    hit = _pc_token_cache.get(key)
    if hit and time.time() - hit[0] < _PC_TOKEN_TTL_S:
        return hit[1]
    try:
        token = _http_get_json(f"{_PC_API}/sas/v1/token/{key}").get("token")
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[remote_sensing] no se pudo obtener token de Planetary Computer ({key}): {exc}")
        return None
    if token:
        _pc_token_cache[key] = (time.time(), token)
    return token or None


def _sign_pc_href(href: str) -> str:
    """Firma una URL de Azure Blob de Planetary Computer; si no se puede, la devuelve intacta."""
    if not _needs_pc_signing(href):
        return href
    token = _pc_token_for(href)
    return _append_query(href, token) if token else href


@mcp.tool()
async def search_stac(
    bbox: list[float],
    date_start: str,
    date_end: str,
    max_cloud_cover: float | None = 15.0,
    collection: str = "sentinel-2-l2a",
    stac_url: str = DEFAULT_STAC_URL,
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
    id, fecha, cobertura de nubes y las URLs de sus assets (bandas) — usa esas
    URLs como entrada de `download_assets` (recorta al área de interés) y luego
    `compute_spectral_index`.
    """
    if not _PYSTAC_AVAILABLE:
        return [{"error": "No se puede buscar en STAC. " + _PYSTAC_ERROR}]
    if len(bbox) != 4:
        return [{"error": "bbox debe tener 4 valores: [minx, miny, maxx, maxy]."}]

    stac_url = _resolve_stac_url(stac_url)
    use_cloud = max_cloud_cover is not None and not collection.lower().startswith(_NO_CLOUD_PREFIXES)
    try:
        client = _StacClient.open(stac_url)
        kwargs: dict[str, Any] = {}
        if use_cloud:
            kwargs["query"] = {"eo:cloud_cover": {"lt": max_cloud_cover}}
        search = client.search(
            collections=[collection],
            bbox=bbox,
            datetime=f"{date_start}/{date_end}",
            **kwargs,
        )
        items = list(search.items())
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error consultando STAC ({stac_url}): {exc}")
        return [{"error": f"No se pudo consultar el catálogo STAC en '{stac_url}': {exc}"}]

    planetary = _is_planetary(stac_url)
    results: list[dict[str, Any]] = []
    for item in items:
        props = item.properties or {}
        assets: dict[str, str] = {}
        for name, asset in item.assets.items():
            # El token se cachea por contenedor: una sola consulta de firma por catalogo/contenedor.
            assets[name] = _sign_pc_href(asset.href) if planetary else asset.href
        results.append(
            {
                "id": item.id,
                "collection": item.collection_id,
                "datetime": props.get("datetime"),
                "cloud_cover": props.get("eo:cloud_cover"),
                "platform": props.get("platform"),
                "bbox": item.bbox,
                "assets": assets,
            }
        )
    log.info(f"[remote_sensing] search_stac({collection}, {stac_url}) -> {len(results)} items")
    return results


@mcp.tool()
async def list_stac_collections(stac_url: str = DEFAULT_STAC_URL, query: str = "") -> list[dict[str, Any]]:
    """Lista las colecciones de un catálogo STAC (id, título y descripción corta) para elegir
    el `collection` de `search_stac`. `stac_url`: `earth-search`, `planetary-computer` o una URL.
    `query` filtra por texto en el id o título (ej. "modis", "landsat", "sentinel")."""
    if not _PYSTAC_AVAILABLE:
        return [{"error": "No se puede consultar STAC. " + _PYSTAC_ERROR}]
    stac_url = _resolve_stac_url(stac_url)

    def _list() -> list[dict[str, Any]]:
        client = _StacClient.open(stac_url)
        needle = query.strip().lower()
        out = []
        for col in client.get_collections():
            text = f"{col.id} {col.title or ''}".lower()
            if needle and needle not in text:
                continue
            out.append({"id": col.id, "title": col.title, "description": (col.description or "")[:160]})
        return out

    try:
        return await asyncio.to_thread(_list)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error listando colecciones STAC ({stac_url}): {exc}")
        return [{"error": f"No se pudo consultar el catálogo STAC en '{stac_url}': {exc}"}]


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
    requieren bandas adicionales (NDWI, NBR, EVI...) usa `compute_spectral_index`.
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


# ------------------------------------------------------------------------------
# F4: índices con más bandas, descarga recortada, recorte y detección de cambios.
# Cada tool delega en una función plana `_xxx_impl` (sin async/MCP) para poder
# probarla y reutilizarla sin levantar el servidor.
# ------------------------------------------------------------------------------

_REMOTE_PREFIXES = ("http://", "https://", "s3://", "/vsicurl/")

def _nd(a: "np.ndarray", b: "np.ndarray") -> "np.ndarray":
    return (a - b) / (a + b)


# nombre -> (bandas requeridas, función sobre arrays float32 por nombre de banda)
_INDEX_SPECS: dict[str, tuple[tuple[str, ...], Callable[[dict[str, Any]], Any]]] = {
    "ndvi": (("nir", "red"), lambda b: _nd(b["nir"], b["red"])),
    "savi": (("nir", "red"), lambda b: ((b["nir"] - b["red"]) / (b["nir"] + b["red"] + 0.5)) * 1.5),
    "ndwi": (("green", "nir"), lambda b: _nd(b["green"], b["nir"])),
    "mndwi": (("green", "swir"), lambda b: _nd(b["green"], b["swir"])),
    "ndmi": (("nir", "swir"), lambda b: _nd(b["nir"], b["swir"])),
    "nbr": (("nir", "swir"), lambda b: _nd(b["nir"], b["swir"])),
    "ndre": (("nir", "rededge"), lambda b: _nd(b["nir"], b["rededge"])),
    "evi": (("nir", "red", "blue"),
            lambda b: 2.5 * (b["nir"] - b["red"]) / (b["nir"] + 6 * b["red"] - 7.5 * b["blue"] + 1)),
}


def _is_readable(path: str) -> bool:
    return os.path.isfile(path) or path.startswith(_REMOTE_PREFIXES)


def _deps_error() -> str | None:
    if not _RASTERIO_AVAILABLE:
        return _RASTERIO_ERROR
    if not _NUMPY_AVAILABLE:
        return _NUMPY_ERROR
    return None


def _evaluate_index(index: str, bands: dict[str, "np.ndarray"]) -> "np.ndarray":
    """Evalúa la fórmula del índice sobre las bandas ya cargadas."""
    _, formula = _INDEX_SPECS[index]
    with np.errstate(divide="ignore", invalid="ignore"):
        return formula(bands)


def _compute_spectral_index_impl(
    index: str,
    bands: dict[str, str],
    output_path: str = "",
    scale: float = 1.0,
    offset: float = 0.0,
    nodata: float | None = None,
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede calcular el índice. " + err}
    idx = index.strip().lower()
    if idx not in _INDEX_SPECS:
        return {"error": f"Índice '{index}' no soportado. Soportados: {sorted(_INDEX_SPECS)}."}
    required = _INDEX_SPECS[idx][0]
    missing = [b for b in required if b not in bands]
    if missing:
        return {"error": f"El índice {idx} necesita las bandas {list(required)}; faltan {missing}."}
    for name in required:
        if not _is_readable(bands[name]):
            return {"error": f"No existe el archivo de la banda '{name}': {bands[name]}"}

    try:
        arrays: dict[str, Any] = {}
        masks: list[Any] = []  # True donde la banda es NoData: ahi el indice es NoData
        profile = None
        for name in required:
            with rasterio.open(bands[name]) as src:
                raw = src.read(1)
                bad = src.read_masks(1) == 0
                if nodata is not None:
                    bad = bad | (raw == nodata)
                arrays[name] = raw.astype("float32") * scale + offset
                masks.append(bad)
                if profile is None:
                    profile = src.profile.copy()
        shapes = {n: a.shape for n, a in arrays.items()}
        if len(set(shapes.values())) != 1:
            return {"error": f"Las bandas tienen tamaños distintos: {shapes}. Recórtalas a la misma grilla."}
        invalid = np.logical_or.reduce(masks)

        result = _evaluate_index(idx, arrays).astype("float32")
        result = np.where(np.isfinite(result) & ~invalid, result, np.nan).astype("float32")

        first = bands[required[0]]
        out_path = output_path or _default_index_output(
            first if os.path.isfile(first) else os.path.join(os.getcwd(), "band"), idx
        )
        profile.update(dtype="float32", count=1, nodata=float("nan"), driver="GTiff")
        profile.pop("photometric", None)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        with rasterio.open(out_path, "w", **profile) as dst:
            dst.write(result, 1)

        valid = result[~np.isnan(result)]
        return {
            "index": idx,
            "bands_used": {n: bands[n] for n in required},
            "output_path": out_path,
            "shape": list(result.shape),
            "min": round(float(valid.min()), 4) if valid.size else None,
            "max": round(float(valid.max()), 4) if valid.size else None,
            "mean": round(float(valid.mean()), 4) if valid.size else None,
            "nodata_pixel_count": int(np.isnan(result).sum()),
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en compute_spectral_index({idx}): {exc}")
        return {"error": f"Falló el cálculo del índice: {exc}"}


@mcp.tool()
async def compute_spectral_index(
    index: str,
    bands: dict[str, str],
    output_path: str = "",
    scale: float = 1.0,
    offset: float = 0.0,
    nodata: float | None = None,
) -> dict[str, Any]:
    """Calcula un índice espectral con las bandas que necesite y lo guarda como GeoTIFF.

    Índices: ndvi, savi (red+nir), ndwi/mndwi (green+nir | green+swir), ndmi/nbr
    (nir+swir), ndre (nir+rededge), evi (nir+red+blue). `bands` mapea el nombre de
    cada banda a su ruta (o URL COG), p. ej. {"nir": "B08.tif", "red": "B04.tif"}.
    Todas deben compartir grilla (usa clip_raster/download_assets con el mismo bbox).
    `scale`/`offset` convierten DN a reflectancia si hace falta (Sentinel-2 L2A
    baseline 04.00 o posterior, o sea desde 2022: scale=0.0001, offset=-0.1; el asset lo declara en
    `raster:bands`) — importante para EVI/SAVI. Los píxeles NoData (máscara o valor declarado en
    el archivo) salen como NoData y NO reciben scale/offset; si el archivo no declara NoData,
    indícalo con `nodata` (en Sentinel-2 es 0).
    """
    return await asyncio.to_thread(_compute_spectral_index_impl, index, bands, output_path, scale, offset, nodata)


def _clip_to_bbox(src_path: str, out_path: str, bbox: list[float] | None, bbox_crs: str) -> dict[str, Any]:
    """Lee un raster (local o URL COG) y escribe un GeoTIFF; con bbox solo baja esa ventana."""
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform

    src_path = _sign_pc_href(src_path)  # URLs de Planetary Computer sin firmar (p. ej. pegadas a mano)
    with rasterio.open(src_path) as src:
        if bbox is None:
            window = Window(0, 0, src.width, src.height)
        else:
            bounds = transform_bounds(bbox_crs, src.crs, *bbox) if src.crs else tuple(bbox)
            window = src.window(*bounds).round_offsets().round_lengths()
            window = window.intersection(Window(0, 0, src.width, src.height))
            if window.width < 1 or window.height < 1:
                raise ValueError("el bbox no se solapa con el raster")
        data = src.read(window=window)
        profile = src.profile.copy()
        profile.update(
            driver="GTiff", height=int(window.height), width=int(window.width),
            transform=window_transform(window, src.transform), compress="deflate", tiled=False,
        )
        profile.pop("blockxsize", None)
        profile.pop("blockysize", None)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with rasterio.open(out_path, "w", **profile) as dst:
        dst.write(data)
    return {"output_path": out_path, "shape": [int(window.height), int(window.width)],
            "size_bytes": os.path.getsize(out_path)}


def _clip_raster_impl(
    input_path: str, output_path: str, bbox: list[float], bbox_crs: str = "EPSG:4326"
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede recortar el raster. " + err}
    if len(bbox) != 4 or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        return {"error": "bbox debe ser [minx, miny, maxx, maxy] con min < max."}
    if not _is_readable(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if os.path.abspath(input_path) == os.path.abspath(output_path):
        return {"error": "output_path no puede ser el archivo de entrada (nunca se sobrescriben originales)."}
    try:
        return {"input_path": input_path, "bbox": bbox, "bbox_crs": bbox_crs,
                **_clip_to_bbox(input_path, output_path, bbox, bbox_crs)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en clip_raster({input_path}): {exc}")
        return {"error": f"Falló el recorte: {exc}"}


@mcp.tool()
async def clip_raster(
    input_path: str, output_path: str, bbox: list[float], bbox_crs: str = "EPSG:4326"
) -> dict[str, Any]:
    """Recorta un raster (archivo o URL COG) por `bbox=[minx,miny,maxx,maxy]` y guarda un
    GeoTIFF nuevo. `bbox_crs` es el CRS del bbox (default WGS84); se reproyecta solo al
    CRS del raster. Con URLs COG solo se descarga la ventana pedida (rápido y liviano)."""
    return await asyncio.to_thread(_clip_raster_impl, input_path, output_path, bbox, bbox_crs)


def _download_assets_impl(
    assets: dict[str, str],
    output_dir: str,
    bbox: list[float] | None = None,
    bbox_crs: str = "EPSG:4326",
    overwrite: bool = False,
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede descargar. " + err}
    if not assets:
        return {"error": "indica 'assets': {nombre_banda: url_o_ruta} (salen de search_stac)."}
    if bbox is not None and (len(bbox) != 4 or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]):
        return {"error": "bbox debe ser [minx, miny, maxx, maxy] con min < max."}

    results: dict[str, Any] = {}
    for name, href in assets.items():
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        out_path = os.path.join(output_dir, f"{safe}.tif")
        if os.path.exists(out_path) and not overwrite:
            results[name] = {"status": "omitido", "output_path": out_path,
                             "note": "ya existe (overwrite=false)"}
            continue
        try:
            results[name] = {"status": "ok", **_clip_to_bbox(href, out_path, bbox, bbox_crs)}
        except Exception as exc:  # noqa: BLE001
            log.error(f"[remote_sensing] descarga de '{name}' falló: {exc}")
            results[name] = {"status": "error", "error": str(exc)}
    ok = sum(1 for r in results.values() if r["status"] == "ok")
    return {"output_dir": output_dir, "downloaded": ok, "assets": results,
            "next_step": "usa compute_spectral_index con {banda: output_path} (misma grilla garantizada con el mismo bbox)."}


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


_SCL_MASK_DEFAULT = (3, 8, 9, 10, 11)  # sombra, nube media/alta, cirro, nieve/hielo


def _apply_cloud_mask_impl(
    band_path: str,
    scl_path: str,
    output_path: str,
    mask_classes: list[int] | None = None,
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede aplicar la máscara. " + err}
    for label, p in (("band_path", band_path), ("scl_path", scl_path)):
        if not _is_readable(p):
            return {"error": f"No existe {label}: {p}"}
    if os.path.abspath(band_path) == os.path.abspath(output_path):
        return {"error": "output_path no puede ser la banda de entrada (nunca se sobrescriben originales)."}
    classes = list(mask_classes) if mask_classes else list(_SCL_MASK_DEFAULT)
    try:
        from rasterio.enums import Resampling

        with rasterio.open(band_path) as b, rasterio.open(scl_path) as s:
            data = b.read(1).astype("float32")
            # SCL viene a 20 m y las bandas a 10 m: remuestreo por vecino más cercano a la grilla de la banda.
            scl = s.read(1, out_shape=data.shape, resampling=Resampling.nearest)
            profile = b.profile.copy()
        masked = np.isin(scl, classes)
        out = np.where(masked, np.nan, data).astype("float32")
        profile.update(dtype="float32", count=1, nodata=float("nan"), driver="GTiff")
        profile.pop("photometric", None)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with rasterio.open(output_path, "w", **profile) as dst:
            dst.write(out, 1)
        n = int(masked.size)
        return {
            "output_path": output_path,
            "masked_classes": classes,
            "masked_pixels": int(masked.sum()),
            "masked_pct": round(100.0 * float(masked.sum()) / n, 2) if n else 0.0,
            "shape": list(out.shape),
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en apply_cloud_mask: {exc}")
        return {"error": f"Falló la máscara de nubes: {exc}"}


@mcp.tool()
async def apply_cloud_mask(
    band_path: str, scl_path: str, output_path: str, mask_classes: list[int] | None = None
) -> dict[str, Any]:
    """Enmascara nubes/sombras de una banda usando la capa SCL de Sentinel-2 L2A.

    `scl_path` es el asset "scl" de la escena (descárgalo con download_assets junto a las
    bandas). Por defecto enmascara sombra (3), nube media/alta (8, 9), cirro (10) y
    nieve/hielo (11); los píxeles enmascarados quedan como NaN y no entran en índices ni
    en detect de cambios. El SCL (20 m) se remuestrea solo a la grilla de la banda.
    """
    return await asyncio.to_thread(_apply_cloud_mask_impl, band_path, scl_path, output_path, mask_classes)


def _change_detection_impl(
    before_path: str, after_path: str, output_path: str = "", threshold: float = 0.1
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede detectar cambios. " + err}
    if threshold <= 0:
        return {"error": "threshold debe ser > 0."}
    for label, p in (("before_path", before_path), ("after_path", after_path)):
        if not _is_readable(p):
            return {"error": f"No existe {label}: {p}"}
    try:
        with rasterio.open(before_path) as b, rasterio.open(after_path) as a:
            if (b.height, b.width) != (a.height, a.width):
                return {"error": f"Las fechas tienen tamaños distintos: {(b.height, b.width)} vs "
                                 f"{(a.height, a.width)}. Recórtalas con clip_raster usando el mismo bbox."}
            before, after = b.read(1).astype("float32"), a.read(1).astype("float32")
            profile = b.profile.copy()
            px_w, px_h = abs(b.transform.a), abs(b.transform.e)
            projected = bool(b.crs and b.crs.is_projected)

        diff = after - before
        valid = np.isfinite(diff)
        classes = np.zeros(diff.shape, dtype="float32")
        classes[valid & (diff < -threshold)] = -1.0   # pérdida
        classes[valid & (diff > threshold)] = 1.0     # ganancia
        diff = np.where(valid, diff, np.nan).astype("float32")
        classes = np.where(valid, classes, np.nan).astype("float32")

        out_path = output_path or os.path.splitext(after_path if os.path.isfile(after_path) else "cambio")[0] + "_cambio.tif"
        profile.update(dtype="float32", count=2, nodata=float("nan"), driver="GTiff")
        profile.pop("photometric", None)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        with rasterio.open(out_path, "w", **profile) as dst:
            dst.write(diff, 1)
            dst.write(classes, 2)
            dst.set_band_description(1, "diferencia (despues - antes)")
            dst.set_band_description(2, "clase: -1 perdida, 0 sin cambio, 1 ganancia")

        n = int(valid.sum())
        loss, gain = int((classes == -1).sum()), int((classes == 1).sum())
        pct = lambda k: round(100.0 * k / n, 2) if n else None  # noqa: E731
        stats: dict[str, Any] = {
            "output_path": out_path,
            "bands": ["diferencia", "clase (-1 pérdida / 0 sin cambio / 1 ganancia)"],
            "threshold": threshold,
            "valid_pixels": n,
            "loss_pct": pct(loss), "gain_pct": pct(gain), "no_change_pct": pct(n - loss - gain),
            "mean_difference": round(float(np.nanmean(diff)), 4) if n else None,
        }
        if projected:
            ha = px_w * px_h / 10000.0
            stats["loss_ha"], stats["gain_ha"] = round(loss * ha, 2), round(gain * ha, 2)
        return stats
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en change_detection: {exc}")
        return {"error": f"Falló la detección de cambios: {exc}"}


@mcp.tool()
async def change_detection(
    before_path: str, after_path: str, output_path: str = "", threshold: float = 0.1
) -> dict[str, Any]:
    """Detecta cambios entre dos fechas de un mismo índice/banda (mismo tamaño de grilla).

    Calcula diferencia = después - antes y clasifica: pérdida (< -threshold), sin cambio
    y ganancia (> threshold). Guarda un GeoTIFF de 2 bandas (diferencia y clase) y
    devuelve % de pérdida/ganancia (y hectáreas si el CRS es proyectado). Típico:
    NDVI de dos años -> deforestación/regeneración; NDWI -> cambios de agua.
    """
    return await asyncio.to_thread(_change_detection_impl, before_path, after_path, output_path, threshold)


if __name__ == "__main__":
    mcp.run(transport="stdio")
