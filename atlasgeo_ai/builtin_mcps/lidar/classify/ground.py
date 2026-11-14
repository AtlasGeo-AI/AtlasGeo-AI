# ==============================================================================
# SCRIPT_ID: lidar_classify_ground
# DESCRIPTION: Clasificación de suelo (clase 2): filtros de PDAL (SMRF/PMF/CSF) o heurística de rejilla con laspy.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Clasificación de suelo (clase 2): filtros de PDAL (SMRF/PMF/CSF) o heurística de rejilla con laspy."""

from __future__ import annotations

import json
import math
import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.core.deps import _PDAL_AVAILABLE, _PDAL_ERROR, _PDAL_EXE, _missing_deps, log, pdal
from atlasgeo_ai.builtin_mcps.lidar.core.io import _SAME_FILE_ERROR, _atomic_out, _check_projected, _ensure_parent, _estimate_point_count, _pos, _read_las, _same_file
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import _grid_index


# Puntos a partir de los cuales `classify_ground` avisa (engine_note) de que conviene trabajar por zonas: PDAL y laspy
# cargan la nube entera en RAM. Configurable con la variable de entorno PDAL_THRESHOLD_POINTS.
PDAL_THRESHOLD_POINTS = int(os.getenv("PDAL_THRESHOLD_POINTS", "5000000"))

_PDAL_GROUND_METHODS = ("smrf", "pmf", "csf")


