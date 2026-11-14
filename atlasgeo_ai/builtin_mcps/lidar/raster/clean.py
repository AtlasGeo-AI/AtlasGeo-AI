# ==============================================================================
# SCRIPT_ID: lidar_raster_clean
# DESCRIPTION: Limpia las «huellas» de edificios y otros objetos en un MDT. Donde un objeto tapó el suelo no hay puntos de
#   suelo; el TIN lo rellena con facetas planas y, en el borde, quedan puntos de alero/muro clasificados como suelo (escalones
#   y mesetas). Se detectan esos huecos (celdas lejos de cualquier punto de suelo) y se rellenan con una superficie LISA
#   (ecuación de Laplace) calculada desde el terreno que los rodea. Solo toca esas zonas: el resto del MDT no cambia.
# INPUTS: {"dem": "ndarray 2D (MDT en rejilla)", "count": "ndarray 2D (puntos de suelo por celda)", "res": "float m"}
# OUTPUTS: {"dem": "ndarray 2D limpio", "stats": "dict"}
# DEPENDENCIES: [numpy, scipy]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.pdal_cli import NODATA  # valor «sin dato» único del módulo (ver pdal_cli)

MAX_COMPONENT_CELLS = 3_000_000       # huecos mayores (bosque entero): se dejan, el TIN ya es suave ahí


def _solve_component(sub: np.ndarray, m: np.ndarray, maxiter: int) -> np.ndarray:
    """Valores de `sub` en la máscara `m` resolviendo Laplace con el borde exterior como dato (parte del valor actual)."""
    from scipy import sparse
    from scipy.sparse.linalg import cg

    h, w = m.shape
    ids = np.flatnonzero(m.ravel())
    idx = -np.ones(m.shape, dtype=np.int64)
    idx.ravel()[ids] = np.arange(ids.size)
    rr, cc = np.divmod(ids, w)
    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    diag = np.zeros(ids.size)
    b = np.zeros(ids.size)
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        r2, c2 = rr + dr, cc + dc
        inside = (r2 >= 0) & (r2 < h) & (c2 >= 0) & (c2 < w)
        r2c, c2c = np.clip(r2, 0, h - 1), np.clip(c2, 0, w - 1)
        j = np.where(inside, idx[r2c, c2c], -1)
        nv = np.where(inside, sub[r2c, c2c], np.nan)
        interior = inside & (j >= 0)
        known = inside & (j < 0) & ~np.isnan(nv)          # dato conocido: borde exterior de la zona
        diag += interior | known                          # vecino fuera del raster o sin dato: no cuenta
        rows.append(np.flatnonzero(interior))
        cols.append(j[interior])
        b[known] += nv[known]
    r_all = np.concatenate(rows) if rows else np.empty(0, dtype=np.int64)
    c_all = np.concatenate(cols) if cols else np.empty(0, dtype=np.int64)
    a = sparse.csr_matrix((-np.ones(r_all.size), (r_all, c_all)), shape=(ids.size, ids.size)) + sparse.diags(diag)
    x0 = sub.ravel()[ids]
    x0 = np.where(np.isnan(x0), np.nanmean(x0) if np.isfinite(x0).any() else 0.0, x0)
    try:
        x, _ = cg(a, b, x0=x0, maxiter=maxiter, rtol=1e-5)
    except TypeError:                                     # scipy antiguo
        x, _ = cg(a, b, x0=x0, maxiter=maxiter, tol=1e-5)
    return x


