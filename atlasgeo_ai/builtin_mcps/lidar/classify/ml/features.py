# ==============================================================================
# SCRIPT_ID: lidar_classify_ml_features
# DESCRIPTION: Superficie del suelo y rasgos geométricos por punto para el clasificador ML.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Superficie del suelo y rasgos geométricos por punto para el clasificador ML."""

from __future__ import annotations

from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.ml.device import LIMITS
from atlasgeo_ai.builtin_mcps.lidar.core.io import _dim
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Progress, _noop


K_NEIGHBORS = 32          # vecinos por punto (rasgos a 2 escalas: los 8 primeros y los 32)

K_SMALL = 8

FEATURE_NAMES = [
    "hag", "d8", "r32", "log_density", "zstd8", "zstd32", "zrange32", "z_minus_mean32",
    "z_minus_min32", "max_minus_z32", "lin8", "pla8", "sph8", "curv8", "nz8", "lin32", "pla32",
    "sph32", "curv32", "nz32", "omni32", "intensity", "return_number", "number_of_returns",
    "return_ratio", "is_last", "red", "green", "blue", "exg",
]


def estimate_params(x: "np.ndarray", y: "np.ndarray") -> dict[str, float]:
    """Parámetros desde la nube: densidad real (celdas ocupadas), espaciado y celda de la grilla de suelo."""
    n = int(x.shape[0])
    ext = max(float(x.max() - x.min()), float(y.max() - y.min()), 1.0)
    probe = ext / 300.0
    ix = np.floor((x - x.min()) / probe).astype(np.int64)
    iy = np.floor((y - y.min()) / probe).astype(np.int64)
    occupied = np.unique(iy * (int(ix.max()) + 1) + ix).size
    area = max(occupied * probe * probe, 1e-6)
    density = n / area
    spacing = 1.0 / max(density, 1e-6) ** 0.5
    cell = float(min(max(spacing * 3.0, 0.5), 5.0))
    while (ext / cell) ** 2 > 12_000_000:
        cell *= 1.5
    return {"points": n, "density_pts_m2": round(density, 3), "spacing_m": round(spacing, 3), "cell_m": round(cell, 3),
            "extent_m": round(ext, 1)}


def _cell_min(x, y, z, cell):
    minx, miny = float(x.min()), float(y.min())
    ix = np.floor((x - minx) / cell).astype(np.int64)
    iy = np.floor((y - miny) / cell).astype(np.int64)
    nx, ny = int(ix.max()) + 1, int(iy.max()) + 1
    cid = iy * nx + ix
    order = np.argsort(cid, kind="stable")
    cs, zs = cid[order], z[order]
    starts = np.flatnonzero(np.r_[True, cs[1:] != cs[:-1]])
    grid = np.full(nx * ny, np.nan)
    grid[cs[starts]] = np.minimum.reduceat(zs, starts)
    return grid.reshape(ny, nx), minx, miny


