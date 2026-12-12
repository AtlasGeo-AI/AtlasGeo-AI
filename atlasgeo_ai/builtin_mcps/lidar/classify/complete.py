# ==============================================================================
# SCRIPT_ID: lidar_classify_complete
# DESCRIPTION: Completa la clasificación ASPRS de una nube que ya tiene el suelo (clase 2): ruido (7, puntos bajo el
#   suelo), edificios (6, techos: superficies lisas, planas y de un solo retorno a más de 2.5 m sobre el suelo), vegetación
#   baja/media/alta (3/4/5 por altura sobre el suelo, desde 0.3 m) y el resto sin clasificar (1, nunca 0). Solo toca puntos 0/1:
#   lo que la nube ya traía clasificado (agua, puentes...) se respeta. Edificios es una aproximación geométrica: revísala.
# INPUTS: {"input_path": "str LAS/LAZ con suelo (2)", "output_path": "str LAS"}
# OUTPUTS: {"dict": "conteo por clase y parámetros usados"}
# DEPENDENCIES: [numpy, scipy, laspy]
# EPSG_TARGET: dynamic (el de la nube; requiere CRS proyectado en metros)
# ==============================================================================

from __future__ import annotations

import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.io import _rm_quiet

CLASS_NAMES = {1: "sin clasificar", 2: "suelo", 3: "vegetación baja", 4: "vegetación media", 5: "vegetación alta",
               6: "edificio", 7: "ruido (punto bajo)", 9: "agua", 17: "puente", 18: "ruido alto"}
BYTES_PER_POINT = 160              # RAM por punto al leer la nube entera (registro LAS + x/y/z/hag float64 + máscaras)
RAM_FRACTION = 0.7                 # parte de la RAM libre que se permite usar


def max_points_for_ram() -> int:
    """Puntos que caben en la RAM libre AHORA (límite automático). Sin psutil: 30 M, conservador."""
    try:
        import psutil
        return int(psutil.virtual_memory().available * RAM_FRACTION / BYTES_PER_POINT)
    except Exception:  # noqa: BLE001
        return 30_000_000


def ground_surface(gx: np.ndarray, gy: np.ndarray, gz: np.ndarray, cell: float, x0: float, y0: float, nx: int, ny: int):
    """Superficie del suelo en rejilla (media de suelo por celda, interpolada en lineal donde falta; fuera, el vecino)."""
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

    ix = np.clip(((gx - x0) / cell).astype(np.int64), 0, nx - 1)
    iy = np.clip(((gy - y0) / cell).astype(np.int64), 0, ny - 1)
    flat = ix * ny + iy
    sums = np.bincount(flat, weights=gz, minlength=nx * ny)
    cnt = np.bincount(flat, minlength=nx * ny)
    has = cnt > 0
    cx, cy = np.divmod(np.flatnonzero(has), ny)
    pts = np.c_[(cx + 0.5) * cell, (cy + 0.5) * cell]
    val = sums[has] / cnt[has]
    surf = np.full(nx * ny, np.nan)
    surf[has] = val
    miss = ~has
    if miss.any():
        mx, my = np.divmod(np.flatnonzero(miss), ny)
        q = np.c_[(mx + 0.5) * cell, (my + 0.5) * cell]
        lin = LinearNDInterpolator(pts, val)(q) if len(pts) >= 3 else np.full(len(q), np.nan)
        bad = ~np.isfinite(lin)
        if bad.any():
            lin[bad] = NearestNDInterpolator(pts, val)(q[bad])
        surf[miss] = lin
    return surf.reshape(nx, ny)


