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
import contextlib
import math
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data
from atlasgeo_ai.paths import user_home
from atlasgeo_ai.tools.gee_recipes import SCL_MASK_CLASSES

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) rompen rasterio: usar sus datos propios.
use_bundled_geo_data()

# Lecturas remotas (COG por /vsicurl): sin estos tiempos GDAL espera SIN LIMITE una respuesta que no llega y
# cuelga el hilo para siempre. Solo son valores por defecto: el usuario los puede fijar en su entorno.
for _k, _v in (("GDAL_HTTP_TIMEOUT", "60"), ("GDAL_HTTP_CONNECTTIMEOUT", "20"), ("GDAL_HTTP_MAX_RETRY", "3"),
               ("GDAL_HTTP_RETRY_DELAY", "2"),
               # Un COG por /vsicurl no necesita listar el "directorio" remoto al abrirlo (peticiones extra y 404).
               ("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR"), ("VSI_CACHE", "TRUE")):
    os.environ.setdefault(_k, _v)
# Assets `s3://` de buckets PUBLICOS (p. ej. Copernicus DEM en earth-search): sin credenciales GDAL los rechaza
# salvo que se le diga que no firme. Si el usuario tiene credenciales AWS configuradas, no se toca nada.
if not (os.environ.get("AWS_ACCESS_KEY_ID") or os.environ.get("AWS_PROFILE")
        or os.path.isfile(os.path.join(os.path.expanduser("~"), ".aws", "credentials"))):
    os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
STAC_TIMEOUT_S = 30.0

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

    # Se importan AQUI (hilo principal) y no perezosamente dentro de asyncio.to_thread: la primera carga
    # de estas extensiones C desde un hilo del pool puede colgar la DLL (mismo problema que en gee).
    import rasterio.enums
    import rasterio.merge
    import rasterio.warp
    import rasterio.windows
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform

    _RASTERIO_AVAILABLE = True
except ImportError:  # pragma: no cover
    rasterio = None  # type: ignore[assignment]
    _RASTERIO_AVAILABLE = False


_PYSTAC_ERROR = "Falta instalar 'pystac-client'. Instala el extra de teledetección: `atlasgeo install extras remote_sensing`."
_RASTERIO_ERROR = "Falta instalar 'rasterio'. Instala el extra de teledetección: `atlasgeo install extras remote_sensing`."
_NUMPY_ERROR = "Falta instalar 'numpy'. Instala el extra de teledetección: `atlasgeo install extras remote_sensing`."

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
    """Blobs de Azure (donde vive Planetary Computer) sin firma SAS. Se mira el HOST (no el texto de la URL): un
    catalogo STAC ajeno no debe poder pedir un token para `https://otro.com/x.blob.core.windows.net`."""
    if not (isinstance(href, str) and href.startswith("https://") and "sig=" not in href):
        return False
    import urllib.parse

    try:
        host = (urllib.parse.urlsplit(href).hostname or "").lower()
    except ValueError:
        return False
    return host.endswith(".blob.core.windows.net")


def _same_path(a: str, b: str) -> bool:
    """¿Misma ruta local? (mayusculas en Windows, enlaces simbolicos y `..` incluidos.)"""
    if not a or not b or a.startswith(_REMOTE_PREFIXES) or b.startswith(_REMOTE_PREFIXES):
        return False
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    norm = lambda p: os.path.normcase(os.path.realpath(os.path.abspath(p)))  # noqa: E731
    return norm(a) == norm(b)


@contextlib.contextmanager
def _atomic_tif(path: str):
    """Ruta `.part` para escribir y mover a `path` solo si todo salio bien (sin salidas truncadas ni pisar la previa)."""
    part = path + ".part"
    try:
        yield part
        os.replace(part, path)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise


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


def _open_raster(path: str) -> Any:
    """`rasterio.open` firmando antes las URLs de Planetary Computer sin firma (si no, Azure responde 409)."""
    return rasterio.open(_sign_pc_href(path))


# Buckets de AWS de pago por solicitante: sin cuenta de AWS no se pueden leer; la misma escena suele estar
# gratis en Planetary Computer.
_REQUESTER_PAYS_BUCKETS = ("usgs-landsat", "sentinel-s1-l1c", "sentinel-s2-l1c", "sentinel-s2-l2a")
_REQUESTER_PAYS_NOTE = ("los assets están en un bucket de AWS de pago por solicitante (requester-pays): "
                        "busca la misma escena con stac_url='planetary-computer'")


def _is_requester_pays(href: str) -> bool:
    return isinstance(href, str) and href.startswith("s3://") and href[5:].split("/")[0] in _REQUESTER_PAYS_BUCKETS


def _remote_error(exc: Exception, href: str) -> str:
    """Mensaje de error de lectura remota, con la salida práctica cuando el bucket es de pago."""
    msg = str(exc)
    if _is_requester_pays(href) or (href.startswith("s3://") and ("AccessDenied" in msg or "403" in msg)):
        return f"{msg} — {_REQUESTER_PAYS_NOTE}."
    return msg


# Colecciones de NIVEL 1 (sin corrección radiométrica/atmosférica): no sirven tal cual para índices.
_LEVEL1_COLLECTIONS = ("landsat-c2-l1", "sentinel-2-l1c", "sentinel-1-grd")
_LEVEL1_NOTE = ("nivel 1 sin calibrar: NO calcules índices con estos valores. Baja la escena COMPLETA con sus "
                "metadatos (download_scene) y haz la calibración radiométrica/atmosférica en ENVI")


def _open_stac(stac_url: str) -> Any:
    """Abre el catalogo con tiempo limite (un servidor que no responde no debe colgar la herramienta)."""
    try:
        return _StacClient.open(stac_url, timeout=STAC_TIMEOUT_S)
    except TypeError:                      # pystac-client sin parametro `timeout`
        return _StacClient.open(stac_url)