def ground_surface(x, y, z, cell: float, max_window_m: float | None = None) -> tuple["np.ndarray", dict[str, float]]:
    """Altura sobre el suelo por punto. La pendiente y la tolerancia se estiman de la nube (no hay que calibrarlas)."""
    from scipy import ndimage as ndi

    zmin, minx, miny = _cell_min(x, y, z, cell)
    valid = ~np.isnan(zmin)
    if not valid.any():
        raise RuntimeError("La nube no tiene puntos válidos.")
    if not valid.all():
        idx = ndi.distance_transform_edt(~valid, return_distances=False, return_indices=True)
        surf = zmin[tuple(idx)]
    else:
        surf = zmin.copy()
    smooth = ndi.median_filter(surf, size=3)
    gy, gx = np.gradient(smooth, cell)
    slope = float(np.clip(np.nanpercentile(np.hypot(gx, gy), 90), 0.12, 1.0))     # tan(pendiente) del terreno
    extent = max(surf.shape) * cell
    max_window = float(max_window_m or min(max(extent / 4.0, 20.0), 45.0))         # objeto más grande a quitar (edificio)
    dh0, dh_max = 0.25 + 0.1 * cell, 3.0
    radii, r = [], 1
    while r * cell * 2 < max_window:
        radii.append(r)
        r = r + 1 if r < 3 else int(round(r * 1.6))
    prev = 0
    for r in radii:
        opened = ndi.grey_opening(surf, size=(2 * r + 1, 2 * r + 1))
        dh = min(dh0 + slope * (r - prev) * cell, dh_max)
        surf = np.where((surf - opened) > dh, opened, surf)
        prev = r
    ny, nx = surf.shape
    fx = np.clip((x - minx) / cell - 0.5, 0, nx - 1)
    fy = np.clip((y - miny) / cell - 0.5, 0, ny - 1)
    dtm_at = ndi.map_coordinates(surf, [fy, fx], order=1, mode="nearest")
    hag = z - dtm_at
    low = hag[np.abs(hag) < 0.8]
    med = float(np.median(low)) if low.size else 0.0
    mad = float(np.median(np.abs(low - med))) if low.size else 0.05
    tol = float(np.clip(4.0 * 1.4826 * mad + 0.05, 0.15, 0.6))
    return hag, {"slope_tan": round(slope, 3), "window_m": round(max_window, 1), "ground_tol_m": round(tol, 3)}


def _eig_feats(nb: "np.ndarray") -> tuple["np.ndarray", ...]:
    c = nb - nb.mean(axis=1, keepdims=True)
    cov = np.einsum("nki,nkj->nij", c, c) / nb.shape[1]
    w, v = np.linalg.eigh(cov)                                   # ascendente
    w = np.clip(w, 1e-12, None)
    l3, l2, l1 = w[:, 0], w[:, 1], w[:, 2]
    tot = l1 + l2 + l3
    lin, pla, sph = (l1 - l2) / l1, (l2 - l3) / l1, l3 / l1
    curv = l3 / tot
    nz = np.abs(v[:, 2, 0])                                      # componente Z de la normal (autovector menor)
    omni = np.cbrt(l1 * l2 * l3)
    return lin, pla, sph, curv, nz, omni


