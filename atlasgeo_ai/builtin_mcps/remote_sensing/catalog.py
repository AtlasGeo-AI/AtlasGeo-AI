# ==============================================================================
# SCRIPT_ID: remote_sensing_catalog
# DESCRIPTION: Parte de red del servidor remote_sensing: catálogos STAC (alias,
#   firma de Planetary Computer, buckets de pago, nivel 1), búsqueda de escenas,
#   listado de colecciones y descarga de la escena completa con sus metadatos.
# INPUTS: {"bbox": "list[float] WGS84", "stac_url": "str alias o URL", "item_id": "str"}
# OUTPUTS: {"list[dict]/dict": "items STAC o archivos descargados"}
# DEPENDENCIES: [pystac-client>=0.8.0]
# EPSG_TARGET: 4326 (bbox de búsqueda)
# ==============================================================================
"""Catálogos STAC: búsqueda, firma de URLs y descarga de escenas completas (sin rasterio)."""

from __future__ import annotations

import contextlib
import json
import os
import posixpath
import shutil
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger

log = get_logger("remote-sensing-mcp", server_name="remote_sensing")

try:
    from pystac_client import Client as _StacClient

    _PYSTAC_AVAILABLE = True
except ImportError:  # pragma: no cover
    _StacClient = None  # type: ignore[assignment]
    _PYSTAC_AVAILABLE = False

STAC_TIMEOUT_S = 30.0

_PYSTAC_ERROR = "Falta instalar 'pystac-client'. Instala el extra de teledetección: `atlasgeo install extras remote_sensing`."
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
MAX_STAC_ITEMS = 500
DEFAULT_STAC_LIMIT = 50
_NO_CLOUD_PREFIXES = ("modis", "sentinel-1", "sentinel-3", "sentinel-5p", "cop-dem", "nasadem", "alos-dem", "naip", "aster")


# Token de lectura (SAS) de Planetary Computer por contenedor de Azure: anonimo y gratuito; dura ~45 min.
_PC_TOKEN_TTL_S = 20 * 60
_pc_token_cache: dict[str, tuple[float, str]] = {}


def _resolve_stac_url(stac_url: str) -> str:
    """Acepta un alias (`earth-search`, `planetary-computer`, `pc`) o una URL completa."""
    return STAC_CATALOGS.get((stac_url or "").strip().lower(), (stac_url or "").strip() or DEFAULT_STAC_URL)


def _is_planetary(stac_url: str) -> bool:
    return "planetarycomputer.microsoft.com" in stac_url


def _http_get_json(url: str, timeout: float = 20.0) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - URL fija de Planetary Computer
        return json.loads(resp.read().decode("utf-8"))


def _append_query(href: str, token: str) -> str:
    return href + ("&" if "?" in href else "?") + token


def _needs_pc_signing(href: str) -> bool:
    """Blobs de Azure (donde vive Planetary Computer) sin firma SAS. Se mira el HOST (no el texto de la URL): un
    catalogo STAC ajeno no debe poder pedir un token para `https://otro.com/x.blob.core.windows.net`."""
    if not (isinstance(href, str) and href.startswith("https://") and "sig=" not in href):
        return False
    try:
        host = (urllib.parse.urlsplit(href).hostname or "").lower()
    except ValueError:
        return False
    return host.endswith(".blob.core.windows.net")


def _pc_token_for(href: str) -> str | None:
    """Token SAS del contenedor de Azure de `href` (cacheado). None si el servicio no responde."""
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


# Buckets de AWS de pago por solicitante: sin cuenta de AWS no se pueden leer; la misma escena suele estar
# gratis en Planetary Computer.
_REQUESTER_PAYS_BUCKETS = ("usgs-landsat", "sentinel-s1-l1c", "sentinel-s2-l1c", "sentinel-s2-l2a")
_REQUESTER_PAYS_NOTE = ("los assets están en un bucket de AWS de pago por solicitante (requester-pays): "
                        "busca la misma escena con stac_url='planetary-computer'")


def _is_requester_pays(href: str) -> bool:
    return isinstance(href, str) and href.startswith("s3://") and href[5:].split("/", 1)[0] in _REQUESTER_PAYS_BUCKETS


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


# Previsualizaciones (nunca son datos) y, en la búsqueda, también los metadatos: inflan la respuesta del LLM.
_PREVIEW_ROLES = {"thumbnail", "overview", "tiles", "preview"}
_PREVIEW_NAMES = {"thumbnail", "rendered_preview", "tilejson", "preview", "overview"}
_NON_DATA_ROLES = _PREVIEW_ROLES | {"metadata"}
_NON_DATA_NAMES = _PREVIEW_NAMES | {"info"}
_NON_DATA_TYPES = ("image/jpeg", "image/png", "image/webp", "application/json", "application/xml", "text/xml")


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
    limit: int = DEFAULT_STAC_LIMIT,
    assets: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not _PYSTAC_AVAILABLE:
        return [{"error": "No se puede buscar en STAC. " + _PYSTAC_ERROR}]
    if len(bbox) != 4:
        return [{"error": "bbox debe tener 4 valores: [minx, miny, maxx, maxy]."}]
    stac_url = _resolve_stac_url(stac_url)
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = DEFAULT_STAC_LIMIT
    limit = DEFAULT_STAC_LIMIT if limit <= 0 else min(limit, MAX_STAC_ITEMS)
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
                "asset_info": asset_info,
            }
        )
    log.info(f"[remote_sensing] search_stac({collection}, {stac_url}) -> {len(results)} items (limite {limit})")
    return results


def _list_stac_collections_impl(stac_url: str = DEFAULT_STAC_URL, query: str = "") -> list[dict[str, Any]]:
    if not _PYSTAC_AVAILABLE:
        return [{"error": "No se puede consultar STAC. " + _PYSTAC_ERROR}]
    stac_url = _resolve_stac_url(stac_url)
    needle = query.strip().lower()
    try:
        cols = list(_open_stac(stac_url).get_collections())
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error listando colecciones STAC ({stac_url}): {exc}")
        return [{"error": f"No se pudo consultar el catálogo STAC en '{stac_url}': {exc}"}]
    return [{"id": c.id, "title": c.title, "description": (c.description or "")[:160]}
            for c in cols if not needle or needle in f"{c.id} {c.title or ''}".lower()]


_DOWNLOAD_WORKERS = 4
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


# ------------------------------------------------------------------------------
# Escena COMPLETA con metadatos (productos de nivel 1 que hay que calibrar fuera).
# ------------------------------------------------------------------------------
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
    paths = {n: urllib.parse.unquote(urllib.parse.urlsplit(h).path) for n, h in hrefs.items()}
    dirs = [posixpath.dirname(p).split("/") for p in paths.values()]
    common = []
    for parts in zip(*dirs, strict=False):  # se corta en la ruta más corta: buscamos el prefijo común
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    out: dict[str, str] = {}
    for name, p in paths.items():
        rel = [s for s in p.split("/")[len(common):] if s not in ("", ".", "..")]
        out[name] = os.path.join(*rel) if rel else name
    return out


def _remote_size(url: str) -> int | None:
    try:
        req = urllib.request.Request(url, method="HEAD")  # noqa: S310 - URL del catálogo STAC
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            size = resp.headers.get("Content-Length")
            return int(size) if size is not None else None
    except Exception:  # noqa: BLE001
        return None


def _fetch_file(url: str, dest: str) -> int:
    """Descarga `url` byte a byte (sin reinterpretar el contenido) a `dest` vía `.part`."""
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
    sizes = dict(zip(urls, _download_pool().map(_remote_size, urls.values()), strict=True))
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