def _roof_cells(x, y, z, multi, cell, x0, y0, nx, ny, max_rms: float, max_multi: float):
    """Celdas cuyos puntos altos forman un plano liso de un solo retorno (techo). Ajuste por mínimos cuadrados por celda."""
    ix = np.clip(((x - x0) / cell).astype(np.int64), 0, nx - 1)
    iy = np.clip(((y - y0) / cell).astype(np.int64), 0, ny - 1)
    f = ix * ny + iy
    n = np.bincount(f, minlength=nx * ny).astype(np.float64)
    # coordenadas locales (respecto al centro de la celda) para que la matriz normal esté bien condicionada
    lx, ly = x - (x0 + (ix + 0.5) * cell), y - (y0 + (iy + 0.5) * cell)
    s = {k: np.bincount(f, weights=v, minlength=nx * ny) for k, v in
         {"x": lx, "y": ly, "z": z, "xx": lx * lx, "yy": ly * ly, "xy": lx * ly, "xz": lx * z, "yz": ly * z}.items()}
    ok = n >= 4
    m = np.zeros((nx * ny, 3, 3))
    m[:, 0, 0], m[:, 0, 1], m[:, 0, 2] = s["xx"], s["xy"], s["x"]
    m[:, 1, 0], m[:, 1, 1], m[:, 1, 2] = s["xy"], s["yy"], s["y"]
    m[:, 2, 0], m[:, 2, 1], m[:, 2, 2] = s["x"], s["y"], n
    rhs = np.stack([s["xz"], s["yz"], s["z"]], -1)
    det = np.linalg.det(m)
    ok &= np.abs(det) > 1e-9
    coef = np.zeros((nx * ny, 3))
    coef[ok] = np.linalg.solve(m[ok], rhs[ok][..., None])[..., 0]
    resid = z - (coef[f, 0] * lx + coef[f, 1] * ly + coef[f, 2])
    rms = np.sqrt(np.bincount(f, weights=resid * resid, minlength=nx * ny) / np.maximum(n, 1))
    multi_frac = np.bincount(f, weights=multi.astype(np.float64), minlength=nx * ny) / np.maximum(n, 1)
    slope_ok = np.hypot(coef[:, 0], coef[:, 1]) < 1.7          # pendiente de techo < ~60°
    roof = ok & (rms <= max_rms) & (multi_frac <= max_multi) & slope_ok
    return roof.reshape(nx, ny), resid


def classify_arrays(x: np.ndarray, y: np.ndarray, z: np.ndarray, cls: np.ndarray, multi: np.ndarray | None = None, *,
                    veg_min: float = 0.3, veg_low: float = 2.0, veg_high: float = 5.0, building_min_h: float = 2.5,
                    min_building_m2: float = 20.0, roof_rms_m: float = 0.08, low_noise_m: float = 0.5,
                    cell: float = 1.0) -> np.ndarray | None:
    """Clases completas de unos puntos que ya tienen el suelo (2). Devuelve una copia (uint8) o None si no hay suelo.
    `multi`: True donde el pulso tuvo varios retornos (None: se asume uno). Sirve por zona (RAM acotada) o para la nube entera."""
    from scipy import ndimage as ndi

    x, y, z = (np.asarray(v, dtype=np.float64) for v in (x, y, z))
    cls = np.asarray(cls).astype(np.uint8).copy()
    ground = cls == 2
    if ground.sum() < 3:
        return None
    multi = np.zeros(len(z), bool) if multi is None else np.asarray(multi, bool)
    x0, y0 = float(x.min()), float(y.min())
    nx, ny = int((x.max() - x0) / cell) + 1, int((y.max() - y0) / cell) + 1
    surf = ground_surface(x[ground], y[ground], z[ground], cell, x0, y0, nx, ny)
    hag = z - ndi.map_coordinates(surf, [(x - x0) / cell - 0.5, (y - y0) / cell - 0.5], order=1, mode="nearest")

    free = (cls == 0) | (cls == 1)                          # solo se clasifica lo que no tiene clase
    noise = free & (hag < -low_noise_m)                     # bajo el terreno: reflejos múltiples, ruido (ASPRS 7 = punto bajo)
    cls[noise] = 7
    free &= ~noise

    # Edificios: techos = superficie lisa, plana y de un solo retorno (los árboles devuelven varios retornos y son rugosos)
    high = free & (hag >= building_min_h)
    building = np.zeros(len(z), bool)
    if high.sum() >= 4:
        roof, resid = _roof_cells(x[high], y[high], z[high], multi[high], cell, x0, y0, nx, ny, roof_rms_m, 0.25)
        lab, n = ndi.label(roof)
        if n:
            area = ndi.sum(np.ones_like(lab), lab, np.arange(1, n + 1)) * cell * cell
            keep = np.isin(lab, 1 + np.flatnonzero(area >= min_building_m2))
            hi_idx = np.flatnonzero(high)
            ix = np.clip(((x[high] - x0) / cell).astype(np.int64), 0, nx - 1)
            iy = np.clip(((y[high] - y0) / cell).astype(np.int64), 0, ny - 1)
            on_roof = keep[ix, iy] & (np.abs(resid) <= max(0.25, 3 * roof_rms_m))
            building[hi_idx[on_roof]] = True
    cls[building] = 6
    free &= ~building

    # a menos de `veg_min` del suelo (asfalto, tierra, pasto al ras que el filtro de suelo no tomó) no es vegetación: queda 1
    veg = free & (hag >= veg_min)
    cls[veg & (hag < veg_low)] = 3
    cls[veg & (hag >= veg_low) & (hag < veg_high)] = 4
    cls[veg & (hag >= veg_high)] = 5
    cls[cls == 0] = 1                                       # «nunca clasificado» -> «sin clasificar»
    return cls


