"""Exportacion unica de Earth Engine: imagenes y tablas al workspace (descarga directa), a Google Drive, a Cloud
Storage o como asset, en todos los formatos que GEE admite. La usan la tool gee_export y el helper `gee.export`
de gee_run_code; las descargas viejas de los scripts (`download_image`, `download_table`) delegan aqui."""

from __future__ import annotations

import contextlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import drive_folders, transfer
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _safe_name
from atlasgeo_ai.tools import gee_exports

DESTINATIONS = ("auto", "local", "drive", "gcs", "asset")
FALLBACK_DRIVE_FOLDER = "AtlasGeo AI"   # si no se pudo preparar AtlasGeo-AI/GEE/<proceso> (p. ej. sin red)
MAX_PIXELS = 1e13
log = logging.getLogger(__name__)
_DESTINATION_ALIASES = {"workspace": "local", "download": "local", "cloud_storage": "gcs", "gs": "gcs"}
_FORMAT_ALIASES = {"geotiff": "tif", "tiff": "tif", "json": "geojson", "shapefile": "shp", "geopackage": "gpkg",
                   "tif_per_band": "tif_zip"}

# formato -> destino -> nombre que espera Earth Engine (None = se resuelve en local). Si un destino no aparece, el
# formato no existe ahi. Los assets no tienen formato.
IMAGE_FORMATS: dict[str, dict[str, str | None]] = {
    "tif": {"local": "GEO_TIFF", "drive": "GeoTIFF", "gcs": "GeoTIFF"},
    "cog": {"local": "GEO_TIFF", "drive": "GeoTIFF", "gcs": "GeoTIFF"},
    "tif_zip": {"local": "ZIPPED_GEO_TIFF"},
    "npy": {"local": "NPY"},
    "tfrecord": {"drive": "TFRecord", "gcs": "TFRecord"},
}
TABLE_FORMATS: dict[str, dict[str, str | None]] = {
    "geojson": {"local": "geojson", "drive": "GeoJSON", "gcs": "GeoJSON"},
    "csv": {"local": "csv", "drive": "CSV", "gcs": "CSV"},
    "kml": {"local": "kml", "drive": "KML", "gcs": "KML"},
    "kmz": {"local": "kmz", "drive": "KMZ", "gcs": "KMZ"},
    "shp": {"local": "shp", "drive": "SHP", "gcs": "SHP"},
    "gpkg": {"local": None},
    "tfrecord": {"drive": "TFRecord", "gcs": "TFRecord"},
}
_LOCAL_EXT = {"tif": ".tif", "cog": ".tif", "tif_zip": ".zip", "npy": ".npy", "geojson": ".geojson", "csv": ".csv",
              "kml": ".kml", "kmz": ".kmz", "shp": ".zip", "gpkg": ".gpkg"}
DEFAULT_FORMAT = {"image": "tif", "table": "geojson"}
# Mensajes de Earth Engine cuando la descarga directa supera su limite: con destino 'auto' se pasa a Drive.
_TOO_LARGE = ("must be less than or equal to", "total request size", "too large", "user memory limit",
              "computation timed out")


class ExportError(ValueError):
    """Parametros de exportacion invalidos (se informan tal cual al LLM)."""


@dataclass
class ExportContext:
    ee: Any
    out_dir: Path
    workspace: str = ""
    project: str = ""
    aoi: Any = None                   # ee.Geometry del AOI de la sesion
    aoi_bbox: list[float] | None = None


def _kind(ctx: ExportContext, obj: Any) -> tuple[str, Any]:
    ee = ctx.ee
    if isinstance(obj, ee.Image):
        return "image", obj
    if isinstance(obj, ee.FeatureCollection):
        return "table", obj
    if isinstance(obj, (ee.Feature, ee.Geometry)):
        return "table", ee.FeatureCollection([ee.Feature(obj) if isinstance(obj, ee.Geometry) else obj])
    if isinstance(obj, ee.ImageCollection):
        raise ExportError("Una coleccion no se exporta como un archivo: reducela a una imagen (.median(), .mosaic(), "
                          ".first()) o exporta cada escena por separado.")
    raise ExportError(f"No se que exportar: {type(obj).__name__}. Pasa un ee.Image, ee.FeatureCollection, "
                      "ee.Feature o ee.Geometry (castea con ee.Image(...) si viene de ee.Algorithms.If).")


