# ==============================================================================
# SCRIPT_ID: lidar_raster_gaps
# DESCRIPTION: Rellena con una superficie SUAVE los huecos del MDT donde no hay puntos de suelo (vegetación densa,
#   edificios, agua, sombras del escaneo). El TIN une los puntos de suelo más cercanos con triángulos PLANOS: en un hueco
#   grande quedan facetas que estropean el relieve y las curvas de nivel. Aquí esas celdas se recalculan con la ecuación
#   biarmónica (placa delgada), que continúa la pendiente del terreno medido alrededor. Las celdas con suelo cerca no cambian.
# INPUTS: {"dem": "ndarray 2D (MDT)", "count": "ndarray 2D (puntos de suelo por celda)", "res": "float m"}
# OUTPUTS: {"dem": "ndarray 2D", "stats": "dict"}
# DEPENDENCIES: [numpy, scipy]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core.pdal_cli import NODATA

MAX_BIHARMONIC_CELLS = 150_000      # hueco mayor: Laplace iterativo (más plano, pero sin facetas y con RAM acotada)
MAX_COMPONENT_CELLS = 3_000_000     # hueco enorme (lago, bosque entero): se deja el TIN
MAX_DIRECT_CELLS = 600_000          # Laplace con solución directa; más grande, gradiente conjugado


def ground_spacing(count: np.ndarray, valid: np.ndarray, res: float) -> float | None:
    """Separación media entre puntos de suelo (m) dentro del área con MDT. None si no hay suelo."""
    n = float(count[valid].sum())
    if n <= 0:
        return None
    return float(np.sqrt(valid.sum() * res * res / n))


def _laplacian(dom: np.ndarray):
    """Laplaciano de 5 puntos sobre las celdas `dom` (borde libre: vecinos fuera de `dom` no cuentan)."""
    from scipy import sparse

    h, w = dom.shape
    ids = np.flatnonzero(dom.ravel())
    idx = -np.ones(h * w, dtype=np.int64)
    idx[ids] = np.arange(ids.size)
    rr, cc = np.divmod(ids, w)
    rows, cols = [], []
    deg = np.zeros(ids.size)
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        r2, c2 = rr + dr, cc + dc
        ok = (r2 >= 0) & (r2 < h) & (c2 >= 0) & (c2 < w)
        j = np.full(ids.size, -1, dtype=np.int64)
        j[ok] = idx[r2[ok] * w + c2[ok]]
        ok &= j >= 0
        rows.append(np.flatnonzero(ok))
        cols.append(j[ok])
        deg += ok
    r_all, c_all = np.concatenate(rows), np.concatenate(cols)
    lap = sparse.csr_matrix((np.ones(r_all.size), (r_all, c_all)), shape=(ids.size, ids.size)) - sparse.diags(deg)
    return lap.tocsr(), ids