def multi_returns(las) -> np.ndarray | None:
    """True donde el pulso tuvo varios retornos; None si la nube no trae ese dato."""
    try:
        return np.asarray(las.number_of_returns) > 1
    except Exception:  # noqa: BLE001
        return None


def complete_classes(input_path: str, output_path: str, *, veg_min: float = 0.3, veg_low: float = 2.0, veg_high: float = 5.0,
                     building_min_h: float = 2.5, min_building_m2: float = 20.0, roof_rms_m: float = 0.08,
                     low_noise_m: float = 0.5, cell: float = 1.0) -> dict[str, Any]:
    """Escribe en `output_path` la nube con las clases completas. No modifica `input_path`. Lee la nube entera: el límite
    de puntos se calcula con la RAM libre (en el flujo por zonas las clases se completan zona a zona y no hay límite)."""
    import laspy

    if os.path.abspath(input_path) == os.path.abspath(output_path):
        return {"error": "input_path y output_path no pueden coincidir."}
    if not (0 <= veg_min < veg_low < veg_high):
        return {"error": "Debe cumplirse 0 <= veg_min < veg_low < veg_high."}
    limit = max_points_for_ram()
    with laspy.open(input_path) as f:
        if f.header.point_count > limit:
            return {"error": f"La nube tiene {f.header.point_count:,} puntos y con la RAM libre ahora caben ~{limit:,}: "
                             "clasifica por zonas (las clases se completan zona a zona) o libera memoria."}
    las = laspy.read(input_path)
    cls = classify_arrays(las.x, las.y, las.z, las.classification, multi_returns(las), veg_min=veg_min, veg_low=veg_low,
                          veg_high=veg_high, building_min_h=building_min_h, min_building_m2=min_building_m2,
                          roof_rms_m=roof_rms_m, low_noise_m=low_noise_m, cell=cell)
    if cls is None:
        return {"error": "La nube no tiene suelo clasificado (clase 2): clasifica el suelo primero."}
    las.classification = cls
    tmp = output_path + ".part.las"
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    try:
        las.write(tmp)
        os.replace(tmp, output_path)
    finally:
        _rm_quiet(tmp)   # sin lanzar: un .part bloqueado no debe tapar el error original
    counts = {int(k): int(v) for k, v in zip(*np.unique(cls, return_counts=True))}
    return {"input_path": input_path, "output_path": output_path, "total_points": int(len(cls)), "class_counts": counts,
            "class_names": {k: CLASS_NAMES.get(k, f"clase {k}") for k in counts},
            "params": {"veg_min_m": veg_min, "veg_low_m": veg_low, "veg_high_m": veg_high, "building_min_h_m": building_min_h,
                       "min_building_m2": min_building_m2, "roof_rms_m": roof_rms_m, "low_noise_m": low_noise_m}}
