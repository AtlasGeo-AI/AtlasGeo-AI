# ==============================================================================
# SCRIPT_ID: lidar_points_info
# DESCRIPTION: Inspección de nubes: metadatos, densidad, muestreo de clases y vista previa para el visor 3D.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Inspección de nubes: metadatos, densidad, muestreo de clases y vista previa para el visor 3D."""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.core.deps import _ASPRS_CLASSES, _missing_deps, log
from atlasgeo_ai.builtin_mcps.lidar.core.io import _check_projected, _geographic_error, _pos, _read_las, _require_laz_backend
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import _grid_index


# Tope de puntos de la vista previa (se envían como JSON al navegador).
MAX_PREVIEW_POINTS = 1_000_000


def _las_info_impl(path: str) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `las_info`, reutilizable por la WebUI.

    Ver docstring de la tool `las_info` para el contrato completo.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede leer el archivo LiDAR. " + " ".join(missing)}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}

    try:
        # Solo header + histograma por bloques: nunca la nube entera en RAM (LAS de varios GB).
        _require_laz_backend(path)
        hist = np.zeros(256, dtype=np.int64)
        with pdal_cli.open_las(path) as reader:
            header = reader.header
            for chunk in reader.chunk_iterator(2_000_000):
                hist += np.bincount(np.asarray(chunk.classification, dtype=np.int64), minlength=256)[:256]
        class_histogram = {
            f"{c}_{_ASPRS_CLASSES.get(c, 'reserved_or_user_defined')}": int(n) for c, n in enumerate(hist) if n
        }

        epsg = None
        crs_wkt = None
        crs_obj = None
        crs_geographic = None
        try:
            crs = header.parse_crs()
            if crs is not None:
                crs_obj = crs
                epsg = crs.to_epsg()
                crs_wkt = crs.to_wkt()
                crs_geographic = bool(crs.is_geographic)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[lidar] no se pudo parsear CRS de {path}: {exc}")

        return {
            "path": path,
            "point_count": int(header.point_count),
            "point_format_id": int(header.point_format.id),
            "las_version": str(header.version),
            "bbox": {
                "min": [float(v) for v in header.mins],
                "max": [float(v) for v in header.maxs],
            },
            "epsg": epsg,
            "crs_wkt": crs_wkt,
            "crs_geographic": crs_geographic,
            "crs_warning": _geographic_error(crs_obj, False, "cualquier cell_size/resolution") if crs_geographic else None,
            "classification_histogram": class_histogram,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en las_info({path}): {exc}")
        return {"error": f"No se pudo leer '{path}': {exc}"}


def _point_density_impl(path: str, cell_size: float = 1.0, allow_geographic: bool = False) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `point_density`, reutilizable por la WebUI.

    Ver docstring de la tool `point_density` para el contrato completo.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede calcular densidad. " + " ".join(missing)}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}
    if not _pos(cell_size):
        return {"error": "cell_size debe ser > 0."}
    geo = _check_projected(path, allow_geographic, "cell_size (y la densidad en puntos/m²)")
    if geo:
        return {"error": geo}

    try:
        las = _read_las(path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)

        cell_id, _, _, _ = _grid_index(x, y, cell_size)
        _, counts = np.unique(cell_id, return_counts=True)

        cell_area = cell_size * cell_size
        density = counts / cell_area

        return {
            "path": path,
            "cell_size": cell_size,
            "total_points": int(len(x)),
            "occupied_cells": int(counts.shape[0]),
            "density_points_per_m2": {
                "min": round(float(density.min()), 3),
                "max": round(float(density.max()), 3),
                "mean": round(float(density.mean()), 3),
                "std": round(float(density.std()), 3),
            },
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en point_density({path}): {exc}")
        return {"error": f"Falló el cálculo de densidad: {exc}"}


def _has_class_sample(path: str, classes: list[int], windows: int = 100, n: int = 20000) -> bool | None:
    """¿Hay puntos de esas clases? Revisa `windows` tramos repartidos por el archivo (≈2 M de puntos, segundos incluso en 7 GB)
    en vez de leerlo entero. None = no se pudo comprobar (no bloquea)."""
    try:
        with pdal_cli.open_las(path) as r:
            total = int(r.header.point_count)
            if total <= windows * n:
                return bool(np.isin(np.asarray(r.read().classification), classes).any())
            for k in range(windows):
                r.seek(int(total * (k + 0.5) / windows) - n // 2)
                if np.isin(np.asarray(r.read_points(n).classification), classes).any():
                    return True
            return False
    except Exception:  # noqa: BLE001
        return None


def _las_preview_impl(path: str, max_points: int = 30000, ref_path: str | None = None) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `las_preview`, reutilizable por la WebUI.

    Lee la nube por bloques y, si supera `max_points`, toma una muestra ALEATORIA (nunca se envían millones de
    puntos al navegador). Las coordenadas X/Y se normalizan a [0, 1] (resta el mínimo, divide
    por el rango) para que el frontend no tenga que lidiar con coordenadas
    UTM/geográficas reales al dibujar.
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar la previsualización. " + " ".join(missing)}
    if not os.path.isfile(path):
        return {"error": f"No existe el archivo: {path}"}
    if max_points < 1:
        return {"error": "max_points debe ser >= 1."}
    max_points = min(int(max_points), MAX_PREVIEW_POINTS)   # el navegador no puede con millones de puntos

    try:
        # Lectura por BLOQUES (nunca la nube entera en RAM): muestrea al vuelo y cuenta las clases de todos los puntos.
        _require_laz_backend(path)
        rng = np.random.default_rng()
        with pdal_cli.open_las(path) as reader:
            h = reader.header
            total = int(h.point_count)
            if total == 0:
                return {"error": f"El archivo no tiene puntos: {path}"}
            frac = min(1.0, max_points * 1.05 / total)
            hist = np.zeros(256, dtype=np.int64)
            xs_l, ys_l, zs_l, cs_l = [], [], [], []
            for chunk in reader.chunk_iterator(2_000_000):
                cls_c = np.asarray(chunk.classification, dtype=np.int64)
                hist += np.bincount(cls_c, minlength=256)[:256]
                pick = np.flatnonzero(rng.random(cls_c.shape[0]) < frac) if frac < 1.0 else np.arange(cls_c.shape[0])
                xs_l.append(np.asarray(chunk.x)[pick])
                ys_l.append(np.asarray(chunk.y)[pick])
                zs_l.append(np.asarray(chunk.z)[pick])
                cs_l.append(cls_c[pick])
            minx, miny, minz = (float(v) for v in h.mins)
            maxx, maxy, maxz = (float(v) for v in h.maxs)
        if ref_path and os.path.isfile(ref_path):
            # resultado PARCIAL: se normaliza con la extensión de la nube completa para que encaje con el original
            with pdal_cli.open_las(ref_path) as ref_reader:
                minx, miny, minz = (float(v) for v in ref_reader.header.mins)
                maxx, maxy, maxz = (float(v) for v in ref_reader.header.maxs)
        xs, ys, zs, cls = (np.concatenate(v) for v in (xs_l, ys_l, zs_l, cs_l))
        if xs.shape[0] > max_points:
            keep = np.sort(rng.choice(xs.shape[0], size=max_points, replace=False))
            xs, ys, zs, cls = xs[keep], ys[keep], zs[keep], cls[keep]
        classification_counts = {str(int(c)): int(n) for c, n in enumerate(hist) if n}
        sampled = total > max_points
        range_x = (maxx - minx) or 1.0
        range_y = (maxy - miny) or 1.0
        norm_x = (xs - minx) / range_x
        norm_y = (ys - miny) / range_y
        norm_z = (zs - minz) / ((maxz - minz) or 1.0)

        points = [
            [round(float(nx), 5), round(float(ny), 5), int(c), round(float(nz), 4)]
            for nx, ny, c, nz in zip(norm_x, norm_y, cls, norm_z)
        ]

        return {
            "path": path,
            "points": points,
            "classification_counts": classification_counts,
            "sampled": sampled,
            "total_points": total,
            "sample_size": len(points),
            "bbox": {"min": [minx, miny], "max": [maxx, maxy]},
            "extent": {"x": range_x, "y": range_y, "z": maxz - minz, "z_min": minz, "z_max": maxz},
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en las_preview({path}): {exc}")
        return {"error": f"No se pudo generar la previsualización de '{path}': {exc}"}
