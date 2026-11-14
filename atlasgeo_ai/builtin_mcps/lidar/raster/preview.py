# ==============================================================================
# SCRIPT_ID: lidar_raster_preview
# DESCRIPTION: Vista previa ligera de un GeoTIFF (MDT/DSM/CHM) para el visor 3D de la WebUI.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Vista previa ligera de un GeoTIFF (MDT/DSM/CHM) para el visor 3D de la WebUI."""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.deps import _RASTERIO_AVAILABLE, _RASTERIO_ERROR, log, rasterio


def _dem_preview_impl(path: str, max_side: int = 300) -> dict[str, Any]:
    """Rejilla LIGERA de un GeoTIFF (DTM/DSM/CHM) para verla en 3D en la WebUI: se remuestrea (promedio) a <= `max_side`
    celdas por lado y se devuelve como puntos [x_norm, y_norm, 0, z_norm] igual que `_las_preview_impl`, con el rango real
    de alturas en `extent` para medir el relieve. El GeoTIFF original no se toca."""
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede leer el GeoTIFF. " + _RASTERIO_ERROR}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}
    try:
        from rasterio.enums import Resampling

        with rasterio.open(path) as ds:
            big = max(ds.width, ds.height, 1)
            k = max(1.0, big / max(int(max_side), 16))
            out_w, out_h = max(1, round(ds.width / k)), max(1, round(ds.height / k))
            arr = ds.read(1, out_shape=(out_h, out_w), resampling=Resampling.average, masked=True)
            left, bottom, right, top = ds.bounds
            res = ds.res
            crs = ds.crs.to_string() if ds.crs else ""
            full_cells = int(ds.width * ds.height)
        data = np.ma.filled(arr.astype("float64"), np.nan)
        valid = np.isfinite(data)
        if not valid.any():
            return {"error": "El raster no tiene celdas con datos."}
        zmin, zmax = float(data[valid].min()), float(data[valid].max())
        rows, cols = np.nonzero(valid)
        zn = (data[rows, cols] - zmin) / ((zmax - zmin) or 1.0)
        xn = (cols + 0.5) / out_w
        yn = 1.0 - (rows + 0.5) / out_h
        points = [[round(float(a), 5), round(float(b), 5), 0, round(float(c), 4)] for a, b, c in zip(xn, yn, zn)]
        return {
            "path": path, "dem": True, "points": points, "classification_counts": {},
            "sampled": True, "total_points": full_cells, "sample_size": len(points),
            "grid": [out_w, out_h], "cell_size": [float(res[0]), float(res[1])], "crs": crs,
            "bbox": {"min": [left, bottom], "max": [right, top]},
            "extent": {"x": right - left, "y": top - bottom, "z": zmax - zmin, "z_min": zmin, "z_max": zmax},
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en dem_preview({path}): {exc}")
        return {"error": f"No se pudo leer el raster '{path}': {exc}"}