def fitting_format(ctx: ExportContext, obj: Any, fmt: str) -> str:
    """`fmt` si sirve para el tipo de `obj` (imagen o tabla); si no, vacio = el formato por defecto de su tipo.
    Permite exportar varios resultados mezclados (imagenes y tablas) con un solo formato elegido."""
    kind, _ = _kind(ctx, obj)
    f = _FORMAT_ALIASES.get(str(fmt or "").strip().lower().lstrip("."), str(fmt or "").strip().lower().lstrip("."))
    return f if f in (IMAGE_FORMATS if kind == "image" else TABLE_FORMATS) else ""


def _normalize(kind: str, destination: str, fmt: str) -> tuple[str, str]:
    dest = str(destination or "auto").strip().lower()
    dest = _DESTINATION_ALIASES.get(dest, dest)
    if dest not in DESTINATIONS:
        raise ExportError(f"destination debe ser uno de {', '.join(DESTINATIONS)}.")
    table = IMAGE_FORMATS if kind == "image" else TABLE_FORMATS
    f = str(fmt or DEFAULT_FORMAT[kind]).strip().lower().lstrip(".")
    f = _FORMAT_ALIASES.get(f, f)
    if dest == "asset":
        return dest, f
    if f not in table:
        what = "imagen" if kind == "image" else "tabla"
        raise ExportError(f"Formato '{fmt}' no valido para una {what}. Validos: {', '.join(table)}.")
    allowed = table[f]
    if dest == "auto":
        dest = "local" if "local" in allowed else "drive"
    if dest not in allowed:
        raise ExportError(f"El formato '{f}' no se puede enviar a '{dest}'. Destinos para {f}: {', '.join(allowed)}.")
    return dest, f


def _local_path(ctx: ExportContext, name: str, fmt: str, overwrite: bool) -> str:
    """Ruta en outputs/gee (`name` ya viene saneado por `export`)."""
    path = ctx.out_dir / f"{name}{_LOCAL_EXT[fmt]}"
    if path.exists() and not overwrite:
        raise ExportError(f"Ya existe {path.name} en outputs/gee. Pide confirmacion al usuario y repite con "
                          "overwrite=true, o usa otro nombre.")
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    return str(path)


def _crs(ctx: ExportContext, crs: str, region: Any) -> tuple[str, int | None]:
    bbox = ctx.aoi_bbox
    if not bbox and str(crs or "").strip().lower() in ("workspace", "utm", "auto"):
        coords = region.bounds().coordinates().getInfo()[0]
        xs, ys = [c[0] for c in coords], [c[1] for c in coords]
        bbox = [min(xs), min(ys), max(xs), max(ys)]
    # El bbox solo se usa con 'workspace'/'utm' (zona UTM del area), y en ese caso ya esta calculado arriba.
    name, epsg, err = transfer._resolve_crs(crs, bbox or [0.0, 0.0, 0.0, 0.0], ctx.workspace)
    if err:
        raise ExportError(err)
    return name, epsg


@dataclass
class Grid:
    """Rejilla de salida de una imagen: region, tamano de pixel y CRS."""

    region: Any
    scale: float
    crs: str
    epsg: int | None


def _image_args(ctx: ExportContext, scale: Any, crs: str, region: Any) -> Grid:
    region = region if region is not None else ctx.aoi
    if region is None:
        raise ExportError("Falta la region: pasa `region` (ee.Geometry) o define el AOI (region/bbox) de la sesion.")
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        scale = 0.0
    if not scale > 0:
        raise ExportError("Indica `scale` en metros (p. ej. 10 para Sentinel-2, 30 para Landsat).")
    crs_name, epsg = _crs(ctx, crs, region)
    return Grid(region, scale, crs_name, epsg)


