# ==============================================================================
# SCRIPT_ID: lidar_classify_noise_veg
# DESCRIPTION: Clasificación rápida de ruido (7) y vegetación por altura sobre el suelo (3/4/5).
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Clasificación rápida de ruido (7) y vegetación por altura sobre el suelo (3/4/5)."""

from __future__ import annotations

import math
import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.core.deps import MAX_KNN_POINTS, NODATA, _PDAL_EXE, _missing_deps, log
from atlasgeo_ai.builtin_mcps.lidar.core.io import _SAME_FILE_ERROR, _atomic_out, _ensure_parent, _estimate_point_count, _grid_cells_error, _header_cells, _pos, _read_las, _same_file
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import _fill_nodata_nearest, _mean_knn_distance


def _class_hist(classification: "np.ndarray") -> dict[str, int]:
    vals, counts = np.unique(classification, return_counts=True)
    return {str(int(v)): int(c) for v, c in zip(vals, counts)}


def _classify_noise_impl(
    input_path: str, output_path: str, mean_k: int = 8, multiplier: float = 3.0
) -> dict[str, Any]:
    """Marca como ruido (clase 7) los puntos aislados: distancia media a sus `mean_k` vecinos
    mayor que media + `multiplier` x desviación. Usa `filters.outlier` de PDAL si existe."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede clasificar el ruido. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    if not (isinstance(mean_k, (int, float)) and math.isfinite(mean_k) and mean_k >= 1):
        return {"error": "mean_k debe ser un entero >= 1."}
    mean_k = int(mean_k)
    if not math.isfinite(float(multiplier)):
        return {"error": "multiplier debe ser un número finito."}
    try:
        _ensure_parent(output_path)
        if _PDAL_EXE is not None:
            spec = {"pipeline": [
                {"type": "readers.las", "filename": input_path},
                {"type": "filters.outlier", "method": "statistical", "mean_k": mean_k, "multiplier": multiplier},
                {"type": "filters.stats", "dimensions": "Classification", "count": "Classification"},
                {"type": "writers.las", "filename": output_path, "forward": "all"},
            ]}
            counts = pdal_cli.class_counts(pdal_cli.run_pipeline(_PDAL_EXE, spec))
            total = sum(counts.values())
            noise = counts.get(7, 0)
            return {"input_path": input_path, "output_path": output_path, "method": "PDAL filters.outlier",
                    "engine": "pdal", "total_points": total, "noise_points": noise,
                    "noise_pct": round(100.0 * noise / total, 3) if total else 0.0}
        # sin PDAL el kNN corre en RAM: se rechaza una nube que no cabe ANTES de leerla
        n_hdr = _estimate_point_count(input_path)
        if n_hdr is not None and n_hdr > MAX_KNN_POINTS:
            return {"error": f"La nube tiene {n_hdr:,} puntos (> {MAX_KNN_POINTS:,}) y classify_noise sin PDAL no cabe "
                             "en RAM. Instala PDAL (ATLASGEO_PDAL_EXE) o recorta la nube con clip_points."}
        if n_hdr is not None and n_hdr <= mean_k:
            return {"error": f"La nube tiene {n_hdr} puntos: muy pocos para mean_k={mean_k}."}
        las = _read_las(input_path)
        x, y, z = (np.asarray(v, dtype=np.float64) for v in (las.x, las.y, las.z))
        mean_d = _mean_knn_distance(x, y, z, mean_k)
        method = "kNN estadístico (cKDTree)"
        is_noise = mean_d > (mean_d.mean() + multiplier * mean_d.std())
        cls = np.asarray(las.classification).copy()
        cls[is_noise] = 7
        las.classification = cls
        with _atomic_out(output_path) as tmp_out:
            las.write(tmp_out)
        total = int(len(z))
        return {"input_path": input_path, "output_path": output_path, "method": method, "engine": "laspy",
                "total_points": total, "noise_points": int(is_noise.sum()),
                "noise_pct": round(100.0 * float(is_noise.sum()) / total, 3) if total else 0.0}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en classify_noise({input_path}): {exc}")
        return {"error": f"Falló la clasificación de ruido: {exc}"}


def _classify_vegetation_impl(
    input_path: str, output_path: str, low: float = 0.5, high: float = 2.0, cell_size: float = 1.0
) -> dict[str, Any]:
    """Vegetación por altura sobre el suelo: 3 (baja, < `low`), 4 (media, hasta `high`), 5 (alta, > `high`).
    Solo reclasifica puntos sin clasificar (0/1); exige suelo clasificado (clase 2, ver classify_ground)."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede clasificar la vegetación. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    if not (math.isfinite(low) and math.isfinite(high) and 0 < low < high):
        return {"error": "Debe cumplirse 0 < low < high."}
    if not _pos(cell_size):
        return {"error": "cell_size debe ser > 0."}
    big = _grid_cells_error(_header_cells(input_path, cell_size), "La grilla de vegetación")
    if big:
        return {"error": big}
    try:
        las = _read_las(input_path)
        x, y, z = (np.asarray(v, dtype=np.float64) for v in (las.x, las.y, las.z))
        cls = np.asarray(las.classification).copy()
        ground = cls == 2
        if not ground.any():
            return {"error": "La nube no tiene suelo clasificado (clase 2): ejecuta antes classify_ground."}
        ix = np.floor((x - x.min()) / cell_size).astype(np.int64)
        iy = np.floor((y - y.min()) / cell_size).astype(np.int64)
        shape = (int(iy.max()) + 1, int(ix.max()) + 1)
        big = _grid_cells_error(shape[0] * shape[1], "La grilla de vegetación")
        if big:
            return {"error": big}
        nodata = NODATA
        acc, cnt = np.zeros(shape), np.zeros(shape)
        np.add.at(acc, (iy[ground], ix[ground]), z[ground])
        np.add.at(cnt, (iy[ground], ix[ground]), 1.0)
        dtm = np.where(cnt > 0, acc / np.maximum(cnt, 1), nodata)
        # cada iteración recorre toda la grilla: el trabajo total queda acotado (grillas grandes = menos iteraciones)
        dtm = _fill_nodata_nearest(dtm, nodata, max_iter=max(1, min(max(shape), int(2e9 // max(1, shape[0] * shape[1])))))
        base = dtm[iy, ix]
        hag = z - base
        free = ((cls == 0) | (cls == 1)) & (base != nodata)
        veg = np.where(hag < low, 3, np.where(hag <= high, 4, 5)).astype(cls.dtype)
        cls = np.where(free, veg, cls)
        las.classification = cls
        _ensure_parent(output_path)
        with _atomic_out(output_path) as tmp_out:
            las.write(tmp_out)
        hist = _class_hist(cls)
        return {"input_path": input_path, "output_path": output_path, "method": "altura sobre el suelo (DTM por grilla)",
                "engine": "laspy", "thresholds_m": {"low": low, "high": high}, "total_points": int(len(z)),
                "low_vegetation": hist.get("3", 0), "medium_vegetation": hist.get("4", 0),
                "high_vegetation": hist.get("5", 0)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en classify_vegetation({input_path}): {exc}")
        return {"error": f"Falló la clasificación de vegetación: {exc}"}