@mcp.tool()
async def search_stac(
    bbox: list[float],
    date_start: str,
    date_end: str,
    max_cloud_cover: float | None = 15.0,
    collection: str = "sentinel-2-l2a",
    stac_url: str = DEFAULT_STAC_URL,
    limit: int = 50,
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
    id, fecha, cobertura de nubes y las URLs de sus assets (bandas) y `asset_info` (scale/offset/nodata que declara el
    catálogo: pásalos a `compute_spectral_index`) — usa esas
    URLs como entrada de `download_assets` (recorta al área de interés) y luego
    `compute_spectral_index`.

    `limit` (default 50, máx. 500) acota las escenas devueltas. `assets` = nombres de los
    assets a incluir (p. ej. ["red", "nir", "scl"]); sin él solo van las bandas/datos útiles
    (se omiten miniaturas, previews, tilejson y metadatos); `["*"]` devuelve todos.

    Cada item trae `tile` y `covers_bbox`: si es false el área se sale de esa escena — descarga
    también la escena del tile vecino (misma fecha) y únelas con `merge_rasters`.
    Si trae `needs_calibration` (Landsat nivel 1, Sentinel-2 L1C, Sentinel-1 GRD) NO calcules
    índices: baja la escena completa con `download_scene` y calíbrala en ENVI. Si trae
    `access_note`, esos assets no se pueden leer sin cuenta de AWS: repite en planetary-computer.
    """
    if not _PYSTAC_AVAILABLE:
        return [{"error": "No se puede buscar en STAC. " + _PYSTAC_ERROR}]
    if len(bbox) != 4:
        return [{"error": "bbox debe tener 4 valores: [minx, miny, maxx, maxy]."}]
    return await asyncio.to_thread(
        _search_stac_impl, bbox, date_start, date_end, max_cloud_cover, collection, stac_url, limit, assets
    )


# Assets que no son datos: miniaturas, previsualizaciones, teselas y metadatos (inflan la respuesta del LLM).
_NON_DATA_ROLES = {"thumbnail", "overview", "metadata", "tiles", "preview"}
_NON_DATA_NAMES = {"thumbnail", "rendered_preview", "tilejson", "preview", "overview", "info"}
_NON_DATA_TYPES = ("image/jpeg", "image/png", "image/webp", "application/json", "application/xml", "text/xml")
MAX_STAC_ITEMS = 500


def _is_data_asset(name: str, asset: Any) -> bool:
    if name.lower() in _NON_DATA_NAMES:
        return False
    roles = {str(r).lower() for r in (getattr(asset, "roles", None) or [])}
    if roles & _NON_DATA_ROLES:
        return False
    mtype = str(getattr(asset, "media_type", "") or "").lower()
    return not mtype.startswith(_NON_DATA_TYPES)


def _raster_info(asset: Any, props: dict[str, Any] | None = None) -> dict[str, Any]:
    """scale/offset/nodata/unit de la 1ª banda según la extensión `raster:bands` del asset (si la declara).

    Earth Search entrega los DN de Sentinel-2 con el offset de baseline 04.00 YA restado
    (`earthsearch:boa_offset_applied: true` en el item) pero su `raster:bands` sigue declarando offset=-0.1:
    aplicarlo otra vez lo resta dos veces e infla los índices. En ese caso se devuelve offset=0."""
    extra = getattr(asset, "extra_fields", None) or {}
    bands = extra.get("raster:bands")
    if not (isinstance(bands, list) and bands and isinstance(bands[0], dict)):
        return {}
    info = {k: bands[0][k] for k in ("scale", "offset", "nodata", "unit") if bands[0].get(k) is not None}
    if info.get("offset") and (props or {}).get("earthsearch:boa_offset_applied") is True:
        info["offset"] = 0.0
        info["offset_note"] = "ya aplicado por el catálogo: no lo restes otra vez"
    return info


def _point_in_ring(x: float, y: float, ring: Any) -> bool:
    """Punto dentro de un anillo [[x, y], ...] (ray casting; el borde cuenta como dentro con una tolerancia mínima)."""
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _footprint_covers(geometry: Any, bbox: list[float]) -> bool | None:
    """¿La huella real (Polygon/MultiPolygon del item) contiene las 4 esquinas del bbox? None si no hay huella
    utilizable. La huella de Landsat es un rombo inclinado: su rectángulo envolvente dice 'cubre' donde no hay datos."""
    try:
        gtype, coords = geometry.get("type"), geometry.get("coordinates")
        polys = [coords] if gtype == "Polygon" else coords if gtype == "MultiPolygon" else None
        if not polys:
            return None
        rings = [p[0] for p in polys if p and len(p[0]) >= 4]
        if not rings:
            return None
        corners = ((bbox[0], bbox[1]), (bbox[0], bbox[3]), (bbox[2], bbox[1]), (bbox[2], bbox[3]))
        return all(any(_point_in_ring(x, y, r) for r in rings) for x, y in corners)
    except (AttributeError, TypeError, IndexError, ValueError, ZeroDivisionError):
        return None


def _coverage_info(props: dict[str, Any], item_bbox: Any, bbox: list[float], geometry: Any = None) -> dict[str, Any]:
    """`tile` (cuadrícula de la escena, si el catálogo la declara) y `covers_bbox`: False cuando el área
    pedida se sale de la escena, o sea que hace falta otra escena/tile y `merge_rasters`. Se usa la huella
    real del item si la trae; si no, su rectángulo envolvente."""
    out: dict[str, Any] = {}
    exact = _footprint_covers(geometry, bbox) if geometry and len(bbox) == 4 else None
    tile = props.get("grid:code") or props.get("s2:mgrs_tile")
    if not tile and props.get("landsat:wrs_path") and props.get("landsat:wrs_row"):
        tile = f"WRS2-{props['landsat:wrs_path']}{props['landsat:wrs_row']}"
    if tile:
        out["tile"] = str(tile)
    if exact is not None:
        out["covers_bbox"] = exact
        return out
    try:
        if item_bbox and len(bbox) == 4 and len(item_bbox) in (4, 6):
            ib = [float(v) for v in item_bbox]
            if len(ib) == 6:  # bbox 3D: [minx, miny, minz, maxx, maxy, maxz]
                ib = [ib[0], ib[1], ib[3], ib[4]]
            out["covers_bbox"] = bool(
                ib[0] <= bbox[0] and ib[1] <= bbox[1] and ib[2] >= bbox[2] and ib[3] >= bbox[3])
    except (TypeError, ValueError):
        pass
    return out


def _search_stac_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    max_cloud_cover: float | None,
    collection: str,
    stac_url: str,
    limit: int = 50,
    assets: list[str] | None = None,
) -> list[dict[str, Any]]:
    stac_url = _resolve_stac_url(stac_url)
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 50
    limit = 50 if limit <= 0 else min(limit, MAX_STAC_ITEMS)
    use_cloud = max_cloud_cover is not None and not collection.lower().startswith(_NO_CLOUD_PREFIXES)
    try:
        client = _open_stac(stac_url)
        kwargs: dict[str, Any] = {}
        if use_cloud:
            kwargs["query"] = {"eo:cloud_cover": {"lt": max_cloud_cover}}
        search = client.search(
            collections=[collection],
            bbox=bbox,
            datetime=f"{date_start}/{date_end}",
            max_items=limit,
            **kwargs,
        )
        items = []
        for it in search.items():
            items.append(it)
            if len(items) >= limit:
                break
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error consultando STAC ({stac_url}): {exc}")
        return [{"error": f"No se pudo consultar el catálogo STAC en '{stac_url}': {exc}"}]

    wanted = {a.lower() for a in assets} if assets else None
    planetary = _is_planetary(stac_url)
    level1 = collection.strip().lower() in _LEVEL1_COLLECTIONS
    results: list[dict[str, Any]] = []
    for item in items:
        props = item.properties or {}
        out_assets: dict[str, str] = {}
        asset_info: dict[str, dict[str, Any]] = {}
        for name, asset in item.assets.items():
            if wanted is not None and "*" not in wanted:
                if name.lower() not in wanted:
                    continue
            elif wanted is None and not _is_data_asset(name, asset):
                continue
            # El token se cachea por contenedor: una sola consulta de firma por catalogo/contenedor.
            out_assets[name] = _sign_pc_href(asset.href) if planetary else asset.href
            info = _raster_info(asset, props)
            if info:
                asset_info[name] = info
        results.append(
            {
                "id": item.id,
                "collection": item.collection_id,
                # Compuestos (MODIS de 16 días...) no tienen `datetime`, sino un intervalo.
                "datetime": props.get("datetime") or props.get("start_datetime"),
                "cloud_cover": props.get("eo:cloud_cover"),
                "platform": props.get("platform"),
                "bbox": item.bbox,
                **_coverage_info(props, item.bbox, bbox, getattr(item, "geometry", None)),
                **({"needs_calibration": _LEVEL1_NOTE} if level1 else {}),
                **({"access_note": _REQUESTER_PAYS_NOTE}
                   if any(_is_requester_pays(h) for h in out_assets.values()) else {}),
                "assets": out_assets,
                # scale/offset/nodata declarados por el catalogo (raster:bands): pasalos a compute_spectral_index.
                "asset_info": asset_info,
            }
        )
    log.info(f"[remote_sensing] search_stac({collection}, {stac_url}) -> {len(results)} items (limite {limit})")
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
        client = _open_stac(stac_url)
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
    if not _is_readable(red_band_path):
        return {"error": f"No existe el archivo: {red_band_path}"}
    if not _is_readable(nir_band_path):
        return {"error": f"No existe el archivo: {nir_band_path}"}

    out_path = output_path or _default_index_output(red_band_path, idx)
    # Misma ruta que compute_spectral_index: respeta NoData, comprueba la grilla y maneja bien los 0.
    return await asyncio.to_thread(
        _compute_spectral_index_impl, idx, {"red": red_band_path, "nir": nir_band_path}, out_path,
        scale, offset, nodata, bbox, bbox_crs,
    )


def _default_index_output(band_path: str, index: str) -> str:
    """`<banda>_<indice>.tif` junto al archivo local; para URLs/rutas remotas va a ~/.atlasgeo/remote_sensing/
    (antes caia en el directorio de trabajo del proceso, que puede ser cualquier sitio)."""
    if os.path.isfile(band_path):
        base, _ext = os.path.splitext(band_path)
        return f"{base}_{index}.tif"
    clean = band_path.split("?")[0].rstrip("/")
    stem = os.path.splitext(os.path.basename(clean))[0] or "band"
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in stem)[:80] or "band"
    return str(user_home() / "remote_sensing" / f"{stem}_{index}.tif")


# ------------------------------------------------------------------------------
# F4: índices con más bandas, descarga recortada, recorte y detección de cambios.
# Cada tool delega en una función plana `_xxx_impl` (sin async/MCP) para poder
# probarla y reutilizarla sin levantar el servidor.
# ------------------------------------------------------------------------------

_DOWNLOAD_WORKERS = 4
# Índice calculado directo sobre URLs COG sin bbox: más allá de esto se bajaría la escena casi entera
# (un tile Sentinel-2 de 10 m son 120 M de píxeles por banda, ~0.5 GB en float32).
_MAX_REMOTE_PIXELS = 25_000_000
_REMOTE_PREFIXES = ("http://", "https://", "s3://", "/vsicurl/")
_DOWNLOAD_POOL: ThreadPoolExecutor | None = None


def _download_pool() -> ThreadPoolExecutor:
    """Pool UNICO y persistente para las descargas. No se crea uno por llamada: al morir un hilo que uso
    GDAL/curl, Windows limpia sus handles de curl dentro del cierre del hilo; si quedo una resolucion DNS
    fallida a medias, ese cierre se bloquea con el loader lock tomado y ya no arranca NINGUN hilo nuevo
    (el servidor deja de responder). Con hilos que no mueren entre llamadas eso no ocurre."""
    global _DOWNLOAD_POOL
    if _DOWNLOAD_POOL is None:
        _DOWNLOAD_POOL = ThreadPoolExecutor(max_workers=_DOWNLOAD_WORKERS, thread_name_prefix="rs-download")
    return _DOWNLOAD_POOL

def _nd(a: "np.ndarray", b: "np.ndarray") -> "np.ndarray":
    return (a - b) / (a + b)


# nombre -> (bandas requeridas, función sobre arrays float32 por nombre de banda)
_INDEX_SPECS: dict[str, tuple[tuple[str, ...], Callable[[dict[str, Any]], Any]]] = {
    "ndvi": (("nir", "red"), lambda b: _nd(b["nir"], b["red"])),
    "savi": (("nir", "red"), lambda b: ((b["nir"] - b["red"]) / (b["nir"] + b["red"] + 0.5)) * 1.5),
    "ndwi": (("green", "nir"), lambda b: _nd(b["green"], b["nir"])),
    "mndwi": (("green", "swir"), lambda b: _nd(b["green"], b["swir"])),
    "ndmi": (("nir", "swir"), lambda b: _nd(b["nir"], b["swir"])),
    "nbr": (("nir", "swir2"), lambda b: _nd(b["nir"], b["swir2"])),     # NBR = NIR vs SWIR2 (ndmi usa SWIR1)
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
        result = formula(bands)
    # Rango fisico: ND en [-1, 1], EVI acotado a [-1, 1] (valores fuera son artefactos de denominador ~0),
    # SAVI en [-1.5, 1.5].
    lim = 1.5 if index == "savi" else 1.0
    return np.where(np.isfinite(result), np.clip(result, -lim, lim), np.nan)


def _not_alignable(src: Any, ref: Any) -> str | None:
    """None si `src` se puede remuestrear a la grilla de `ref` (misma zona y extensión, otra resolución);
    si no, el motivo. Misma resolución con otra forma = otra zona: no se adivina."""
    if src.crs != ref.crs:
        return "Tienen distinto CRS: reproyéctalas antes (clip_raster / gdalwarp)."
    if abs(abs(src.transform.a) - abs(ref.transform.a)) < 1e-9 * max(abs(ref.transform.a), 1.0):
        return "Misma resolución pero distinta extensión: recórtalas con clip_raster usando el mismo bbox."
    tol = max(abs(src.transform.a), abs(ref.transform.a))
    if any(abs(x - y) > tol for x, y in zip(src.bounds, ref.bounds)):
        return "Cubren extensiones distintas: recórtalas con clip_raster usando el mismo bbox."
    return None


def _compute_spectral_index_impl(
    index: str,
    bands: dict[str, str],
    output_path: str = "",
    scale: float = 1.0,
    offset: float = 0.0,
    nodata: float | None = None,
    bbox: list[float] | None = None,
    bbox_crs: str = "EPSG:4326",
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede calcular el índice. " + err}
    if bbox is not None and _bbox_error(bbox):
        return {"error": _bbox_error(bbox)}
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
    if not (math.isfinite(scale) and scale != 0 and math.isfinite(offset)):
        return {"error": "scale debe ser un número finito distinto de 0 y offset finito."}
    if output_path and any(_same_path(output_path, bands[n]) for n in required):
        return {"error": "output_path no puede ser una de las bandas de entrada (nunca se sobrescriben originales)."}

    try:
        arrays: dict[str, Any] = {}
        masks: list[Any] = []  # True donde la banda es NoData: ahi el indice es NoData
        resampled: list[str] = []
        with contextlib.ExitStack() as stack:
            srcs = {n: stack.enter_context(_open_raster(bands[n])) for n in required}
            # Referencia = la banda más fina (SWIR/red-edge de Sentinel-2 son de 20 m; RGB/NIR de 10 m).
            ref_name = min(required, key=lambda n: abs(srcs[n].transform.a))
            ref = srcs[ref_name]
            # Grilla de salida: la de la banda de referencia, o solo la ventana del bbox (con una URL COG
            # así se lee esa ventana y no la escena entera).
            window = _bbox_window(ref, bbox, bbox_crs) if bbox is not None else None
            out_transform = window_transform(window, ref.transform) if window is not None else ref.transform
            out_h = int(window.height) if window is not None else ref.height
            out_w = int(window.width) if window is not None else ref.width
            remote = [n for n in required if bands[n].startswith(_REMOTE_PREFIXES)]
            if remote and out_h * out_w > _MAX_REMOTE_PIXELS:
                return {"error": (
                    f"Las bandas {remote} son URLs remotas y se leerían {out_h}x{out_w} píxeles (escena casi "
                    "completa). Pasa `bbox` con el área de interés, o descárgalas antes con download_assets.")}
            for name in required:
                src = srcs[name]
                win = window
                if name != ref_name and (src.height, src.width) != (ref.height, ref.width):
                    why = _not_alignable(src, ref)
                    if why:
                        shapes = {n: (s.height, s.width) for n, s in srcs.items()}
                        return {"error": f"Las bandas tienen tamaños distintos: {shapes}. {why}"}
                    src = stack.enter_context(WarpedVRT(
                        src, crs=ref.crs, transform=out_transform, width=out_w, height=out_h,
                        resampling=Resampling.nearest, add_alpha=True))
                    win = None  # el VRT ya está en la grilla de salida
                    resampled.append(name)
                raw = src.read(1, window=win)
                bad = src.read_masks(1, window=win) == 0
                if nodata is not None:
                    bad = bad | (raw == nodata)
                refl = raw.astype("float32") * scale + offset
                if offset < 0:
                    # Con el offset de baseline 04.00 los DN < 1000 dan reflectancia negativa (sin sentido
                    # fisico): se llevan a 0, si no (nir-red)/(nir+red) explota cerca de denominador 0.
                    refl = np.maximum(refl, 0.0)
                arrays[name] = refl
                masks.append(bad)
            profile = ref.profile.copy()
            profile.update(height=out_h, width=out_w, transform=out_transform)
        invalid = np.logical_or.reduce(masks)

        # EVI y SAVI llevan constantes pensadas para reflectancia 0-1: con DN crudos (miles) el resultado sale
        # mal SIN error. Los de diferencia normalizada no dependen de la escala (sí del offset).
        warning = None
        if idx in ("evi", "savi") and (~invalid).any():
            top = max(float(np.median(a[~invalid])) for a in arrays.values())
            if top > 1.5:
                warning = (
                    f"Las bandas parecen DN sin escalar (mediana ~{top:.0f}) y {idx.upper()} necesita reflectancia "
                    "0-1: repite con scale (y offset) de asset_info, p. ej. scale=0.0001 en Sentinel-2.")

        result = _evaluate_index(idx, arrays).astype("float32")
        result = np.where(np.isfinite(result) & ~invalid, result, np.nan).astype("float32")

        out_path = output_path or _default_index_output(bands[required[0]], idx)
        profile.update(dtype="float32", count=1, nodata=float("nan"), driver="GTiff")
        for key in ("photometric", "blockxsize", "blockysize", "tiled"):
            profile.pop(key, None)  # heredados del COG de entrada; sin tiled=YES GDAL avisa y los ignora
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        with _atomic_tif(out_path) as part:
            with rasterio.open(part, "w", **profile) as dst:
                dst.write(result, 1)

        valid = result[~np.isnan(result)]
        return {
            **({"warning": warning} if warning else {}),
            "index": idx,
            "bands_used": {n: bands[n] for n in required},
            "output_path": out_path,
            "resampled_bands": resampled,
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
    offset=-0.1 en planetary-computer, pero offset=0 en earth-search (ya lo entrega restado). Los píxeles NoData (máscara o valor declarado en
    el archivo) salen como NoData y NO reciben scale/offset; si el archivo no declara NoData,
    indícalo con `nodata` (en Sentinel-2 es 0). `bbox` (en `bbox_crs`, default WGS84) limita el
    cálculo a esa área: con URLs COG lee solo esa ventana (sin él se rechaza si es la escena entera).
    Si la salida trae `warning`, las bandas parecían DN sin escalar: repite con `scale`.
    """
    return await asyncio.to_thread(
        _compute_spectral_index_impl, index, bands, output_path, scale, offset, nodata, bbox, bbox_crs)


def _bbox_error(bbox: Any) -> str | None:
    try:
        ok = len(bbox) == 4 and all(math.isfinite(float(v)) for v in bbox) and bbox[0] < bbox[2] and bbox[1] < bbox[3]
    except (TypeError, ValueError):
        ok = False
    return None if ok else "bbox debe ser [minx, miny, maxx, maxy] con min < max y números finitos."


def _bbox_window(src: Any, bbox: list[float], bbox_crs: str) -> "Window":
    """Ventana de píxeles enteros que CUBRE el bbox (hacia afuera), recortada al raster.

    Antes se redondeaba al píxel más cercano: se podía perder la fila/columna del borde, y dos bandas de
    distinta resolución (10 m y 20 m) recortadas con el mismo bbox quedaban desfasadas, dejando una
    columna NoData en el índice. Cubriendo hacia afuera la banda gruesa siempre contiene a la fina."""
    bounds = transform_bounds(bbox_crs, src.crs, *bbox) if src.crs else tuple(bbox)
    w = src.window(*bounds)
    eps = 1e-6  # un bbox que cae justo en el borde de un píxel no debe crecer un píxel entero
    c0, r0 = math.floor(w.col_off + eps), math.floor(w.row_off + eps)
    c1, r1 = math.ceil(w.col_off + w.width - eps), math.ceil(w.row_off + w.height - eps)
    c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, src.width), min(r1, src.height)
    if c1 - c0 < 1 or r1 - r0 < 1:
        b = src.bounds
        raise ValueError(
            f"el bbox no se solapa con el raster. Extension del raster ({src.crs}): "
            f"[{b.left:.10g}, {b.bottom:.10g}, {b.right:.10g}, {b.top:.10g}]; bbox pedido "
            f"({bbox_crs}): {list(bbox)}")
    return Window(c0, r0, c1 - c0, r1 - r0)