def _too_large(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(t in msg for t in _TOO_LARGE)


def _start(task: Any, name: str, destination: str, folder: str, fmt: str, kind: str) -> dict[str, Any]:
    task.start()
    gee_exports.record(task.id, name, folder, kind="export", target=destination, file_format=fmt, object=kind)
    return {"status": "exportando", "task_id": task.id, "destination": destination, "format": fmt, "name": name,
            "note": "La tarea sigue en Google: su estado se ve con gee_task_status o en la WebUI (GEE > Exportaciones)."}


def _asset_id(ctx: ExportContext, asset_id: str, name: str) -> str:
    raw = str(asset_id or "").strip() or _safe_name(name)
    if raw.startswith(("projects/", "users/")):
        return raw
    if not ctx.project:
        raise ExportError("No hay proyecto de Earth Engine: indica `asset_id` completo (projects/<proyecto>/assets/...).")
    return f"projects/{ctx.project}/assets/{raw}"


def _check_new_asset(ctx: ExportContext, full_id: str) -> None:
    try:
        ctx.ee.data.getAsset(full_id)
    except Exception:  # noqa: BLE001 - no existe: es lo esperado
        return
    raise ExportError(f"El asset {full_id} ya existe y GEE no lo sobrescribe: usa otro nombre o borralo antes "
                      "(gee_delete_asset, con confirmacion del usuario).")


def export_image_local(image: Any, path: str, fmt: str, grid: Grid) -> dict[str, Any]:
    final, nodata = transfer._finish_image(image)
    params: dict[str, Any] = {"scale": grid.scale, "region": grid.region, "crs": grid.crs,
                              "format": IMAGE_FORMATS[fmt]["local"]}
    if fmt in ("tif", "cog"):
        params["filePerBand"] = False
    got = transfer._download(final.getDownloadURL(params), path)
    if fmt in ("tif", "cog") and got.get("output_path"):
        transfer._finalize_tif(got["output_path"], nodata, grid.epsg)
        got["nodata"] = nodata
        if fmt == "cog":
            _to_cog(got["output_path"])
    return got


def _to_cog(path: str) -> None:
    """GEE no entrega COG por descarga directa: se reescribe el GeoTIFF como Cloud Optimized en el sitio."""
    from rasterio.shutil import copy as rio_copy

    tmp = f"{path}.cog.part"
    try:
        rio_copy(path, tmp, driver="COG", compress="DEFLATE")
        os.replace(tmp, path)
    except BaseException:     # el .part puede pesar tanto como el GeoTIFF: no se deja junto al producto
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def export_table_local(table: Any, path: str, fmt: str) -> dict[str, Any]:
    data = transfer._fetch(table.getDownloadURL(filetype="geojson" if fmt == "gpkg" else TABLE_FORMATS[fmt]["local"]))
    if fmt == "gpkg":
        data = transfer._geojson_to_gpkg_bytes(data, Path(path).stem)
    return transfer._saved(transfer._write_atomic(path, data), path)


def export(
    ctx: ExportContext,
    obj: Any,
    name: str,
    destination: str = "auto",
    fmt: str = "",
    scale: Any = None,
    crs: str = "",
    region: Any = None,
    drive_folder: str = "",
    bucket: str = "",
    asset_id: str = "",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Exporta `obj` (imagen o tabla). 'auto' = descarga directa si el formato lo permite y cabe; si GEE la rechaza
    por tamano, la misma exportacion va a Drive. Devuelve la ruta local o el `task_id` de la tarea en Google."""
    if not str(name or "").strip():
        raise ExportError("Indica `name`: el nombre del archivo, de la tarea o del asset.")
    kind, obj = _kind(ctx, obj)
    requested = str(destination or "auto").strip().lower()
    dest, fmt = _normalize(kind, destination, fmt)
    name = _safe_name(Path(name).stem if Path(name).suffix else name)
    folder = str(drive_folder or "").strip()      # vacio: AtlasGeo-AI/GEE/<name>, se prepara solo si va a Drive
    grid = _image_args(ctx, scale, crs, region) if kind == "image" else None
    if dest == "local":
        path = _local_path(ctx, name, fmt, overwrite)
        try:
            got = export_image_local(obj, path, fmt, grid) if grid else export_table_local(obj, path, fmt)
            return {"status": "ok", "destination": "local", "format": fmt, **got}
        except Exception as exc:  # noqa: BLE001 - con 'auto' un resultado grande sigue por Drive
            formats = IMAGE_FORMATS if kind == "image" else TABLE_FORMATS
            if requested != "auto" or not _too_large(exc) or "drive" not in formats[fmt]:
                raise
            out = _remote(ctx, obj, kind, name, "drive", fmt, folder, bucket, asset_id, grid)
            out["fallback"] = f"No cabia en la descarga directa ({str(exc)[:160]}): se exporto a Drive."
            return out
    return _remote(ctx, obj, kind, name, dest, fmt, folder, bucket, asset_id, grid)


def _remote(ctx: ExportContext, obj: Any, kind: str, name: str, dest: str, fmt: str, folder: str, bucket: str,
            asset_id: str, grid: Grid | None) -> dict[str, Any]:
    ee = ctx.ee
    if dest == "gcs" and not str(bucket or "").strip():
        raise ExportError("Indica `bucket` (Cloud Storage) para exportar a gcs.")
    if dest == "asset":
        full = _asset_id(ctx, asset_id, name)
        _check_new_asset(ctx, full)
        if grid:
            task = ee.batch.Export.image.toAsset(image=obj, description=name, assetId=full, region=grid.region,
                                                 scale=grid.scale, crs=grid.crs, maxPixels=MAX_PIXELS)
        else:
            task = ee.batch.Export.table.toAsset(collection=obj, description=name, assetId=full)
        out = _start(task, name, "asset", "", "asset", kind)
        out["asset_id"] = full
        return out
    note = None
    if dest == "drive" and not folder:
        folder, note = _default_folder(ctx, name)
    target = {"drive": {"folder": folder}, "gcs": {"bucket": str(bucket).strip()}}[dest]
    table = IMAGE_FORMATS if kind == "image" else TABLE_FORMATS
    if grid:
        final, nodata = transfer._finish_image(obj)
        if fmt != "tfrecord":
            target["formatOptions"] = {"noData": nodata, **({"cloudOptimized": True} if fmt == "cog" else {})}
        group = ee.batch.Export.image
        task = (group.toDrive if dest == "drive" else group.toCloudStorage)(
            image=final, description=name, fileNamePrefix=name, region=grid.region, scale=grid.scale, crs=grid.crs,
            maxPixels=MAX_PIXELS, fileFormat=table[fmt][dest], **target,
        )
    else:
        group = ee.batch.Export.table
        task = (group.toDrive if dest == "drive" else group.toCloudStorage)(
            collection=obj, description=name, fileNamePrefix=name, fileFormat=table[fmt][dest], **target,
        )
    out = _start(task, name, dest, folder if dest == "drive" else str(bucket), fmt, kind)
    out["drive_folder" if dest == "drive" else "bucket"] = folder if dest == "drive" else str(bucket).strip()
    if note:
        out["drive_note"] = note
    return out


def _default_folder(ctx: ExportContext, name: str) -> tuple[str, str | None]:
    """Carpeta de Drive de la exportacion sin carpeta pedida: AtlasGeo-AI/GEE/<name>. Si no se puede preparar, la
    exportacion sigue en la carpeta de siempre (no se pierde por un fallo de Drive) y se avisa por que."""
    try:
        return drive_folders.export_folder(transfer._drive_service(ctx.ee), name), None
    except Exception as exc:  # noqa: BLE001 - red, permiso o API de Drive: la exportacion no debe fallar por esto
        log.warning("no se pudo preparar la carpeta de Drive de %s: %s", name, exc)
        return FALLBACK_DRIVE_FOLDER, (f"No se pudo preparar {drive_folders.DRIVE_ROOT_FOLDER}/"
                                       f"{drive_folders.GEE_FOLDER}/{name} en Drive ({str(exc)[:160]}): se exporto "
                                       f"a la carpeta '{FALLBACK_DRIVE_FOLDER}'.")
