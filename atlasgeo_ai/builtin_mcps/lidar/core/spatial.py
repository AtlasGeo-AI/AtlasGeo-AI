# ==============================================================================
# SCRIPT_ID: lidar_core_spatial
# DESCRIPTION: Utilidades de rejilla y vecindad: índice de celdas, kNN, relleno de celdas vacías y adelgazado.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Utilidades de rejilla y vecindad: índice de celdas, kNN, relleno de celdas vacías y adelgazado."""

from __future__ import annotations

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.deps import MAX_FILL_ITER


def _grid_index(x: "np.ndarray", y: "np.ndarray", cell_size: float) -> tuple["np.ndarray", int, float, float]:
    """Asigna cada punto (x,y) a una celda de grilla de tamaño `cell_size`.

    Devuelve (id_celda_por_punto, n_columnas, minx, miny).
    """
    minx, miny = float(x.min()), float(y.min())
    ix = np.floor((x - minx) / cell_size).astype(np.int64)
    iy = np.floor((y - miny) / cell_size).astype(np.int64)
    ncols = int(ix.max()) + 1
    nrows = int(iy.max()) + 1
    if ncols * nrows >= 2**62:
        raise ValueError(f"cell_size={cell_size:g} es demasiado pequeño para la extensión de la nube "
                         f"({ncols} x {nrows} celdas): sube cell_size.")
    cell_id = iy * ncols + ix
    return cell_id, ncols, minx, miny


def _mean_knn_distance(x: "np.ndarray", y: "np.ndarray", z: "np.ndarray", k: int) -> "np.ndarray":
    """Distancia media de cada punto a sus `k` vecinos 3D más cercanos (cKDTree, exacto)."""
    from scipy.spatial import cKDTree

    pts = np.column_stack([x, y, z])
    d, _ = cKDTree(pts).query(pts, k=k + 1)               # el primer vecino es el propio punto
    return d[:, 1:].mean(axis=1)


def _fill_nodata_nearest(arr: "np.ndarray", nodata: float, max_iter: int = MAX_FILL_ITER) -> "np.ndarray":
    """Rellena celdas sin dato con el promedio de sus vecinas 8-conectadas
    (dilatación iterativa). Deja sin dato lo que no alcance en max_iter."""
    out = arr.copy()
    for _ in range(max_iter):
        empty = out == nodata
        if not empty.any():
            break
        padded = np.pad(out, 1, constant_values=nodata)
        acc = np.zeros_like(out, dtype=np.float64)
        cnt = np.zeros_like(out, dtype=np.int64)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                nb = padded[1 + dy : 1 + dy + out.shape[0], 1 + dx : 1 + dx + out.shape[1]]
                ok = nb != nodata
                acc += np.where(ok, nb, 0.0)
                cnt += ok
        fillable = empty & (cnt > 0)
        if not fillable.any():
            break
        out[fillable] = (acc[fillable] / cnt[fillable]).astype(out.dtype)
    return out


def lowest_per_cell(x: "np.ndarray", y: "np.ndarray", z: "np.ndarray", cell: float, x0: float, y0: float,
                    both: bool = False) -> "np.ndarray":
    """Índices (ordenados) del punto MÁS BAJO de cada celda de `cell` m; con `both`, también el MÁS ALTO.
    Es el adelgazado habitual para filtros de suelo: conserva el suelo bajo la vegetación y descarta la redundancia
    (en nubes de cientos de pts/m² quita un 98 %+). `both` sirve cuando además se necesita la superficie (DSM)."""
    ix = np.floor((x - x0) / cell).astype(np.int64)
    iy = np.floor((y - y0) / cell).astype(np.int64)
    key = ix * (1 << 31) + iy
    order = np.lexsort((z, key))
    ks = key[order]
    first = np.ones(ks.size, dtype=bool)
    first[1:] = ks[1:] != ks[:-1]
    sel = order[first]
    if both:
        last = np.ones(ks.size, dtype=bool)
        last[:-1] = ks[1:] != ks[:-1]
        sel = np.concatenate([sel, order[last]])
    return np.unique(sel)