def compute_features(x, y, z, hag, extras: dict[str, Any], tree=None, progress: Progress = _noop):
    """Matriz (n, len(FEATURE_NAMES)) float32. Lo que el formato LAS no trae va como NaN (el modelo lo tolera)."""
    from scipy.spatial import cKDTree

    n = x.shape[0]
    pts = np.column_stack([x - x.min(), y - y.min(), z - z.min()])
    tree = tree or cKDTree(pts)
    F = np.full((n, len(FEATURE_NAMES)), np.nan, dtype=np.float32)
    col = {name: i for i, name in enumerate(FEATURE_NAMES)}
    F[:, col["hag"]] = hag
    for start in range(0, n, LIMITS.chunk):
        sl = slice(start, min(start + LIMITS.chunk, n))
        progress("")
        d, idx = tree.query(pts[sl], k=min(K_NEIGHBORS, n), workers=-1)
        if d.ndim == 1:
            d, idx = d[:, None], idx[:, None]
        nb = pts[idx]                                          # (m, K, 3)
        zz = nb[:, :, 2]
        k8 = min(K_SMALL, nb.shape[1])
        F[sl, col["d8"]] = d[:, 1:k8].mean(axis=1) if k8 > 1 else 0
        r = np.maximum(d[:, -1], 1e-3)
        F[sl, col["r32"]] = r
        F[sl, col["log_density"]] = np.log(nb.shape[1] / (np.pi * r * r))
        F[sl, col["zstd8"]] = zz[:, :k8].std(axis=1)
        F[sl, col["zstd32"]] = zz.std(axis=1)
        F[sl, col["zrange32"]] = zz.max(axis=1) - zz.min(axis=1)
        zc = pts[sl, 2]
        F[sl, col["z_minus_mean32"]] = zc - zz.mean(axis=1)
        F[sl, col["z_minus_min32"]] = zc - zz.min(axis=1)
        F[sl, col["max_minus_z32"]] = zz.max(axis=1) - zc
        if nb.shape[1] >= 4:
            for tag, sub in (("8", nb[:, :k8]), ("32", nb)):
                lin, pla, sph, curv, nzv, omni = _eig_feats(sub)
                F[sl, col["lin" + tag]], F[sl, col["pla" + tag]], F[sl, col["sph" + tag]] = lin, pla, sph
                F[sl, col["curv" + tag]], F[sl, col["nz" + tag]] = curv, nzv
                if tag == "32":
                    F[sl, col["omni32"]] = omni
        if (start // LIMITS.chunk) % 10 == 9 or start + LIMITS.chunk >= n:
            progress(f"rasgos calculados {min(start + LIMITS.chunk, n):,}/{n:,}")
    it = extras.get("intensity")
    if it is not None:
        lo, hi = np.percentile(it, [1, 99])
        F[:, col["intensity"]] = np.clip((it - lo) / max(hi - lo, 1e-9), 0, 1)
    rn, nr = extras.get("return_number"), extras.get("number_of_returns")
    if rn is not None and nr is not None:
        F[:, col["return_number"]], F[:, col["number_of_returns"]] = rn, nr
        F[:, col["return_ratio"]] = rn / np.maximum(nr, 1)
        F[:, col["is_last"]] = (rn == nr).astype(np.float32)
    rgb = [extras.get(c) for c in ("red", "green", "blue")]
    if all(c is not None for c in rgb) and max(float(c.max()) for c in rgb) > 0:
        scale = 65535.0 if max(float(c.max()) for c in rgb) > 255 else 255.0
        r_, g_, b_ = (c / scale for c in rgb)
        F[:, col["red"]], F[:, col["green"]], F[:, col["blue"]] = r_, g_, b_
        F[:, col["exg"]] = (2 * g_ - r_ - b_) / np.maximum(r_ + g_ + b_, 1e-6)
    return F, tree, pts


def _f(F, name):
    return F[:, FEATURE_NAMES.index(name)]


def pseudo_labels(F, tol: float, min_building_h: float = 2.5) -> "np.ndarray":
    """0 = incierto (no se usa para entrenar). Reglas conservadoras: mejor dejar dudas que enseñar errores."""
    hag, curv, nz = _f(F, "hag"), _f(F, "curv32"), _f(F, "nz32")
    d8, exg, nr = _f(F, "d8"), _f(F, "exg"), _f(F, "number_of_returns")
    lab = np.zeros(F.shape[0], dtype=np.int16)
    with np.errstate(invalid="ignore"):
        green = np.nan_to_num(exg, nan=0.0) > 0.08
        multi = np.nan_to_num(nr, nan=1.0) > 1
        med = np.nanmedian(d8)
        mad = np.nanmedian(np.abs(d8 - med)) * 1.4826 + 1e-6
        iso = d8 > med + 8 * mad
        ground = (np.abs(hag) < tol) & (nz > 0.6) & (curv < 0.06)
        flat = (curv < 0.02) & (nz > 0.85)
        wall = (curv < 0.03) & (nz < 0.3)
        building = (hag > min_building_h) & (flat | (wall & (hag > 0.7 * min_building_h))) & ~green & ~multi
        veg = (hag > tol * 1.5) & ~building & ((curv > 0.04) | multi | green) & ~iso
        lab[ground] = 2
        lab[veg & (hag < 0.5)] = 3
        lab[veg & (hag >= 0.5) & (hag < 2.0)] = 4
        lab[veg & (hag >= 2.0)] = 5
        lab[building] = 6
        lab[iso] = 7
        lab[(hag < -max(1.0, 8 * tol)) & ~ground] = 7
        lab[(hag > 120) | (iso & (hag > 10))] = 18
    return lab


def _extras(las) -> dict[str, Any]:
    return {k: _dim(las, k) for k in ("intensity", "return_number", "number_of_returns", "red", "green", "blue")}


def _voxel_thin(x, y, z, s: float) -> "np.ndarray":
    """Índices (ordenados) de un punto por voxel 3D de lado `s` m: baja la densidad conservando la estructura vertical."""
    ix = np.floor((x - x.min()) / s).astype(np.int64)
    iy = np.floor((y - y.min()) / s).astype(np.int64)
    iz = np.floor((z - z.min()) / s).astype(np.int64)
    ny, nz = int(iy.max()) + 1, int(iz.max()) + 1
    return np.sort(np.unique((ix * ny + iy) * nz + iz, return_index=True)[1])


def _prepare(las, progress: Progress, match_spacing: float | None = None):
    """Coordenadas + rasgos de un LAS (núcleo si es enorme). Devuelve dict con todo lo necesario.

    `match_spacing`: espaciado (m) de las nubes con que se entrenó el modelo. Los rasgos (distancias a vecinos, densidad)
    dependen de la densidad: una nube mucho más densa que la de entrenamiento se adelgaza a ese espaciado, se clasifica
    ese subconjunto y el resto hereda la etiqueta de su vecino 3D más cercano."""
    x, y, z = (np.asarray(v, dtype=np.float64) for v in (las.x, las.y, las.z))
    n = x.shape[0]
    core = None
    if match_spacing:
        own = estimate_params(x, y)["spacing_m"]
        if own < 0.7 * match_spacing:
            core = _voxel_thin(x, y, z, match_spacing)
            progress(f"la nube es más densa (espaciado {own} m) que la del entrenamiento ({match_spacing} m): "
                     f"se adelgaza a {core.size:,} puntos para clasificar y el resto hereda la etiqueta")
            if core.size > LIMITS.max_core_points:
                core = np.sort(np.random.default_rng(0).choice(core, LIMITS.max_core_points, replace=False))
            if core.size >= n:
                core = None
    if core is None:
        core = _core_subset(n)
    sel = slice(None) if core is None else core
    xs, ys, zs = x[sel], y[sel], z[sel]
    extras = {k: (None if v is None else v[sel]) for k, v in _extras(las).items()}
    params = estimate_params(xs, ys)
    progress(f"{n:,} puntos · densidad {params['density_pts_m2']} pts/m² · celda {params['cell_m']} m"
             + (f" · núcleo {xs.shape[0]:,} (el resto se propaga)" if core is not None else ""))
    # 1) suelo sin ruido bajo tierra: descarta aislados antes de construir la superficie
    from scipy.spatial import cKDTree

    pts0 = np.column_stack([xs - xs.min(), ys - ys.min(), zs - zs.min()])
    tree = cKDTree(pts0)
    d8 = np.concatenate([tree.query(pts0[i:i + LIMITS.chunk], k=min(9, xs.shape[0]), workers=-1)[0][:, 1:].mean(axis=1)
                         for i in range(0, xs.shape[0], LIMITS.chunk)])
    ok = d8 <= np.median(d8) + 8 * (np.median(np.abs(d8 - np.median(d8))) * 1.4826 + 1e-6)
    progress("estimando la superficie del terreno…")
    hag, gparams = _hag_all(xs, ys, zs, ok, params["cell_m"])
    F, _, pts = compute_features(xs, ys, zs, hag, extras, tree=tree, progress=progress)
    return {"x": x, "y": y, "z": z, "n": n, "core": core, "F": F, "pts": pts, "tree": tree, "params": {**params, **gparams}}


def _hag_all(xs, ys, zs, ok, cell):
    """Superficie del terreno con los puntos no aislados, evaluada en TODOS (los aislados toman la del vecino XY válido)."""
    hag_ok, gparams = ground_surface(xs[ok], ys[ok], zs[ok], cell)
    if ok.all():
        return hag_ok, gparams
    from scipy.spatial import cKDTree

    dtm_ok = zs[ok] - hag_ok
    _, j = cKDTree(np.column_stack([xs[ok], ys[ok]])).query(np.column_stack([xs[~ok], ys[~ok]]), k=1, workers=-1)
    hag = np.empty_like(zs)
    hag[ok] = hag_ok
    hag[~ok] = zs[~ok] - dtm_ok[j]
    return hag, gparams


def _core_subset(n: int) -> "np.ndarray | None":
    if n <= LIMITS.max_core_points:
        return None
    return np.sort(np.random.default_rng(0).choice(n, LIMITS.max_core_points, replace=False))