def _solve_biharmonic(sub: np.ndarray, dom: np.ndarray, unknown: np.ndarray) -> np.ndarray | None:
    """Valores de las celdas `unknown` que hacen la superficie biarmónica (Δ²z = 0) con el resto de `dom` como dato."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    lap, ids = _laplacian(dom)
    bil = (lap @ lap).tocsr()
    unk = unknown.ravel()[ids]
    if not unk.any() or unk.all():
        return None
    zk = sub.ravel()[ids][~unk]
    a = bil[unk][:, unk]
    b = -(bil[unk][:, ~unk] @ zk)
    x = spsolve(sparse.csc_matrix(a), b)
    return x if np.all(np.isfinite(x)) else None


def _solve_laplace(sub: np.ndarray, dom: np.ndarray, unknown: np.ndarray) -> np.ndarray | None:
    """Valores de las celdas `unknown` que hacen la superficie armónica (Δz = 0): nunca sale del rango del borde."""
    from scipy import sparse
    from scipy.sparse.linalg import cg, spsolve

    lap, ids = _laplacian(dom)
    unk = unknown.ravel()[ids]
    if not unk.any() or unk.all():
        return None
    zk = sub.ravel()[ids][~unk]
    a = -lap[unk][:, unk]                                  # definida positiva
    b = lap[unk][:, ~unk] @ zk
    if int(unk.sum()) <= MAX_DIRECT_CELLS:
        x = spsolve(sparse.csc_matrix(a), b)
    else:
        x0 = np.full(int(unk.sum()), float(np.mean(zk)))
        try:
            x, _ = cg(a, b, x0=x0, maxiter=5000, rtol=1e-6)
        except TypeError:                                  # scipy antiguo
            x, _ = cg(a, b, x0=x0, maxiter=5000, tol=1e-6)
    return x if np.all(np.isfinite(x)) else None


def fill_gaps_smooth(dem: np.ndarray, count: np.ndarray, res: float, nodata: float = NODATA, *,
                     count_all: np.ndarray | None = None, gap_m: float | None = None, pad_cells: int = 3,
                     tick: Any = None) -> tuple[np.ndarray, dict[str, Any]]:
    """Devuelve (MDT float32, estadísticas). `count` = nº de puntos de suelo por celda (misma rejilla que `dem`).

    Hueco = celda del MDT a más de `gap_m` del punto de suelo más cercano (por defecto el mayor de 1 m, 2 celdas y 3 veces
    la separación típica del suelo: los triángulos normales entre puntos vecinos no cuentan como hueco).

    `count_all` (puntos de CUALQUIER clase por celda): las zonas sin ningún punto que tocan el borde del MDT están FUERA de
    la cobertura del vuelo; el TIN las cubre con triángulos alargados entre puntos lejanos. Esas quedan sin dato (no se
    inventa terreno). Un vacío interior sin puntos (p. ej. agua) sí se rellena."""
    from scipy import ndimage as ndi

    dem = np.asarray(dem)
    valid = (dem != nodata) & np.isfinite(dem)
    stats: dict[str, Any] = {"holes": 0, "filled_pct": 0.0, "largest_m2": 0.0, "laplace": 0, "skipped": 0, "gap_m": None,
                             "outside_pct": 0.0}
    if not (res > 0 and np.isfinite(res)) or not valid.any() or not (count > 0).any():
        return dem.astype(np.float32), stats
    dist = ndi.distance_transform_edt(count <= 0) * res
    spacing = ground_spacing(count, valid, res) or res
    gap_m = float(gap_m if gap_m is not None else max(1.0, 2.0 * res, 3.0 * spacing))
    stats["gap_m"] = round(gap_m, 2)
    if count_all is not None:
        void = valid & (ndi.distance_transform_edt(count_all <= 0) * res > gap_m)
        edge = ~ndi.binary_erosion(valid, structure=np.ones((3, 3), bool), border_value=0)   # borde del área con MDT
        vlab, _ = ndi.label(void, structure=np.ones((3, 3), bool))
        out_ids = np.unique(vlab[void & edge])
        outside = np.isin(vlab, out_ids[out_ids > 0])
        if outside.any():
            stats["outside_pct"] = round(100.0 * float(outside.sum()) / float(valid.sum()), 2)
            dem = np.where(outside, nodata, dem)
            valid = valid & ~outside
    # Un hueco cuenta si alguna celda queda a más de `gap_m` del suelo; se recalcula ENTERO (toda la zona conectada más allá
    # de la separación típica): si solo se tomara su interior, el borde seguiría siendo la faceta del TIN.
    far = valid & (dist > max(spacing, res))
    lab0, n0 = ndi.label(far, structure=np.ones((3, 3), bool))
    if n0 == 0:
        return dem.astype(np.float32), stats
    keep = np.unique(lab0[valid & (dist > gap_m)])
    holes = np.isin(lab0, keep[keep > 0])
    # El anillo pegado al hueco que TAMPOCO tiene suelo también se recalcula: la superficie biarmónica toma la pendiente del
    # borde, y ese borde debe ser terreno MEDIDO (celdas con puntos de suelo), no la faceta del TIN.
    holes |= ndi.binary_dilation(holes, structure=np.ones((3, 3), bool), iterations=2) & (count <= 0) & valid
    lab, n = ndi.label(holes)                  # 4 vecinos, como el operador de Laplace: una unión solo por esquina es otro hueco
    if n == 0:
        return dem.astype(np.float32), stats
    work = np.where(valid, dem, np.nan).astype(np.float64)
    out = work.copy()
    filled = np.zeros(dem.shape, dtype=bool)
    h, w = dem.shape
    for i, sl in enumerate(ndi.find_objects(lab), start=1):
        if tick is not None:
            tick()
        r0, r1 = max(sl[0].start - pad_cells, 0), min(sl[0].stop + pad_cells, h)
        c0, c1 = max(sl[1].start - pad_cells, 0), min(sl[1].stop + pad_cells, w)
        comp = lab[r0:r1, c0:c1] == i
        size = int(comp.sum())
        if size > MAX_COMPONENT_CELLS:
            stats["skipped"] += 1
            continue
        dom = valid[r0:r1, c0:c1]
        sub = work[r0:r1, c0:c1]
        touch = ndi.binary_dilation(comp, structure=np.ones((3, 3), bool), iterations=2) & dom & ~comp
        if not touch.any():
            # isla sin terreno medido al lado (p. ej. alrededor de un punto suelto fuera de la cobertura): no hay de dónde
            # interpolar; queda sin dato en vez de inventarla
            out[r0:r1, c0:c1] = np.where(comp, np.nan, out[r0:r1, c0:c1])
            valid[r0:r1, c0:c1] &= ~comp
            stats["skipped"] += 1
            continue
        # el sistema se resuelve SOLO en la parte del dominio conectada al hueco (dominios separados lo dejan singular)
        clab, _ = ndi.label(dom)
        dom = dom & np.isin(clab, np.unique(clab[comp]))
        x = None
        if size <= MAX_BIHARMONIC_CELLS:
            try:
                x = _solve_biharmonic(sub, dom, comp)
            except Exception:  # noqa: BLE001   (matriz singular en un caso raro: se usa Laplace)
                x = None
            if x is not None:
                # La placa delgada puede continuar una pendiente por encima del borde (una cima tapada por vegetación) pero no
                # dispararse: con poco terreno medido alrededor el sistema queda mal condicionado. Fuera de un margen
                # razonable del borde se usa Laplace, que nunca sale del rango del borde.
                rim = sub[dom & ~comp]
                lo, hi = float(np.nanmin(rim)), float(np.nanmax(rim))
                margin = max(3.0, 0.5 * (hi - lo))
                if float(x.min()) < lo - margin or float(x.max()) > hi + margin:
                    x = None
                    stats["unstable"] = stats.get("unstable", 0) + 1
        if x is None:
            stats["laplace"] += 1
            x = _solve_laplace(sub, dom, comp)
            if x is None:
                stats["skipped"] += 1
                continue
        vals = np.full(sub.size, np.nan)
        ids = np.flatnonzero(dom.ravel())
        vals[ids[comp.ravel()[ids]]] = x
        new = vals.reshape(sub.shape)
        out[r0:r1, c0:c1] = np.where(comp, new, out[r0:r1, c0:c1])
        filled[r0:r1, c0:c1] |= comp
        stats["holes"] += 1
        stats["largest_m2"] = max(stats["largest_m2"], round(size * res * res, 1))
    res_dem = np.where(valid & np.isfinite(out), out, np.where(valid, work, nodata))
    stats["filled_pct"] = round(100.0 * float(filled.sum()) / float(valid.sum()), 2)
    stats["spacing_m"] = round(spacing, 3)
    return np.where(valid, res_dem, nodata).astype(np.float32), stats