def _classify_ground_laspy_impl(
    input_path: str,
    output_path: str,
    cell_size: float = 1.0,
    height_threshold: float = 0.5,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Heurística simple de grilla + umbral local (motor 'laspy'). NO es un
    SMRF/PMF completo. Ver docstring de la tool `classify_ground`."""
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede clasificar el suelo. " + " ".join(missing)}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    if not _pos(cell_size):
        return {"error": "cell_size debe ser > 0."}
    geo = _check_projected(input_path, allow_geographic, "cell_size")
    if geo:
        return {"error": geo}

    try:
        las = _read_las(input_path)
        x = np.asarray(las.x, dtype=np.float64)
        y = np.asarray(las.y, dtype=np.float64)
        z = np.asarray(las.z, dtype=np.float64)

        cell_id, _, _, _ = _grid_index(x, y, cell_size)
        _, inverse, counts = np.unique(cell_id, return_inverse=True, return_counts=True)

        cell_min = np.full(counts.shape[0], np.inf)
        np.minimum.at(cell_min, inverse, z)
        local_min = cell_min[inverse]

        is_ground = (z - local_min) <= height_threshold
        classification = np.where(is_ground, 2, 1).astype(np.uint8)
        las.classification = classification

        _ensure_parent(output_path)
        with _atomic_out(output_path) as tmp_out:
            las.write(tmp_out)

        ground_count = int(is_ground.sum())
        total = int(len(z))
        return {
            "input_path": input_path,
            "output_path": output_path,
            "method": "heuristica_grilla_umbral_local",
            "engine": "laspy",
            "cell_size": cell_size,
            "height_threshold": height_threshold,
            "total_points": total,
            "ground_points": ground_count,
            "ground_pct": round(100.0 * ground_count / total, 2) if total else 0.0,
        }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en classify_ground(laspy, {input_path}): {exc}")
        return {"error": f"Falló la clasificación de suelo: {exc}"}


def _classify_ground_pdal_impl(
    input_path: str,
    output_path: str,
    method: str = "smrf",
    cell: float = 1.0,
    slope: float = 0.15,
    window: float = 18.0,
    threshold: float = 0.5,
    scalar: float = 1.25,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Clasifica el suelo con un filtro REAL de PDAL (motor 'pdal'): pipeline
    `readers.las -> filters.smrf|pmf|csf -> filters.stats -> writers.las`.

    Parámetros SMRF (`filters.smrf`, el método por defecto — Pingel et al.
    2013, "An improved simple morphological filter"):
    - `cell`: tamaño de celda (m) de la grilla morfológica.
    - `slope`: pendiente máxima del terreno esperada (m/m), controla cuánto
      puede "crecer" la superficie de suelo entre celdas vecinas.
    - `window`: tamaño máximo de ventana (m) del filtro morfológico; controla
      el tamaño de objetos (vegetación/edificios) que se pueden eliminar.
    - `threshold`: distancia vertical máxima (m) sobre la superficie inicial
      para que un punto siga considerándose suelo.
    - `scalar`: factor de escalado adicional sobre el umbral por iteración.

    Si `method="pmf"` (Progressive Morphological Filter, Zhang et al. 2003),
    se usa `filters.pmf` reinterpretando los mismos parámetros como
    `cell_size`/`slope`/`max_window_size`/`initial_distance`.

    Si `method="csf"` (Cloth Simulation Filter) se usa `filters.csf` con
    `resolution=cell` y `threshold` (`slope/window/scalar` no aplican).

    No requiere `laspy`/`numpy` para clasificar: PDAL lee/escribe el LAS por
    su cuenta. Nota: smrf/pmf/csf no son streamables, PDAL carga la nube en
    memoria; no es una vía out-of-core (ver `PDAL_THRESHOLD_POINTS`).
    """
    if not _PDAL_AVAILABLE:
        return {"error": "No se puede clasificar el suelo con PDAL. " + _PDAL_ERROR}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if method not in _PDAL_GROUND_METHODS:
        return {"error": "pdal_method debe ser 'smrf', 'pmf' o 'csf'."}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    for pname, pval in (("cell_size", cell), ("pdal_window", window), ("pdal_scalar", scalar)):
        if not _pos(pval):
            return {"error": f"{pname} debe ser > 0."}
    if not (math.isfinite(slope) and slope >= 0 and math.isfinite(threshold) and threshold >= 0):
        return {"error": "pdal_slope y pdal_threshold deben ser >= 0."}
    geo = _check_projected(input_path, allow_geographic, "cell_size")
    if geo:
        return {"error": geo}

    try:
        if method == "smrf":
            classify_stage: dict[str, Any] = {
                "type": "filters.smrf",
                "cell": cell,
                "slope": slope,
                "window": window,
                "threshold": threshold,
                "scalar": scalar,
            }
            params_used = {"cell": cell, "slope": slope, "window": window, "threshold": threshold, "scalar": scalar}
        elif method == "csf":
            classify_stage = {"type": "filters.csf", "resolution": cell, "threshold": threshold, "smooth": True}
            params_used = {"resolution": cell, "threshold": threshold}
        else:
            classify_stage = {
                "type": "filters.pmf",
                "cell_size": cell,
                "slope": slope,
                "max_window_size": window,
                "initial_distance": threshold,
            }
            params_used = {"cell_size": cell, "slope": slope, "max_window_size": window, "initial_distance": threshold}

        _ensure_parent(output_path)
        pipeline_spec = {
            "pipeline": [
                {"type": "readers.las", "filename": input_path},
                classify_stage,
                # conteo por clase por estadística (no se materializa el array de puntos en Python)
                {"type": "filters.stats", "dimensions": "Classification", "count": "Classification"},
                {"type": "writers.las", "filename": output_path, "forward": "all"},
            ]
        }
        if pdal is not None:
            pipeline = pdal.Pipeline(json.dumps(pipeline_spec))
            executed = int(pipeline.execute())
            meta = pipeline.metadata
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except ValueError:
                    meta = {}
            counts = pdal_cli.class_counts(meta if isinstance(meta, dict) else {})
            total = sum(counts.values()) or executed
            ground_count = counts.get(2, 0)
            backend = "python-pdal"
        else:
            counts = pdal_cli.class_counts(pdal_cli.run_pipeline(_PDAL_EXE, pipeline_spec))
            total = sum(counts.values())
            ground_count = counts.get(2, 0)
            backend = pdal_cli.pdal_version(_PDAL_EXE)

        return {
            "pdal_backend": backend,
            "input_path": input_path,
            "output_path": output_path,
            "method": f"PDAL filters.{method}",
            "engine": "pdal",
            "pdal_params": params_used,
            "total_points": total,
            "ground_points": ground_count,
            "ground_pct": round(100.0 * ground_count / total, 2) if total else 0.0,
        }
    except pdal_cli.PipelineCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception(f"[lidar] error en classify_ground(pdal, {input_path}): {exc}")
        return {"error": f"Falló la clasificación de suelo con PDAL: {exc}"}


def _classify_ground_impl(
    input_path: str,
    output_path: str,
    cell_size: float = 1.0,
    height_threshold: float = 0.5,
    engine: str = "auto",
    pdal_method: str = "smrf",
    pdal_slope: float = 0.15,
    pdal_window: float = 18.0,
    pdal_threshold: float = 0.5,
    pdal_scalar: float = 1.25,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `classify_ground`, reutilizable por la WebUI. Elige el motor:

    - `engine="auto"` (por defecto): usa PDAL (`filters.smrf`/`pmf`/`csf`, un
      filtro real, muy superior a la heurística) si está instalado; si no,
      degrada a la heurística de grilla+umbral de `laspy`. La preferencia por
      PDAL es por CALIDAD, no por memoria: esos filtros no son streamables y
      PDAL también carga la nube en RAM. Si la nube supera
      `PDAL_THRESHOLD_POINTS` puntos solo se AVISA (engine_note) y se
      recomienda trabajar por zonas/teselas.
    - `engine="pdal"`: fuerza PDAL (error claro si no está instalado).
    - `engine="laspy"`: fuerza la heurística de `laspy` (con aviso si la nube
      es grande para ese motor).

    Ver docstring de la tool `classify_ground` para el contrato completo.
    """
    if engine not in ("auto", "pdal", "laspy"):
        return {"error": "engine debe ser 'auto', 'pdal' o 'laspy'."}
    if pdal_method not in _PDAL_GROUND_METHODS:
        return {"error": "pdal_method debe ser 'smrf', 'pmf' o 'csf'."}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}

    point_count = _estimate_point_count(input_path)
    large_cloud = point_count is not None and point_count > PDAL_THRESHOLD_POINTS
    engine_note: str | None = None

    if engine == "pdal":
        if not _PDAL_AVAILABLE:
            return {"error": "engine='pdal' solicitado pero PDAL no está disponible. "
                     "SIN PDAL sí puedes clasificar: llama de nuevo con engine='auto' (o sin indicar engine) y "
                     "se usa la heurística de laspy. " + _PDAL_ERROR}
        use_pdal = True
    elif engine == "laspy":
        use_pdal = False
        if large_cloud:
            engine_note = (
                f"{point_count} puntos supera el umbral de {PDAL_THRESHOLD_POINTS}: laspy carga toda la nube "
                "en RAM; el rendimiento puede ser pobre. Para nubes grandes clasifica por zonas (classify_ml / WebUI)."
            )
    else:  # auto
        use_pdal = _PDAL_AVAILABLE
        if use_pdal and large_cloud:
            engine_note = (
                f"Nube grande ({point_count} puntos > {PDAL_THRESHOLD_POINTS}): se usa PDAL por la calidad de "
                "SMRF/PMF, pero esos filtros NO son streamables: PDAL también carga la nube en RAM. Si falta "
                "memoria, clasifica por zonas (classify_ml / WebUI)."
            )
        elif not use_pdal and large_cloud:
            engine_note = (
                f"{point_count} puntos supera el umbral de {PDAL_THRESHOLD_POINTS} y PDAL no está "
                "disponible; laspy carga toda la nube en RAM y la heurística de grilla es poco fiable a esta "
                "escala. Instala PDAL (conda install -c conda-forge pdal) o clasifica por zonas."
            )

    if use_pdal:
        rep = _classify_ground_pdal_impl(
            input_path,
            output_path,
            method=pdal_method,
            cell=cell_size,
            slope=pdal_slope,
            window=pdal_window,
            threshold=pdal_threshold,
            scalar=pdal_scalar,
            allow_geographic=allow_geographic,
        )
    else:
        rep = _classify_ground_laspy_impl(input_path, output_path, cell_size, height_threshold, allow_geographic)

    if "error" not in rep:
        rep["point_count_estimate"] = point_count
        if engine_note:
            rep["engine_note"] = engine_note
    return rep
