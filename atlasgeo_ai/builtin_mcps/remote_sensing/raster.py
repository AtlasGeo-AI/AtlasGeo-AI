# ==============================================================================
# SCRIPT_ID: remote_sensing_raster
# DESCRIPTION: Parte de procesamiento del servidor remote_sensing: lectura y
#   escritura de GeoTIFF/COG, recorte y descarga recortada, máscaras de nubes
#   (SCL, QA_PIXEL, Fmask) y mosaico.
# INPUTS: {"input_path": "str ruta o URL COG", "bbox": "list[float]"}
# OUTPUTS: {"dict": "ruta del GeoTIFF generado y sus estadísticas"}
# DEPENDENCIES: [rasterio>=1.3.0, numpy>=1.26.0]
# EPSG_TARGET: dynamic (el CRS de las bandas de entrada)
# ==============================================================================
"""Procesamiento ráster local (rasterio + numpy). Se importa al arrancar el servidor, en el hilo principal."""

from __future__ import annotations

import contextlib
import math
import os
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data
from atlasgeo_ai.builtin_mcps.remote_sensing.catalog import _download_pool, _remote_error, _sign_pc_href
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

log = get_logger("remote-sensing-mcp", server_name="remote_sensing")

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

_RASTERIO_ERROR = "Falta instalar 'rasterio'. Instala el extra de teledetección: `atlasgeo install extras remote_sensing`."
_NUMPY_ERROR = "Falta instalar 'numpy'. Instala el extra de teledetección: `atlasgeo install extras remote_sensing`."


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


# Claves que un COG de entrada deja en el perfil y no valen para un GeoTIFF de salida sin teselas.
_COG_PROFILE_KEYS = ("photometric", "blockxsize", "blockysize", "tiled")


def _write_tif(path: str, profile: dict[str, Any], bands: list[Any], descriptions: list[str] | None = None,
               **updates: Any) -> None:
    """Escribe `bands` (arrays 2D) como GeoTIFF en `path`, de forma atómica y creando la carpeta."""
    profile = {k: v for k, v in profile.items() if k not in _COG_PROFILE_KEYS}
    profile.update(driver="GTiff", count=len(bands), **updates)
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with _atomic_tif(path) as part, rasterio.open(part, "w", **profile) as dst:
        for i, band in enumerate(bands, start=1):
            dst.write(band, i)
        for i, text in enumerate(descriptions or [], start=1):
            dst.set_band_description(i, text)


@contextlib.contextmanager
def _atomic_tif(path: str):
    """Ruta `.part` para escribir y mover a `path` solo si todo salio bien (sin salidas truncadas ni pisar la previa)."""
    part = path + ".part"
    try:
        yield part
        os.replace(part, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(part)
        raise


def _open_raster(path: str) -> Any:
    """`rasterio.open` firmando antes las URLs de Planetary Computer sin firma (si no, Azure responde 409)."""
    return rasterio.open(_sign_pc_href(path))


_REMOTE_PREFIXES = ("http://", "https://", "s3://", "/vsicurl/")


def _is_readable(path: str) -> bool:
    return os.path.isfile(path) or path.startswith(_REMOTE_PREFIXES)


def _deps_error() -> str | None:
    if not _RASTERIO_AVAILABLE:
        return _RASTERIO_ERROR
    if not _NUMPY_AVAILABLE:
        return _NUMPY_ERROR
    return None


def _bbox_error(bbox: Any) -> str | None:
    try:
        ok = len(bbox) == 4 and all(math.isfinite(float(v)) for v in bbox) and bbox[0] < bbox[2] and bbox[1] < bbox[3]
    except (TypeError, ValueError):
        ok = False
    return None if ok else "bbox debe ser [minx, miny, maxx, maxy] con min < max y números finitos."


def _bbox_window(src: Any, bbox: list[float], bbox_crs: str) -> Window:
    """Ventana de píxeles enteros que CUBRE el bbox (hacia afuera), recortada al raster.

    Redondear al píxel más cercano pierde la fila/columna del borde y desfasa bandas de 10 m y 20 m recortadas
    con el mismo bbox (columna NoData en el índice); cubriendo hacia afuera la banda gruesa contiene a la fina."""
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
    """Lee un raster (local o URL COG) y escribe un GeoTIFF; con bbox solo baja esa ventana. La escritura es
    atómica: un corte no deja un .tif a medias que `overwrite=false` tomaría luego por bueno."""
    with _open_raster(src_path) as src:
        window = Window(0, 0, src.width, src.height) if bbox is None else _bbox_window(src, bbox, bbox_crs)
        data = src.read(window=window)
        profile = src.profile.copy()
        transform = window_transform(window, src.transform)
    _write_tif(out_path, profile, list(data), height=int(window.height), width=int(window.width),
               transform=transform, compress="deflate")
    return {"output_path": out_path, "shape": [int(window.height), int(window.width)],
            "size_bytes": os.path.getsize(out_path)}


def _clip_raster_impl(
    input_path: str, output_path: str, bbox: list[float], bbox_crs: str = "EPSG:4326"
) -> dict[str, Any]:
    err = _deps_error()
    if err:
        return {"error": "No se puede recortar el raster. " + err}
    if _bbox_error(bbox):
        return {"error": _bbox_error(bbox)}
    if not _is_readable(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_path(input_path, output_path):
        return {"error": "output_path no puede ser el archivo de entrada (nunca se sobrescriben originales)."}
    try:
        return {"input_path": input_path, "bbox": bbox, "bbox_crs": bbox_crs,
                **_clip_to_bbox(input_path, output_path, bbox, bbox_crs)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en clip_raster({input_path}): {exc}")
        return {"error": f"Falló el recorte: {_remote_error(exc, input_path)}"}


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
    if bbox is not None and _bbox_error(bbox):
        return {"error": _bbox_error(bbox)}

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
        out["next_step"] = ("bandas en la misma grilla (mismo bbox). Para índices usa la calculadora ráster del GIS "
                            "(find_tool_for_task) pasando a reflectancia con scale/offset de asset_info "
                            "(skill teledeteccion-optica-preproceso-indices).")
    return out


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
            reprojected = sum(1 for a, b in zip(parts, srcs, strict=True) if a is not b)
            crs = str(first.crs)
        _write_tif(output_path, profile, list(mosaic), height=mosaic.shape[1], width=mosaic.shape[2],
                   transform=transform, nodata=nd, compress="deflate")
        return {"output_path": output_path, "inputs": len(input_paths), "reprojected_inputs": reprojected,
                "crs": crs, "shape": [int(mosaic.shape[1]), int(mosaic.shape[2])]}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[remote_sensing] error en merge_rasters: {exc}")
        return {"error": f"Falló la unión: {exc}"}


_SCL_MASK_DEFAULT = SCL_MASK_CLASSES  # sombra, nube media/alta, cirro (igual que gee_*)


# Capas de calidad por BITS (cada bit es una condición): qué bits se enmascaran por defecto.
_QA_PIXEL_BITS = [1, 2, 3, 4]   # Landsat C2 QA_PIXEL: nube dilatada, cirro, nube, sombra (5 = nieve, 7 = agua)
# HLS v2.0 Fmask: bit 0 (cirro) reservado y sin uso; 1 nube, 2 adyacente a nube/sombra, 3 sombra (4 nieve, 5 agua).
_FMASK_BITS = [1, 2, 3]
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
        _write_tif(output_path, profile, [out], dtype="float32", nodata=float("nan"))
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


