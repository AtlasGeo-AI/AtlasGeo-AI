# ==============================================================================
# SCRIPT_ID: lidar_raster_postprocess
# DESCRIPTION: Retoques del MDT por malla: conteo de puntos por celda, huellas de objetos y relleno de huecos.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Retoques del MDT por malla: conteo de puntos por celda, huellas de objetos y relleno de huecos."""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.raster import clean
from atlasgeo_ai.builtin_mcps.lidar.raster import gaps
from atlasgeo_ai.builtin_mcps.lidar.core.deps import NODATA, rasterio
from atlasgeo_ai.builtin_mcps.lidar.core.io import _rm_quiet


def _point_counts(path: str | Any, classes: list[int], x0: float, y_top: float, res: float, h: int,
                  w: int) -> tuple[np.ndarray, np.ndarray]:
    """(puntos de `classes` por celda, puntos de cualquier clase por celda) en la rejilla de origen (x0, y_top).
    `path` puede ser una ruta (se lee por bloques, poca RAM) o un LasData ya leído."""
    ground = np.zeros(h * w, dtype=np.int32)
    every = np.zeros(h * w, dtype=np.int32)

    def add(x, y, cls):
        col = np.floor((x - x0) / res).astype(np.int64)
        row = np.floor((y_top - y) / res).astype(np.int64)
        ok = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        idx = row[ok] * w + col[ok]
        every[:] += np.bincount(idx, minlength=h * w).astype(np.int32)
        g = np.isin(cls[ok], classes)
        ground[:] += np.bincount(idx[g], minlength=h * w).astype(np.int32)

    if isinstance(path, str):
        with pdal_cli.open_las(path) as r:
            for ch in r.chunk_iterator(4_000_000):
                pdal_cli.check_cancel()
                add(np.asarray(ch.x), np.asarray(ch.y), np.asarray(ch.classification))
    else:
        add(np.asarray(path.x), np.asarray(path.y), np.asarray(path.classification))
    return ground.reshape(h, w), every.reshape(h, w)


def _postprocess_dem(dem: np.ndarray, ground: np.ndarray, every: np.ndarray, res: float, nod: float,
                     clean_objects: bool, clean_max_slope: float, fill_gaps: bool) -> tuple[np.ndarray, dict[str, Any]]:
    """Retoques del MDT por malla: alisa huellas de edificios (raster.clean) y rellena con superficie suave los huecos sin
    suelo, dejando sin dato lo que queda fuera de la cobertura del vuelo (raster.gaps). Requiere scipy (ImportError)."""
    info: dict[str, Any] = {}
    if clean_objects:
        dem, info["object_traces"] = clean.clean_object_traces(dem, ground, res, nod, max_slope_deg=clean_max_slope,
                                                                   tick=pdal_cli.check_cancel)
    if fill_gaps:
        dem, info["gaps"] = gaps.fill_gaps_smooth(dem, ground, res, nod, count_all=every, tick=pdal_cli.check_cancel)
    valid = (dem != nod) & np.isfinite(dem)
    info["ground_spacing_m"] = gaps.ground_spacing(ground, valid, res)
    return dem, info


def _clean_dem_file(input_path: str, output_path: str, classes: list[int], resolution: float,
                    max_slope_deg: float = 8.0, clean_objects: bool = True, fill_gaps: bool = True) -> dict[str, Any]:
    """Retoca en el sitio el MDT (ver _postprocess_dem). Cuenta los puntos por celda recorriendo la nube por bloques (poca
    RAM) y respeta la cancelación del Job. La escritura es ATÓMICA (archivo temporal + os.replace): si algo falla,
    `output_path` queda intacto. Requiere scipy (ImportError si falta)."""
    with rasterio.open(output_path) as ds:
        dem, prof, tr = ds.read(1), ds.profile, ds.transform
        nod = ds.nodata if ds.nodata is not None else NODATA
    h, w = dem.shape
    ground, every = _point_counts(input_path, classes, tr.c, tr.f, resolution, h, w)
    fixed, stats = _postprocess_dem(dem, ground, every, resolution, nod, clean_objects, max_slope_deg, fill_gaps)
    prof.update(dtype="float32", nodata=nod)
    if not prof.get("tiled"):
        prof.pop("blockxsize", None)
        prof.pop("blockysize", None)
    tmp_out = output_path + ".clean.tmp.tif"
    try:
        with rasterio.open(tmp_out, "w", **prof) as dst:
            dst.write(fixed, 1)
        os.replace(tmp_out, output_path)
    except BaseException:
        _rm_quiet(tmp_out)
        raise
    return stats
