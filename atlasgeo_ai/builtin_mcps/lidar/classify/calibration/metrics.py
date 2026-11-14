# ==============================================================================
# SCRIPT_ID: lidar_classify_calibration_metrics
# DESCRIPTION: Métricas de calidad del suelo (holdout, picos, cobertura) y consenso entre dos métodos.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Métricas de calidad del suelo (holdout, picos, cobertura) y consenso entre dos métodos."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.profile import candidates


def thin_mean(x: np.ndarray, y: np.ndarray, z: np.ndarray, cell: float):
    ix = np.floor((x - x.min()) / cell).astype(np.int64)
    iy = np.floor((y - y.min()) / cell).astype(np.int64)
    _, inv = np.unique(ix * (int(iy.max()) + 1) + iy, return_inverse=True)
    cnt = np.bincount(inv)
    return np.bincount(inv, x) / cnt, np.bincount(inv, y) / cnt, np.bincount(inv, z) / cnt


def holdout(x: np.ndarray, y: np.ndarray, z: np.ndarray, rng: np.random.Generator, frac: float = 0.05) -> dict[str, float] | None:
    """Aparta ~5 % de los puntos de suelo, interpola con el resto (TIN) y mide el error en los apartados."""
    n = len(x)
    if n < 80:
        return None
    from scipy.interpolate import LinearNDInterpolator

    m = min(max(200, int(n * frac)), n // 4)
    held = np.zeros(n, dtype=bool)
    held[rng.choice(n, m, replace=False)] = True
    x0, y0 = float(x.min()), float(y.min())
    interp = LinearNDInterpolator(np.c_[x[~held] - x0, y[~held] - y0], z[~held])
    res = interp(np.c_[x[held] - x0, y[held] - y0]) - z[held]
    res = res[np.isfinite(res)]
    if res.size < 10:
        return None
    a = np.abs(res)
    return {"rmse": float(math.sqrt(np.mean(res ** 2))), "mae": float(a.mean()), "p95": float(np.percentile(a, 95)), "n": int(res.size)}


def local_spikes(x: np.ndarray, y: np.ndarray, z: np.ndarray, iterations: int = 2) -> np.ndarray:
    """Máscara de puntos de suelo a CONSERVAR: descarta picos (por encima o por debajo de la mediana de sus vecinos)."""
    from scipy.spatial import cKDTree

    keep = np.ones(len(x), dtype=bool)
    for _ in range(iterations):
        idx = np.flatnonzero(keep)
        if idx.size < 30:
            break
        k = min(13, idx.size)
        _, nn = cKDTree(np.c_[x[idx], y[idx]]).query(np.c_[x[idx], y[idx]], k=k, workers=-1)
        med = np.median(z[idx][nn[:, 1:]], axis=1)
        res = z[idx] - med
        sigma = 1.4826 * float(np.median(np.abs(res - np.median(res)))) or 0.05
        bad = (res > max(3 * sigma, 0.30)) | (res < -max(4 * sigma, 0.50))
        if not bad.any():
            break
        keep[idx[bad]] = False
    return keep


def _score(m: dict[str, float] | None, cover: float) -> float:
    if m is None:
        return 1e9
    return m["rmse"] + 0.5 * m["p95"] + 2.0 * (1.0 - cover)


def _cover(x: np.ndarray, y: np.ndarray, bbox: list[float], cell: float = 5.0) -> float:
    nx, ny = max(1, int((bbox[2] - bbox[0]) / cell)), max(1, int((bbox[3] - bbox[1]) / cell))
    ix = np.clip(((x - bbox[0]) / cell).astype(np.int64), 0, nx - 1)
    iy = np.clip(((y - bbox[1]) / cell).astype(np.int64), 0, ny - 1)
    return float(np.unique(ix * ny + iy).size) / (nx * ny)


def complement(cfg: dict[str, Any], profile: dict[str, Any] | None) -> dict[str, Any]:
    """Configuración de OTRO método (SMRF <-> CSF) para contrastar la principal, según el tipo de terreno."""
    prof = profile or {"label": "ondulado", "objects_dense": False}
    for c in candidates(prof):
        if c["method"] != cfg["method"]:
            return c
    return cfg


def consensus_merge(a: tuple[np.ndarray, np.ndarray, np.ndarray], b: tuple[np.ndarray, np.ndarray, np.ndarray],
                    cell: float = 5.0, tol: float = 0.3):
    """Fusiona el suelo de dos métodos por celdas de `cell` m.
    - Celdas donde coinciden (|Δz medio| <= tol): se conserva A (confianza alta).
    - Donde discrepan: se toma el método MÁS BAJO. El error típico de un filtro de suelo es dejar vegetación u objetos
      como suelo (subiendo el terreno); los puntos demasiado bajos (multitrayecto) ya se quitaron con la limpieza de picos.
    - Donde solo hay uno, se usa ese (rellena huecos).
    Devuelve (x, y, z, stats, celdas) con las celdas comparadas (centro x, centro y, Δz = A − B)."""
    ax, ay, az = a
    bx, by, bz = b
    x0, y0 = float(min(ax.min(), bx.min())), float(min(ay.min(), by.min()))
    ny = int(max(np.floor((ay - y0) / cell).max(), np.floor((by - y0) / cell).max())) + 1

    def keys(x, y):
        return np.floor((x - x0) / cell).astype(np.int64) * ny + np.floor((y - y0) / cell).astype(np.int64)

    ka, kb = keys(ax, ay), keys(bx, by)
    ua, ia = np.unique(ka, return_inverse=True)
    ub, ib = np.unique(kb, return_inverse=True)
    ma = np.bincount(ia, az) / np.bincount(ia)
    mb = np.bincount(ib, bz) / np.bincount(ib)
    both = np.intersect1d(ua, ub)
    dz = ma[np.searchsorted(ua, both)] - mb[np.searchsorted(ub, both)]
    agree = np.abs(dz) <= tol
    a_higher = both[(~agree) & (dz > 0)]              # A más alto: en esas celdas gana B
    keep_a = ~np.isin(ka, a_higher)
    keep_b = np.isin(kb, a_higher) | ~np.isin(kb, ua)
    x = np.concatenate([ax[keep_a], bx[keep_b]])
    y = np.concatenate([ay[keep_a], by[keep_b]])
    z = np.concatenate([az[keep_a], bz[keep_b]])
    union = np.union1d(ua, ub).size
    stats = {"cells_both": int(both.size), "cells_agree": int(agree.sum()), "cells_disagree": int((~agree).sum()),
             "cells_union": int(union), "disagree_big": int((np.abs(dz) > 3 * tol).sum())}
    cells = (x0 + ((both // ny) + 0.5) * cell, y0 + ((both % ny) + 0.5) * cell, dz)
    return x, y, z, stats, cells
