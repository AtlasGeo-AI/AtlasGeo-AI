# ==============================================================================
# SCRIPT_ID: lidar_points_edit
# DESCRIPTION: Edición de nubes: filtrado por clase/altura/ruido estadístico y recorte por rectángulo.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Edición de nubes: filtrado por clase/altura/ruido estadístico y recorte por rectángulo."""

from __future__ import annotations

import math
import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.deps import MAX_KNN_POINTS, _missing_deps, log
from atlasgeo_ai.builtin_mcps.lidar.core.io import _SAME_FILE_ERROR, _atomic_out, _ensure_parent, _read_las, _same_file
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import _mean_knn_distance


def _filter_points_impl(
    input_path: str,
    output_path: str,
    keep_classifications: list[int] | None = None,
    remove_classifications: list[int] | None = None,
    min_z: float | None = None,
    max_z: float | None = None,
    statistical_outlier_removal: bool = False,
    sor_k: int = 8,
    sor_std_ratio: float = 2.0,
) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `filter_points`, reutilizable por la WebUI.

    Ver docstring de la tool `filter_points` para el contrato completo.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede filtrar la nube. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if keep_classifications and remove_classifications:
        return {"error": "Usa 'keep_classifications' o 'remove_classifications', no ambos a la vez."}
    if sor_k < 1:
        return {"error": "sor_k debe ser >= 1."}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    if not math.isfinite(float(sor_std_ratio)):
        return {"error": "sor_std_ratio debe ser un número finito."}

    try:
        las = _read_las(input_path)
        total = int(len(las.points))
        if total == 0:
            return {"error": f"El archivo no tiene puntos: {input_path}"}

        mask = np.ones(total, dtype=bool)
        removed_by_criterion: dict[str, int] = {}

        classification = np.asarray(las.classification)

        if keep_classifications:
            keep_set = [int(c) for c in keep_classifications]
            m = np.isin(classification, keep_set)
            removed_by_criterion["keep_classifications"] = int(total - int(m.sum()))
            mask &= m
        if remove_classifications:
            rem_set = [int(c) for c in remove_classifications]
            m = ~np.isin(classification, rem_set)
            removed_by_criterion["remove_classifications"] = int(total - int(m.sum()))
            mask &= m

        z = np.asarray(las.z, dtype=np.float64)
        if min_z is not None:
            m = z >= float(min_z)
            removed_by_criterion["min_z"] = int(total - int(m.sum()))
            mask &= m
        if max_z is not None:
            m = z <= float(max_z)
            removed_by_criterion["max_z"] = int(total - int(m.sum()))
            mask &= m

        sor_info: dict[str, Any] | None = None
        if statistical_outlier_removal:
            x = np.asarray(las.x, dtype=np.float64)
            y = np.asarray(las.y, dtype=np.float64)
            idx_alive = np.where(mask)[0]
            removed_by_sor = 0
            if idx_alive.size > MAX_KNN_POINTS:
                return {"error": f"El filtro de ruido estadístico (SOR) no cabe en RAM: {idx_alive.size:,} puntos > "
                                 f"{MAX_KNN_POINTS:,}. Usa classify_noise (PDAL) o recorta/filtra antes por clase y altura."}
            if idx_alive.size > sor_k:
                mean_dist = _mean_knn_distance(x[idx_alive], y[idx_alive], z[idx_alive], sor_k)
                mu = float(mean_dist.mean())
                sigma = float(mean_dist.std())
                threshold = mu + sor_std_ratio * sigma
                keep_sor = mean_dist <= threshold
                removed_by_sor = int((~keep_sor).sum())
                sor_mask_full = np.zeros(total, dtype=bool)
                sor_mask_full[idx_alive] = keep_sor
                mask &= sor_mask_full
            removed_by_criterion["statistical_outlier_removal"] = removed_by_sor
            sor_info = {
                "k": sor_k,
                "std_ratio": sor_std_ratio,
                "removed": removed_by_sor,
                "method": "kNN exacto (cKDTree)",
            }

        kept = int(mask.sum())
        removed = total - kept

        new_las = las[mask]
        _ensure_parent(output_path)
        with _atomic_out(output_path) as tmp_out:
            new_las.write(tmp_out)

        return {
            "input_path": input_path,
            "output_path": output_path,
            "total_points": total,
            "kept_points": kept,
            "removed_points": removed,
            "removed_pct": round(100.0 * removed / total, 2) if total else 0.0,
            # Nota: cada valor es cuántos puntos NO cumplen ese criterio de forma
            # individual (no son necesariamente disjuntos entre sí); el conteo
            # autoritativo del resultado final es `removed_points`/`kept_points`.
            "removed_by_criterion": removed_by_criterion,
            "statistical_outlier_removal": sor_info,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en filter_points({input_path}): {exc}")
        return {"error": f"Falló el filtrado de puntos: {exc}"}


def _clip_points_impl(input_path: str, output_path: str, bbox: list[float]) -> dict[str, Any]:
    """Lógica plana de `clip_points` (reutilizable por la WebUI)."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede recortar la nube. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    try:
        bbox = [float(v) for v in bbox]
    except (TypeError, ValueError):
        return {"error": "bbox debe ser [minx, miny, maxx, maxy] con 4 números."}
    if len(bbox) != 4 or not all(math.isfinite(v) for v in bbox) or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        return {"error": "bbox debe ser [minx, miny, maxx, maxy] con min < max (en el CRS de la nube)."}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}

    try:
        las = _read_las(input_path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)
        mask = (x >= bbox[0]) & (x <= bbox[2]) & (y >= bbox[1]) & (y <= bbox[3])
        total, kept = int(mask.size), int(mask.sum())
        if kept == 0:
            return {"error": "El bbox no contiene ningún punto (revisa que esté en el CRS de la nube).",
                    "cloud_bounds": [float(x.min()), float(y.min()), float(x.max()), float(y.max())]}
        new_las = las[mask]
        _ensure_parent(output_path)
        with _atomic_out(output_path) as tmp_out:
            new_las.write(tmp_out)
        return {"input_path": input_path, "output_path": output_path, "bbox": bbox,
                "total_points": total, "kept_points": kept,
                "kept_pct": round(100.0 * kept / total, 2)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en clip_points({input_path}): {exc}")
        return {"error": f"Falló el recorte de la nube: {exc}"}