def _clip_to_bbox(src_path: str, out_path: str, bbox: list[float] | None, bbox_crs: str) -> dict[str, Any]:
    """Lee un raster (local o URL COG) y escribe un GeoTIFF; con bbox solo baja esa ventana.
    Escribe a `<salida>.part` y lo renombra al terminar: un corte no deja un .tif a medias que
    `overwrite=false` tomaria luego por bueno."""
    src_path = _sign_pc_href(src_path)  # URLs de Planetary Computer sin firmar (p. ej. pegadas a mano)
    with rasterio.open(src_path) as src:
        if bbox is None:
            window = Window(0, 0, src.width, src.height)
        else:
            window = _bbox_window(src, bbox, bbox_crs)
        data = src.read(window=window)
        profile = src.profile.copy()
        profile.update(
            driver="GTiff", height=int(window.height), width=int(window.width),
            transform=window_transform(window, src.transform), compress="deflate", tiled=False,
        )
        profile.pop("blockxsize", None)
        profile.pop("blockysize", None)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    part = out_path + ".part"
    try:
        with rasterio.open(part, "w", **profile) as dst:
            dst.write(data)
        os.replace(part, out_path)
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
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
    if _same_path(input_path, output_path):
        return {"error": "output_path no puede ser el archivo de entrada (nunca se sobrescriben originales)."}
    if not all(math.isfinite(float(v)) for v in bbox):
        return {"error": "bbox debe contener solo números finitos."}
    try:
        return {"input_path": input_path, "bbox": bbox, "bbox_crs": bbox_crs,
                **_clip_to_bbox(input_path, output_path, bbox, bbox_crs)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en clip_raster({input_path}): {exc}")
        return {"error": f"Falló el recorte: {_remote_error(exc, input_path)}"}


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

    def _one(item: tuple[str, str]) -> tuple[str, dict[str, Any]]:
        name, href = item
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        out_path = os.path.join(output_dir, f"{safe}.tif")
        if os.path.exists(out_path) and not overwrite:
            return name, {"status": "omitido", "output_path": out_path, "note": "ya existe (overwrite=false)"}
        try:
            return name, {"status": "ok", **_clip_to_bbox(href, out_path, bbox, bbox_crs)}
        except Exception as exc:  # noqa: BLE001
            log.error(f"[remote_sensing] descarga de '{name}' falló: {exc}")
            return name, {"status": "error", "error": _remote_error(exc, href)}

    # Las bandas son independientes y casi todo el tiempo es red: unas pocas en paralelo.
    # El pool es del modulo (hilos que NO mueren entre llamadas), ver _download_pool.
    results: dict[str, Any] = dict(_download_pool().map(_one, assets.items()))
    ok = sum(1 for r in results.values() if r["status"] == "ok")
    out: dict[str, Any] = {"output_dir": output_dir, "downloaded": ok, "assets": results}
    if any(r["status"] != "error" for r in results.values()):
        out["next_step"] = ("usa compute_spectral_index con {banda: output_path} (misma grilla garantizada con el "
                            "mismo bbox).")
    return out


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


# ------------------------------------------------------------------------------
# Escena COMPLETA con metadatos (productos de nivel 1 que hay que calibrar fuera).
# ------------------------------------------------------------------------------
_PREVIEW_ROLES = {"thumbnail", "overview", "tiles"}
_PREVIEW_NAMES = {"thumbnail", "rendered_preview", "tilejson", "preview", "overview"}
_METADATA_TYPES = ("application/xml", "text/xml", "application/json", "text/plain")
_SCENE_CHUNK = 1024 * 1024


def _is_metadata_asset(asset: Any) -> bool:
    roles = {str(r).lower() for r in (getattr(asset, "roles", None) or [])}
    return "metadata" in roles or (getattr(asset, "media_type", None) or "").lower().startswith(_METADATA_TYPES)


def _http_url(href: str) -> str:
    """URL descargable por HTTP: `s3://bucket/clave` pasa al endpoint público del bucket y Azure se firma."""
    if href.startswith("s3://"):
        bucket, _, key = href[5:].partition("/")
        return f"https://{bucket}.s3.amazonaws.com/{key}"
    return _sign_pc_href(href)


def _scene_relpaths(hrefs: dict[str, str]) -> dict[str, str]:
    """Ruta local de cada archivo RELATIVA a la carpeta común de la escena, con su nombre original: un
    producto SAFE de Sentinel conserva `measurement/`, `annotation/`... y Landsat queda plano junto a su MTL."""
    import posixpath
    import urllib.parse

    paths = {n: urllib.parse.unquote(urllib.parse.urlsplit(h).path) for n, h in hrefs.items()}
    dirs = [posixpath.dirname(p).split("/") for p in paths.values()]
    common = []
    for parts in zip(*dirs):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    out: dict[str, str] = {}
    for name, p in paths.items():
        rel = [s for s in p.split("/")[len(common):] if s not in ("", ".", "..")]
        out[name] = os.path.join(*rel) if rel else name
    return out


def _remote_size(url: str) -> int | None:
    import urllib.request

    try:
        req = urllib.request.Request(url, method="HEAD")  # noqa: S310 - URL del catálogo STAC
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            size = resp.headers.get("Content-Length")
            return int(size) if size is not None else None
    except Exception:  # noqa: BLE001
        return None


def _fetch_file(url: str, dest: str) -> int:
    """Descarga `url` byte a byte (sin reinterpretar el contenido) a `dest` vía `.part`."""
    import shutil
    import urllib.request

    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    part = dest + ".part"
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, open(part, "wb") as fh:  # noqa: S310
            shutil.copyfileobj(resp, fh, _SCENE_CHUNK)
            expected = resp.headers.get("Content-Length")
        size = os.path.getsize(part)
        if expected is not None and size != int(expected):
            raise OSError(f"descarga incompleta: {size} de {expected} bytes")
        os.replace(part, dest)
        return size
    finally:
        if os.path.exists(part):
            with contextlib.suppress(OSError):
                os.remove(part)


def _download_scene_impl(
    item_id: str,
    collection: str,
    output_dir: str,
    stac_url: str = DEFAULT_STAC_URL,
    assets: list[str] | None = None,
    max_gb: float = 3.0,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not _PYSTAC_AVAILABLE:
        return {"error": "No se puede descargar la escena. " + _PYSTAC_ERROR}
    if not (item_id and collection and output_dir):
        return {"error": "indica item_id, collection (los da search_stac) y output_dir."}
    stac_url = _resolve_stac_url(stac_url)
    try:
        item = _open_stac(stac_url).get_collection(collection).get_item(item_id)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"No se pudo consultar '{collection}' en '{stac_url}': {exc}"}
    if item is None:
        return {"error": f"No existe el item '{item_id}' en la colección '{collection}' de '{stac_url}'."}

    wanted = {a.lower() for a in assets} if assets else None
    chosen: dict[str, Any] = {}
    for name, asset in item.assets.items():
        roles = {str(r).lower() for r in (asset.roles or [])}
        if roles & _PREVIEW_ROLES or name.lower() in _PREVIEW_NAMES:
            continue
        # Los metadatos van SIEMPRE: sin ellos no hay calibración posible.
        if wanted is None or name.lower() in wanted or _is_metadata_asset(asset):
            chosen[name] = asset
    data_names = [n for n, a in chosen.items() if not _is_metadata_asset(a)]
    if wanted and not data_names and not wanted & {n.lower() for n in chosen}:
        return {"error": f"Ningún asset coincide con {sorted(wanted)}. Disponibles: {sorted(item.assets)}"}
    if any(_is_requester_pays(a.href) for a in chosen.values()):
        return {"error": f"No se puede descargar: {_REQUESTER_PAYS_NOTE}."}

    urls = {n: _http_url(a.href) for n, a in chosen.items()}
    rel = _scene_relpaths({n: a.href for n, a in chosen.items()})
    sizes = dict(zip(urls, _download_pool().map(_remote_size, urls.values())))
    total = sum(s or 0 for s in sizes.values())
    mb = lambda b: round((b or 0) / 1e6, 1)  # noqa: E731
    if total > max_gb * 1e9:
        return {"error": (
            f"La escena pesa {total / 1e9:.2f} GB y el límite es max_gb={max_gb}. Sube max_gb o pide solo "
            "algunas bandas con `assets` (los metadatos se incluyen siempre)."),
            "size_mb": {n: mb(s) for n, s in sizes.items() if not _is_metadata_asset(chosen[n])}}

    def _one(name: str) -> tuple[str, dict[str, Any]]:
        dest = os.path.join(output_dir, rel[name])
        if os.path.exists(dest) and not overwrite and sizes[name] in (None, os.path.getsize(dest)):
            return name, {"status": "omitido", "path": dest, "mb": mb(os.path.getsize(dest))}
        try:
            return name, {"status": "ok", "path": dest, "mb": mb(_fetch_file(urls[name], dest))}
        except Exception as exc:  # noqa: BLE001
            log.error(f"[remote_sensing] download_scene '{name}' falló: {exc}")
            return name, {"status": "error", "error": _remote_error(exc, chosen[name].href)}

    files = dict(_download_pool().map(_one, chosen))
    done = {n: f for n, f in files.items() if f["status"] != "error"}
    meta = [f["path"] for n, f in done.items() if _is_metadata_asset(chosen[n])]
    out: dict[str, Any] = {
        "item_id": item_id, "output_dir": output_dir,
        "downloaded": sum(1 for f in files.values() if f["status"] == "ok"),
        "total_mb": round(sum(f["mb"] for f in done.values()), 1),
        "bands": {n: f["path"] for n, f in done.items() if not _is_metadata_asset(chosen[n])},
        "metadata_files": meta,
    }
    errors = {n: f["error"] for n, f in files.items() if f["status"] == "error"}
    if errors:
        out["errors"] = errors
    mtl = next((p for p in meta if p.upper().endswith("_MTL.TXT")), None)
    if mtl:
        out["mtl_path"] = mtl
    out["next_step"] = (
        "Archivos originales, sin recortar ni reescalar. Ábrelos en ENVI por su archivo de metadatos "
        "(Landsat: mtl_path, pásalo antes por prepare_landsat_for_envi; Sentinel-1: manifest.safe) y aplica allí "
        "la calibración radiométrica/atmosférica con sus tareas (search_envi_tasks). No inventes coeficientes ni "
        "calcules índices sobre estos valores.")
    return out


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


def _merge_rasters_impl(input_paths: list[str], output_path: str) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede unir. " + err}
    if len(input_paths) < 2:
        return {"error": "indica al menos 2 rasters en 'input_paths'."}
    for p in input_paths:
        if not _is_readable(p):
            return {"error": f"No existe el archivo: {p}"}
        if _same_path(p, output_path):
            return {"error": "output_path no puede ser uno de los rasters de entrada (nunca se sobrescriben originales)."}
    try:
        with contextlib.ExitStack() as stack:
            srcs = [stack.enter_context(_open_raster(p)) for p in input_paths]
            first = srcs[0]
            if len({s.count for s in srcs}) != 1:
                return {"error": "Los rasters tienen distinto número de bandas."}
            # Un mosaico es de la MISMA banda/índice: tipo de dato o resolución distintos delatan que se están
            # mezclando productos (p. ej. un NDVI decimal de 10 m con una banda entera de 30 m).
            if len({s.dtypes[0] for s in srcs}) != 1:
                return {"error": f"Los rasters tienen distinto tipo de dato ({[s.dtypes[0] for s in srcs]}): no son "
                                 "la misma banda/índice. Une solo rasters del mismo producto."}
            for s in srcs[1:]:
                if s.crs == first.crs and abs(abs(s.transform.a) - abs(first.transform.a)) > 0.01 * abs(first.transform.a):
                    return {"error": f"Los rasters tienen distinta resolución ({abs(first.transform.a):g} vs "
                                     f"{abs(s.transform.a):g}): no son la misma banda/sensor. Une solo rasters "
                                     "del mismo producto."}
            # Tiles en otra zona UTM: se llevan al CRS del primero antes de unir.
            parts = [s if s.crs == first.crs else stack.enter_context(
                WarpedVRT(s, crs=first.crs, resampling=Resampling.nearest)) for s in srcs]
            nd = first.nodata
            if nd is None:
                nd = float("nan") if np.issubdtype(np.dtype(first.dtypes[0]), np.floating) else 0
            mosaic, transform = rasterio.merge.merge(parts, nodata=nd)
            profile = first.profile.copy()
            profile.update(driver="GTiff", height=mosaic.shape[1], width=mosaic.shape[2], transform=transform,
                           nodata=nd, compress="deflate", tiled=False)
            profile.pop("blockxsize", None)
            profile.pop("blockysize", None)
            reprojected = sum(1 for a, b in zip(parts, srcs) if a is not b)
            crs = str(first.crs)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_tif(output_path) as part:
            with rasterio.open(part, "w", **profile) as dst:
                dst.write(mosaic)
        return {"output_path": output_path, "inputs": len(input_paths), "reprojected_inputs": reprojected,
                "crs": crs, "shape": [int(mosaic.shape[1]), int(mosaic.shape[2])]}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en merge_rasters: {exc}")
        return {"error": f"Falló la unión: {exc}"}


@mcp.tool()
async def merge_rasters(input_paths: list[str], output_path: str) -> dict[str, Any]:
    """Une (mosaico) varios rasters de la MISMA banda/índice en un GeoTIFF: típico cuando el
    área de interés cruza dos escenas/tiles de Sentinel-2. Los que estén en otro CRS se
    reproyectan al del primero. Donde se solapan gana el primero. Hazlo antes de
    `compute_spectral_index` o `change_detection`."""
    return await asyncio.to_thread(_merge_rasters_impl, input_paths, output_path)


_SCL_MASK_DEFAULT = SCL_MASK_CLASSES  # sombra, nube media/alta, cirro (igual que gee_*)


# Capas de calidad por BITS (cada bit es una condición): qué bits se enmascaran por defecto.
_QA_PIXEL_BITS = [1, 2, 3, 4]   # Landsat C2 QA_PIXEL: nube dilatada, cirro, nube, sombra (5 = nieve, 7 = agua)
_FMASK_BITS = [0, 1, 2, 3]      # HLS Fmask: cirro, nube, adyacente a nube/sombra, sombra (4 = nieve, 5 = agua)
_MASK_TYPES = {"scl": (11, _SCL_MASK_DEFAULT), "qa_pixel": (15, _QA_PIXEL_BITS), "fmask": (7, _FMASK_BITS)}


def _detect_mask_type(dtype: str, values: Any) -> str:
    """SCL (clases 0-11), QA_PIXEL de Landsat (uint16, bits) o Fmask de HLS (uint8, bits) según el archivo."""
    if dtype == "uint16":
        return "qa_pixel"
    return "fmask" if values.size and int(values.max()) > 11 else "scl"


def _apply_cloud_mask_impl(
    band_path: str,
    scl_path: str,
    output_path: str,
    mask_classes: list[int] | None = None,
    mask_type: str = "auto",
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede aplicar la máscara. " + err}
    for label, p in (("band_path", band_path), ("scl_path", scl_path)):
        if not _is_readable(p):
            return {"error": f"No existe {label}: {p}"}
    if _same_path(band_path, output_path) or _same_path(scl_path, output_path):
        return {"error": "output_path no puede ser la banda de entrada (nunca se sobrescriben originales)."}
    kind = (mask_type or "auto").strip().lower()
    if kind != "auto" and kind not in _MASK_TYPES:
        return {"error": f"mask_type '{mask_type}' no soportado. Usa: auto, {', '.join(_MASK_TYPES)}."}
    try:
        with _open_raster(band_path) as b, _open_raster(scl_path) as s:
            data = b.read(1).astype("float32")
            # La capa de calidad puede venir a otra resolución (SCL a 20 m, bandas a 10 m): vecino más cercano.
            scl = s.read(1, out_shape=data.shape, resampling=Resampling.nearest)
            qa_dtype = s.dtypes[0]
            profile = b.profile.copy()
        if kind == "auto":
            kind = _detect_mask_type(qa_dtype, scl)
        top, default = _MASK_TYPES[kind]
        classes = list(mask_classes) if mask_classes else list(default)
        invalid_cls = [c for c in classes if not 0 <= c <= top]
        if invalid_cls:
            what = "Clases SCL" if kind == "scl" else f"Bits de {kind}"
            return {"error": f"{what} invalidas {invalid_cls}: en {kind} van de 0 a {top}."}
        if kind == "scl":
            masked = np.isin(scl, classes)
        else:
            bits = sum(1 << c for c in set(classes))
            masked = (scl.astype("uint16") & bits) != 0
        out = np.where(masked, np.nan, data).astype("float32")
        profile.update(dtype="float32", count=1, nodata=float("nan"), driver="GTiff")
        profile.pop("photometric", None)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with _atomic_tif(output_path) as part:
            with rasterio.open(part, "w", **profile) as dst:
                dst.write(out, 1)
        n = int(masked.size)
        return {
            "output_path": output_path,
            "mask_type": kind,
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


def _change_detection_impl(
    before_path: str, after_path: str, output_path: str = "", threshold: float = 0.1,
    before_scale: float = 1.0, after_scale: float = 1.0,
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede detectar cambios. " + err}
    if not (math.isfinite(threshold) and threshold > 0):
        return {"error": "threshold debe ser > 0."}
    if not all(math.isfinite(s) and s != 0 for s in (before_scale, after_scale)):
        return {"error": "before_scale y after_scale deben ser números finitos distintos de 0."}
    for label, p in (("before_path", before_path), ("after_path", after_path)):
        if not _is_readable(p):
            return {"error": f"No existe {label}: {p}"}
    if output_path and (_same_path(output_path, before_path) or _same_path(output_path, after_path)):
        return {"error": "output_path no puede ser una de las capas de entrada (nunca se sobrescriben originales)."}
    try:
        with _open_raster(before_path) as b, _open_raster(after_path) as a:
            if (b.height, b.width) != (a.height, a.width):
                return {"error": f"Las capas tienen tamaños distintos: {(b.height, b.width)} vs "
                                 f"{(a.height, a.width)}. Recórtalas con clip_raster usando el mismo bbox."}
            if (b.crs != a.crs) or not b.transform.almost_equals(a.transform):
                return {"error": "Las dos fechas no comparten CRS/origen/tamaño de píxel (misma forma pero otra "
                                 f"grilla: {b.crs} {tuple(b.bounds)} vs {a.crs} {tuple(a.bounds)}). Comparar "
                                 "píxel a píxel daría cambios falsos: recórtalas con clip_raster usando el mismo bbox."}
            before, after = b.read(1).astype("float32"), a.read(1).astype("float32")
            # NoData (declarado o por mascara) -> NaN: no cuenta como "pérdida" ni "ganancia".
            before[b.read_masks(1) == 0] = np.nan
            after[a.read_masks(1) == 0] = np.nan
            before *= before_scale
            after *= after_scale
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

        out_path = output_path or (
            os.path.splitext(after_path)[0] + "_cambio.tif" if os.path.isfile(after_path)
            else _default_index_output(after_path, "cambio")
        )
        profile.update(dtype="float32", count=2, nodata=float("nan"), driver="GTiff")
        for key in ("photometric", "blockxsize", "blockysize", "tiled"):
            profile.pop(key, None)  # heredados del COG de entrada; sin tiled=YES GDAL avisa y los ignora
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        with _atomic_tif(out_path) as part:
            with rasterio.open(part, "w", **profile) as dst:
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
        # Una capa en enteros escalados (NDVI x10000 de MODIS) contra otra en 0-1 da "cambios" enormes y falsos.
        if n:
            mb, ma = float(np.nanmedian(np.abs(before[valid]))), float(np.nanmedian(np.abs(after[valid])))
            if min(mb, ma) > 0 and max(mb, ma) / min(mb, ma) > 50:
                stats = {"warning": (
                    f"Las dos capas parecen estar en unidades distintas (medianas {mb:.4g} y {ma:.4g}): el resultado "
                    "no es fiable. Llévalas a la misma escala con before_scale/after_scale (p. ej. 0.0001)."), **stats}
        return stats
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en change_detection: {exc}")
        return {"error": f"Falló la detección de cambios: {exc}"}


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
