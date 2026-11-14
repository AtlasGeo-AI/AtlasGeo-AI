# ==============================================================================
# SCRIPT_ID: lidar_raster_chm
# DESCRIPTION: Modelo de altura del dosel (CHM = DSM - MDT) desde la nube o desde rasters ya generados.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Modelo de altura del dosel (CHM = DSM - MDT) desde la nube o desde rasters ya generados."""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.deps import NODATA, _RASTERIO_AVAILABLE, _RASTERIO_ERROR, _missing_deps, from_origin, log, rasterio
from atlasgeo_ai.builtin_mcps.lidar.core.io import _SAME_FILE_ERROR, _atomic_out, _ensure_parent, _grid_cells_error, _header_cells, _pos, _ram_error, _read_las, _same_file
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import _fill_nodata_nearest


def _chm_from_rasters_impl(dsm_path: str, mdt_path: str, output_path: str, max_height: float = 120.0,
                           vegetation_threshold: float = 2.0) -> dict[str, Any]:
    """CHM = DSM - MDT a partir de los GeoTIFF que ya generó el flujo por zonas (misma rejilla global y resolución):
    no relee la nube. Usa la intersección de ambas extensiones; si las rejillas no coinciden, devuelve error."""
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede generar el CHM (GeoTIFF). " + _RASTERIO_ERROR}
    try:
        from rasterio.windows import Window

        with rasterio.open(dsm_path) as ds, rasterio.open(mdt_path) as dm:
            res = ds.res[0]
            if abs(ds.res[0] - dm.res[0]) > 1e-9 or abs(ds.res[1] - dm.res[1]) > 1e-9:
                return {"error": "El DSM y el MDT tienen distinta resolución: vuelve a procesar ambos con la misma."}
            left, right = max(ds.bounds.left, dm.bounds.left), min(ds.bounds.right, dm.bounds.right)
            bottom, top = max(ds.bounds.bottom, dm.bounds.bottom), min(ds.bounds.top, dm.bounds.top)
            if right <= left or top <= bottom:
                return {"error": "El DSM y el MDT no se solapan."}
            if abs(((ds.bounds.left - dm.bounds.left) / res) % 1) > 1e-3 and abs(((ds.bounds.left - dm.bounds.left) / res) % 1 - 1) > 1e-3:
                return {"error": "El DSM y el MDT no comparten rejilla: vuelve a procesar ambos."}
            cols, rows = int(round((right - left) / res)), int(round((top - bottom) / res))
            win_s = Window(round((left - ds.bounds.left) / res), round((ds.bounds.top - top) / res), cols, rows)
            win_m = Window(round((left - dm.bounds.left) / res), round((dm.bounds.top - top) / res), cols, rows)
            dsm, dtm = ds.read(1, window=win_s, masked=True), dm.read(1, window=win_m, masked=True)
            crs = ds.crs or dm.crs
        nodata = NODATA
        bad = np.ma.getmaskarray(dsm) | np.ma.getmaskarray(dtm)
        chm = np.where(bad, nodata, np.clip(dsm.filled(0) - dtm.filled(0), 0.0, max_height)).astype(np.float32)
        _ensure_parent(output_path)
        with rasterio.open(output_path, "w", driver="GTiff", height=rows, width=cols, count=1, dtype="float32", crs=crs,
                           transform=from_origin(left, top, res, res), nodata=nodata, compress="deflate") as dst:
            dst.write(chm, 1)
        heights = chm[chm != nodata]
        veg = heights[heights >= vegetation_threshold]
        return {
            "output_path": output_path, "resolution": res, "shape": [rows, cols], "source": "raster",
            "height_max": round(float(heights.max()), 3) if heights.size else None,
            "height_mean": round(float(heights.mean()), 3) if heights.size else None,
            "vegetation_threshold_m": vegetation_threshold,
            "vegetation_cover_pct": round(100.0 * veg.size / heights.size, 2) if heights.size else None,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en CHM desde rasters ({dsm_path}, {mdt_path}): {exc}")
        return {"error": f"Falló el CHM desde MDT/DSM: {exc}"}


def _canopy_height_impl(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    max_height: float = 120.0,
    vegetation_threshold: float = 2.0,
) -> dict[str, Any]:
    """Lógica plana de `canopy_height_model` (reutilizable por la WebUI)."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar el CHM. " + " ".join(missing)}
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede generar el CHM (GeoTIFF). " + _RASTERIO_ERROR}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if not _pos(resolution):
        return {"error": "resolution debe ser > 0."}
    big = _grid_cells_error(_header_cells(input_path, resolution), "El CHM")
    if big:
        return {"error": big}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    low = _ram_error(input_path, resolution, "El CHM")
    if low:
        return {"error": low, "suggest_tiled": True}

    try:
        las = _read_las(input_path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)
        z = np.asarray(las.z, dtype=np.float64)
        ground = np.asarray(las.classification) == 2
        if not ground.any():
            return {
                "error": "La nube no tiene puntos de suelo (clase 2): corre classify_ground primero "
                "para poder calcular el modelo de altura del dosel."
            }

        minx, maxy = float(x.min()), float(y.max())
        cols = max(1, int(np.ceil((float(x.max()) - minx) / resolution)))
        rows = max(1, int(np.ceil((maxy - float(y.min())) / resolution)))
        col = np.clip(((x - minx) / resolution).astype(np.int64), 0, cols - 1)
        row = np.clip(((maxy - y) / resolution).astype(np.int64), 0, rows - 1)
        cell = row * cols + col
        nodata = NODATA

        dsm = np.full(rows * cols, nodata, dtype=np.float64)
        np.maximum.at(dsm, cell, z)  # NODATA es menor que cualquier z real

        sums = np.zeros(rows * cols)
        counts = np.zeros(rows * cols, dtype=np.int64)
        np.add.at(sums, cell[ground], z[ground])
        np.add.at(counts, cell[ground], 1)
        dtm = np.full(rows * cols, nodata, dtype=np.float64)
        have = counts > 0
        dtm[have] = sums[have] / counts[have]

        dsm = dsm.reshape(rows, cols)
        dtm = _fill_nodata_nearest(dtm.reshape(rows, cols), nodata)
        valid = (dsm != nodata) & (dtm != nodata)
        chm = np.where(valid, np.clip(dsm - dtm, 0.0, max_height), nodata).astype(np.float32)

        crs = None
        epsg = None
        try:
            crs = las.header.parse_crs()
            if crs is not None:
                epsg = crs.to_epsg()
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[lidar] no se pudo parsear CRS para canopy_height_model: {exc}")

        _ensure_parent(output_path)
        with _atomic_out(output_path) as tmp_out:
            with rasterio.open(
                tmp_out, "w", driver="GTiff", height=rows, width=cols, count=1, dtype="float32",
                crs=crs, transform=from_origin(minx, maxy, resolution, resolution), nodata=nodata,
            ) as dst:
                dst.write(chm, 1)

        heights = chm[chm != nodata]
        veg = heights[heights >= vegetation_threshold]
        return {
            "input_path": input_path,
            "output_path": output_path,
            "resolution": resolution,
            "shape": [rows, cols],
            "epsg": epsg,
            "crs_warning": None if epsg else "Sin CRS en el header LAS; el GeoTIFF se escribió sin CRS.",
            "height_max": round(float(heights.max()), 3) if heights.size else None,
            "height_mean": round(float(heights.mean()), 3) if heights.size else None,
            "vegetation_threshold_m": vegetation_threshold,
            "vegetation_cover_pct": round(100.0 * veg.size / heights.size, 2) if heights.size else None,
            "vegetation_height_mean": round(float(veg.mean()), 3) if veg.size else None,
            "ground_points": int(ground.sum()),
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en canopy_height_model({input_path}): {exc}")
        return {"error": f"Falló el modelo de altura del dosel: {exc}"}