def clean_object_traces(dem: np.ndarray, count: np.ndarray, res: float, nodata: float = NODATA, *,
                        hole_m: float | None = None, rim_m: float | None = None, min_area_m2: float = 9.0,
                        tol_m: float = 0.12, max_slope_deg: float = 8.0, maxiter: int = 1500,
                        tick: Any = None) -> tuple[np.ndarray, dict[str, Any]]:
    """Devuelve (MDT limpio float32, estadísticas). `count` = nº de puntos de suelo por celda (misma rejilla que `dem`).

    Es una corrección QUIRÚRGICA, no un suavizado:
    - Dentro de un hueco (donde un objeto tapó el suelo) la superficie se interpola desde el terreno que lo rodea: si los
      vecinos son planos queda plano; si un lado está más alto, queda una rampa pareja.
    - En la franja de ~2 m alrededor del hueco (donde quedan puntos de alero/muro) se corrige SOLO la celda que queda POR
      ENCIMA de esa superficie más de `tol_m` (+ un margen que crece con la pendiente); lo demás conserva su detalle.
    - Fuera de ahí el MDT no cambia.
    - SOLO en terreno llano o de poca pendiente: los edificios están en zonas bajas. Si el terreno que rodea el hueco
      supera `max_slope_deg` (cerros y pies de cerro, donde los huecos son árboles y no casas) NO se toca."""
    from scipy import ndimage as ndi

    dem = np.asarray(dem)
    if not (res > 0 and np.isfinite(res)):          # resolución inválida: no se toca el MDT (evita dividir por cero)
        return dem.astype(np.float32), {"filled_pct": 0.0, "changed_pct": 0.0, "objects": 0, "skipped_hills": 0}
    valid = (dem != nodata) & np.isfinite(dem)       # NaN (nodata declarado como NaN) tampoco es dato
    if not valid.any():
        return dem.astype(np.float32), {"filled_pct": 0.0, "changed_pct": 0.0, "objects": 0, "skipped_hills": 0}
    dist = ndi.distance_transform_edt(count <= 0) * res           # distancia al punto de suelo más cercano
    typ = float(np.median(dist[valid]))                           # espaciado típico del suelo (nubes ralas: huecos naturales mayores)
    hole_m = float(hole_m if hole_m is not None else max(1.0, 1.5 * res, 6.0 * typ))
    rim_m = float(rim_m if rim_m is not None else hole_m + max(2.0, 2.0 * res))   # solo se corrigen celdas anómalas: ensanchar no desenfoca
    holes = (dist > hole_m) & valid
    lab, n = ndi.label(holes)
    if n == 0:
        return dem.astype(np.float32), {"filled_pct": 0.0, "changed_pct": 0.0, "objects": 0, "skipped_hills": 0}
    area = ndi.sum(np.ones(lab.shape, dtype=np.uint8), lab, index=np.arange(1, n + 1)) * res * res
    holes = np.isin(lab, 1 + np.flatnonzero(area >= min_area_m2))
    mask = (ndi.distance_transform_edt(~holes) * res <= rim_m) & valid       # hueco + franja (círculo, cubre esquinas)
    work = np.where(valid, dem, np.nan).astype(np.float64)
    surf = work.copy()
    lab2, _ = ndi.label(mask)
    # pendiente REGIONAL (escala ~3 m) del terreno medido: sirve para dejar en paz cerros y pies de cerro
    wv = valid.astype(np.float64)
    sg = max(1.5, 3.0 / res)
    reg = ndi.gaussian_filter(np.where(valid, dem, float(np.mean(dem[valid]))) * wv, sg) / np.maximum(ndi.gaussian_filter(wv, sg), 1e-6)
    gyr, gxr = np.gradient(reg, res)
    slope_deg = np.degrees(np.arctan(np.hypot(gxr, gyr)))
    pad = int(np.ceil(8.0 / res)) + 2
    active = np.zeros(dem.shape, dtype=bool)
    done = skipped = hills = 0
    for i, sl in enumerate(ndi.find_objects(lab2), start=1):
        if tick is not None:
            tick()
        r0, r1 = max(sl[0].start - 2, 0), min(sl[0].stop + 2, dem.shape[0])
        c0, c1 = max(sl[1].start - 2, 0), min(sl[1].stop + 2, dem.shape[1])
        m = lab2[r0:r1, c0:c1] == i
        if int(m.sum()) > MAX_COMPONENT_CELLS:
            skipped += 1
            continue
        # ¿terreno llano alrededor? (anillo de ~8 m fuera del hueco y su franja, donde no hay contaminación)
        R0, R1 = max(sl[0].start - pad, 0), min(sl[0].stop + pad, dem.shape[0])
        C0, C1 = max(sl[1].start - pad, 0), min(sl[1].stop + pad, dem.shape[1])
        comp = lab2[R0:R1, C0:C1] == i
        ring = (ndi.distance_transform_edt(~comp) * res <= 8.0) & ~mask[R0:R1, C0:C1] & valid[R0:R1, C0:C1]
        if int(ring.sum()) >= 30 and float(np.percentile(slope_deg[R0:R1, C0:C1][ring], 80)) > max_slope_deg:
            hills += 1
            continue
        x = _solve_component(surf[r0:r1, c0:c1].copy(), m, maxiter)
        surf[r0:r1, c0:c1].flat[np.flatnonzero(m.ravel())] = x           # .flat escribe sobre la vista (ravel() daría una copia)
        active[R0:R1, C0:C1] |= comp
        done += 1
    # Tolerancia que CRECE con la pendiente (en ladera el terreno real se aparta de la interpolación más que en plano) y de un
    # solo sentido: el alero/muro contamina HACIA ARRIBA; una celda más baja es relieve legítimo (zanja, cuneta) y no se toca.
    # la pendiente se mide sobre la superficie INTERPOLADA dentro de la máscara (el MDT original trae ahí los escalones
    # de alero/muro, que parecerían «pendiente fuerte» y dejarían pasar justo lo que hay que corregir)
    base = np.where(mask, surf, work)
    fill = np.where(valid, base, np.nanmean(work)).astype(np.float64)
    wgt = valid.astype(np.float64)
    sm = ndi.gaussian_filter(fill * wgt, 2.0) / np.maximum(ndi.gaussian_filter(wgt, 2.0), 1e-6)
    gy, gx = np.gradient(sm, res)
    tol_arr = tol_m + (res + 0.5) * np.hypot(gx, gy)                      # tan(pendiente) x (error de posición de la celda + 0.5 m)
    anomalous = (work - surf) > tol_arr
    replace = (holes | (mask & anomalous)) & active                       # hueco entero + celdas anómalas de la franja (solo zonas llanas)
    out = np.where(replace, surf, work)
    res_dem = np.where(valid, out, nodata).astype(np.float32)
    changed = valid & (np.abs(out - work) > 0.02)
    return res_dem, {"filled_pct": round(100.0 * float(replace.mean()), 2), "changed_pct": round(100.0 * float(changed.mean()), 2),
                     "objects": int(done), "skipped_large": int(skipped), "skipped_hills": int(hills)}
