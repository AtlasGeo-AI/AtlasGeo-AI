# ==============================================================================
# SCRIPT_ID: lidar_classify_calibration_profile
# DESCRIPTION: Perfil del terreno (llano/ondulado/escarpado) y configuraciones candidatas del filtro de suelo.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Perfil del terreno (llano/ondulado/escarpado) y configuraciones candidatas del filtro de suelo."""

from __future__ import annotations

from typing import Any

import numpy as np


NOISE = {"type": "filters.outlier", "method": "statistical", "mean_k": 8, "multiplier": 3.0}

NO_NOISE = {"type": "filters.range", "limits": "Classification![7:7]"}

ONLY_GROUND = {"type": "filters.range", "limits": "Classification[2:2]"}


def terrain_profile(x: np.ndarray, y: np.ndarray, z: np.ndarray, cell: float = 5.0) -> dict[str, Any]:
    """Pendiente y rugosidad a partir del punto más bajo por celda (aproxima el terreno sin clasificar)."""
    ix = np.floor((x - x.min()) / cell).astype(np.int64)
    iy = np.floor((y - y.min()) / cell).astype(np.int64)
    nx, ny = int(ix.max()) + 1, int(iy.max()) + 1
    lo = np.full(nx * ny, np.inf)
    hi = np.full(nx * ny, -np.inf)
    key = ix * ny + iy
    np.minimum.at(lo, key, z)
    np.maximum.at(hi, key, z)
    valid = np.isfinite(lo)
    lo, hi = lo.reshape(nx, ny), hi.reshape(nx, ny)
    v = valid.reshape(nx, ny)
    slopes = []
    for a, b, va, vb in ((lo[1:, :], lo[:-1, :], v[1:, :], v[:-1, :]), (lo[:, 1:], lo[:, :-1], v[:, 1:], v[:, :-1])):
        m = va & vb
        if m.any():
            slopes.append(np.abs(a[m] - b[m]) / cell)
    s = np.concatenate(slopes) if slopes else np.array([0.0])
    deg = np.degrees(np.arctan(s))
    rng_cells = (hi - lo)[v]
    p50, p90 = float(np.percentile(deg, 50)), float(np.percentile(deg, 90))
    tall = float((rng_cells > 3.0).mean()) if rng_cells.size else 0.0
    if p90 > 25 or p50 > 15:
        label = "escarpado"
    elif p50 > 6 or p90 > 15:
        label = "ondulado"
    else:
        label = "llano"
    return {"label": label, "slope_p50_deg": round(p50, 1), "slope_p90_deg": round(p90, 1),
            "relief_m": round(float(np.ptp(lo[v])), 1), "tall_cells_pct": round(100 * tall, 1), "objects_dense": tall > 0.30}


def candidates(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Configuraciones de filtro de suelo a probar, según el tipo de terreno."""
    lab, dense = profile["label"], profile["objects_dense"]
    base = {
        "llano": [(0.05, 16, 0.3), (0.08, 16, 0.5), (0.10, 24, 0.4), (0.15, 24, 0.5)],
        "ondulado": [(0.15, 16, 0.4), (0.25, 16, 0.5), (0.25, 24, 0.6), (0.35, 20, 0.6), (0.45, 20, 0.8)],
        "escarpado": [(0.35, 12, 0.6), (0.50, 12, 0.8), (0.60, 16, 1.0), (0.80, 16, 1.2), (0.50, 20, 1.0)],
    }[lab]
    if dense:                                   # ciudad / mucho objeto: la ventana debe superar a los edificios
        base = [(s, max(w, 32), t) for s, w, t in base[:3]] + [(base[0][0], 48, base[0][2])]
    out = [{"name": f"SMRF pend {s} ventana {w} umbral {t}", "method": "smrf",
            "params": {"cell": 1.0, "slope": s, "window": float(w), "threshold": t, "scalar": 1.25}} for s, w, t in base]
    rig = {"llano": 3, "ondulado": 2, "escarpado": 1}[lab]
    out.append({"name": f"CSF tela 1.0 rigidez {rig}", "method": "csf",
                "params": {"resolution": 1.0, "threshold": 0.5, "rigidness": rig, "smooth": True}})
    out.append({"name": f"CSF tela 2.0 rigidez {rig}", "method": "csf",
                "params": {"resolution": 2.0, "threshold": 0.8, "rigidness": rig, "smooth": True}})
    return out


def _ground_stage(c: dict[str, Any]) -> dict[str, Any]:
    t = {"smrf": "filters.smrf", "csf": "filters.csf", "pmf": "filters.pmf"}[c["method"]]
    return {"type": t, **c["params"]}
