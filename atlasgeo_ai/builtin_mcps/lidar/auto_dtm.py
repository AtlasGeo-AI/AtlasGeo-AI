# ==============================================================================
# SCRIPT_ID: lidar_auto_dtm
# DESCRIPTION: MDT automático y calibrado SIN puntos de control. (1) Perfila el terreno
#   (llano / ondulado / escarpado, objetos densos) desde una ventana pequeña que elige el
#   usuario; (2) prueba varias configuraciones del filtro de suelo de PDAL (SMRF/CSF) y las
#   puntúa con validación cruzada: aparta ~5 % de los puntos de suelo, interpola con el
#   resto (TIN) y mide el error en los apartados, más cobertura y picos; (3) aplica la
#   ganadora a toda la nube por teselas (RAM acotada), limpia picos del suelo con la
#   mediana local, construye la malla TIN con PDAL, rellena huecos pequeños y suaviza
#   ligeramente para que no se noten los triángulos. Devuelve un informe de calidad por tesela.
# INPUTS: {"input_path": "str .las/.laz", "output_path": "str .tif", "bbox": "[minx,miny,maxx,maxy] ventana de calibración"}
# OUTPUTS: {"dict": "reporte: perfil, tabla de candidatos, parámetros elegidos, calidad (RMSE/P95/picos/huecos)"}
# DEPENDENCIES: [laspy, numpy, scipy, rasterio, pdal (ejecutable)]
# EPSG_TARGET: dynamic (CRS proyectado en metros)
# ==============================================================================
"""MDT automático: perfil de terreno + calibración por validación cruzada + TIN limpio."""

from __future__ import annotations

import math
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Any, Callable

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.pdal_cli import NODATA
from atlasgeo_ai.builtin_mcps.lidar.ml_classify import Cancelled, lowest_per_cell  # noqa: F401  (lowest_per_cell se reexporta)

Progress = Callable[[str], None]


def _noop(_msg: str) -> None:
    return None


NOISE = {"type": "filters.outlier", "method": "statistical", "mean_k": 8, "multiplier": 3.0}
NO_NOISE = {"type": "filters.range", "limits": "Classification![7:7]"}
ONLY_GROUND = {"type": "filters.range", "limits": "Classification[2:2]"}
TILE_TARGET_POINTS = 5_000_000
TILE_BUFFER_M = 25.0
MAX_TILES = 200


def _pct(progress: Progress, span: tuple[int, int], frac: float, msg: str) -> None:
    """Mensaje de avance con porcentaje global: `[ 37%] texto`. `span` = tramo (%) que ocupa esta etapa."""
    pct = int(span[0] + (span[1] - span[0]) * min(max(frac, 0.0), 1.0))
    progress(f"[{pct:3d}%] {msg}")


def thin_cell_for(resolution: float) -> float:
    """Celda (m) del adelgazado previo: ¼ de la resolución del MDT, entre 10 y 50 cm."""
    return float(min(max(resolution / 4.0, 0.10), 0.50))


def _thin_file(path: str, cell: float, x0: float, y0: float) -> None:
    """Adelgaza un archivo de tesela en el sitio (quita duplicados entre bloques) si aún sobra redundancia."""

    las = pdal_cli.read_las(path)
    n = len(las.points)
    if n < 1000:
        return
    idx = lowest_per_cell(np.asarray(las.x), np.asarray(las.y), np.asarray(las.z), cell, x0, y0)
    if idx.size < 0.85 * n:
        las.points = las.points[idx]
        las.write(path)


def _read_window(path: str, bbox: list[float], progress: Progress, span: tuple[int, int], what: str, thin_cell: float | None = None):
    """Lee una ventana de la nube informando el avance (en nubes enormes tarda minutos).
    Con `thin_cell`, cada bloque se adelgaza (punto más bajo por celda) al leerlo: una ventana de 200×200 m puede tener
    decenas de millones de puntos y los filtros de suelo serían inviables sin esto."""
    import laspy

    minx, miny, maxx, maxy = bbox
    with pdal_cli.open_las(path) as reader:
        h = reader.header
        total = max(int(h.point_count), 1)
        ox, oy = float(h.mins[0]), float(h.mins[1])
        parts, seen = [], 0
        for chunk in reader.chunk_iterator(2_000_000):
            progress("")
            x, y = np.asarray(chunk.x), np.asarray(chunk.y)
            m = (x >= minx) & (x <= maxx) & (y >= miny) & (y <= maxy)
            if m.any():
                sub = chunk.array[m]
                if thin_cell:
                    idx = lowest_per_cell(x[m], y[m], np.asarray(chunk.z)[m], thin_cell, ox, oy)
                    sub = sub[idx]
                parts.append(sub)
            seen += len(chunk)
            if int(seen * 20 / total) != int((seen - len(chunk)) * 20 / total) or seen >= total:      # ~cada 5 %
                _pct(progress, span, seen / total, f"{what}: leídos {seen:,} de {total:,} puntos")
        arr = np.concatenate(parts) if parts else np.empty(0, dtype=h.point_format.dtype())
    las = laspy.LasData(h)
    las.points = laspy.ScaleAwarePointRecord(arr, h.point_format, h.scales, h.offsets)
    if thin_cell and len(las.points) > 1000:                    # duplicados entre bloques
        idx = lowest_per_cell(np.asarray(las.x), np.asarray(las.y), np.asarray(las.z), thin_cell, ox, oy)
        las.points = las.points[idx]
    return las


def deps_error() -> str | None:
    try:
        import laspy  # noqa: F401
        import rasterio  # noqa: F401
        import scipy  # noqa: F401
    except ImportError as exc:
        return f"Falta una dependencia para el MDT automático: {exc}"
    if pdal_cli.find_pdal_exe() is None:
        return "El MDT automático necesita PDAL (ejecutable `pdal` de QGIS/OSGeo4W, conda o ATLASGEO_PDAL_EXE)."
    return None


def _pdal(spec: list[dict[str, Any]], timeout: int = 3600, cancel: Progress = _noop) -> None:
    """Ejecuta un pipeline de PDAL como subproceso CANCELABLE: `cancel("")` se consulta cada ~0,4 s y, si el usuario
    pulsó Detener (lanza `Cancelled`), el proceso de PDAL se mata en el acto en vez de seguir minutos."""
    import json
    import subprocess

    exe = pdal_cli.find_pdal_exe()
    if exe is None:
        raise RuntimeError("No se encontró PDAL.")
    with tempfile.TemporaryDirectory(prefix="atlasgeo_pdal_") as td:
        pipe = os.path.join(td, "pipeline.json")
        with open(pipe, "w", encoding="utf-8") as fh:
            json.dump({"pipeline": spec}, fh)
        with open(os.path.join(td, "out.txt"), "w+", encoding="utf-8", errors="replace") as log:
            proc = subprocess.Popen([exe, "pipeline", pipe], stdout=log, stderr=subprocess.STDOUT, env=pdal_cli._geo_env(exe))
            t0 = time.time()
            try:
                while proc.poll() is None:
                    time.sleep(0.4)
                    cancel("")
                    if time.time() - t0 > timeout:
                        raise RuntimeError(f"PDAL superó el tiempo máximo ({timeout} s)")
            except BaseException:
                proc.kill()
                proc.wait()
                raise
            if proc.returncode != 0:
                log.seek(0)
                raise RuntimeError((log.read() or f"pdal terminó con código {proc.returncode}").strip()[-800:])


# ------------------------------------------------------------------------------
# Perfil del terreno y candidatos
# ------------------------------------------------------------------------------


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


# ------------------------------------------------------------------------------
# Métricas (validación cruzada sin puntos de control)
# ------------------------------------------------------------------------------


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


# ------------------------------------------------------------------------------
# Consenso entre dos métodos de suelo
# ------------------------------------------------------------------------------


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


# ------------------------------------------------------------------------------
# Calibración en una ventana
# ------------------------------------------------------------------------------


def _read_ground(path: str):

    if not os.path.isfile(path):
        return np.empty(0), np.empty(0), np.empty(0)
    las = pdal_cli.read_las(path)
    return np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)


def calibrate(input_path: str, bbox: list[float], progress: Progress = _noop, resolution: float = 1.0,
              span: tuple[int, int] = (0, 100), label: str = "Calibración") -> dict[str, Any]:
    """Prueba candidatos de filtro de suelo en `bbox` y devuelve el mejor por validación cruzada."""
    err = deps_error()
    if err:
        return {"error": err}

    t0 = time.time()
    b = 20.0
    read_end = span[0] + (span[1] - span[0]) * 0.25          # leer la ventana ≈ 25 % del tramo; el resto, los candidatos
    _pct(progress, span, 0.0, f"{label}: leyendo la ventana de calibración…")
    las = _read_window(input_path, [bbox[0] - b, bbox[1] - b, bbox[2] + b, bbox[3] + b], progress, (span[0], int(read_end)), label,
                       thin_cell_for(resolution))
    return calibrate_las(las, bbox, progress, resolution, (int(read_end), span[1]), label, t0)


def calibrate_las(las, bbox: list[float], progress: Progress = _noop, resolution: float = 1.0,
                  cspan: tuple[int, int] = (0, 100), label: str = "Calibración", t0: float | None = None) -> dict[str, Any]:
    """Calibración sobre una región YA cargada (`las`, idealmente adelgazada): perfila, prueba candidatos y puntúa."""
    t0 = t0 or time.time()
    n = len(las.points)
    if n < 2000:
        return {"error": f"La ventana casi no tiene puntos ({n}). Dibuja una zona sobre la nube (≈200×200 m)."}
    x, y, z = np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)
    profile = terrain_profile(x, y, z)
    cands = candidates(profile)
    _pct(progress, cspan, 0.0, f"{label}: terreno {profile['label']} (pendiente mediana {profile['slope_p50_deg']}°, "
                               f"P90 {profile['slope_p90_deg']}°) · {n:,} puntos · {len(cands)} configuraciones a probar")
    tmp = tempfile.mkdtemp(prefix="atlasgeo_autodtm_")
    rng = np.random.default_rng(7)
    rows: list[dict[str, Any]] = []
    try:
        src = os.path.join(tmp, "window.las")
        las.write(src)
        for i, c in enumerate(cands, 1):
            progress("")
            out = os.path.join(tmp, f"g{i}.las")
            t1 = time.time()
            _pct(progress, cspan, (i - 1) / len(cands), f"{label}: configuración {i}/{len(cands)} — probando {c['name']}…")
            try:
                _pdal([{"type": "readers.las", "filename": src}, NOISE, NO_NOISE, _ground_stage(c), ONLY_GROUND,
                       {"type": "writers.las", "filename": out, "forward": "all"}], 300, progress)
                gx, gy, gz = _read_ground(out)
                core = (gx >= bbox[0]) & (gx <= bbox[2]) & (gy >= bbox[1]) & (gy <= bbox[3])
                gx, gy, gz = gx[core], gy[core], gz[core]
                if len(gx) >= 80:
                    tx, ty, tz = thin_mean(gx, gy, gz, 0.5)
                    keep = local_spikes(tx, ty, tz)
                    m = holdout(tx[keep], ty[keep], tz[keep], rng)
                    cov = _cover(tx[keep], ty[keep], bbox)
                    row = {"candidate": c, "ground_points": int(len(gx)), "ground_pct": round(100 * len(gx) / n, 1),
                           "cover_pct": round(100 * cov, 1), "spikes_pct": round(100 * float((~keep).mean()), 2),
                           "score": round(_score(m, cov), 4), **({k: round(v, 3) for k, v in m.items()} if m else {})}
                else:
                    row = {"candidate": c, "ground_points": int(len(gx)), "score": 1e9, "error": "muy pocos puntos de suelo"}
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                row = {"candidate": c, "score": 1e9, "error": str(exc)[:200]}
            row["seconds"] = round(time.time() - t1, 1)
            rows.append(row)
            _pct(progress, cspan, i / len(cands), f"{label}: configuración {i}/{len(cands)} lista ({row['seconds']} s) — "
                 + (f"RMSE {row['rmse']} m · P95 {row['p95']} m · cobertura {row['cover_pct']}%" if "rmse" in row else row.get("error", "sin resultado")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = [r for r in rows if r["score"] < 1e8]
    if not ok:
        return {"error": "Ninguna configuración produjo suelo utilizable en esa ventana (¿casi sin puntos de suelo?)."}
    rows.sort(key=lambda r: r["score"])
    best = rows[0]
    return {"profile": profile, "best": best["candidate"], "best_metrics": {k: v for k, v in best.items() if k != "candidate"},
            "table": rows, "bbox": bbox, "window_points": n, "seconds": round(time.time() - t0, 1)}


def auto_window(input_path: str, side: float = 250.0, progress: Progress = _noop, span: tuple[int, int] = (0, 100)) -> list[float] | None:
    """Ventana de calibración automática: en UNA pasada cuenta puntos en el centro y los cuartos de la nube y elige la primera con datos."""

    with pdal_cli.open_las(input_path) as r:
        h = r.header
        mn, mx, total = h.mins, h.maxs, max(int(h.point_count), 1)
        cx, cy = (mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2
        dx, dy = (mx[0] - mn[0]) / 4, (mx[1] - mn[1]) / 4
        wins = [[cx + ox - side / 2, cy + oy - side / 2, cx + ox + side / 2, cy + oy + side / 2]
                for ox, oy in ((0, 0), (-dx, -dy), (dx, dy), (-dx, dy), (dx, -dy))]
        counts = [0] * len(wins)
        seen = 0
        for chunk in r.chunk_iterator(2_000_000):
            progress("")
            px, py = np.asarray(chunk.x), np.asarray(chunk.y)
            for k, w in enumerate(wins):
                counts[k] += int(((px >= w[0]) & (px <= w[2]) & (py >= w[1]) & (py <= w[3])).sum())
            seen += len(chunk)
            if int(seen * 20 / total) != int((seen - len(chunk)) * 20 / total) or seen >= total:
                _pct(progress, span, seen / total, f"buscando una ventana de calibración: {seen:,} de {total:,} puntos")
    for w, c in zip(wins, counts):
        if c >= 5000:
            return w
    return None


# ------------------------------------------------------------------------------
# Clasificación de suelo por zona con una calibración dada (para ver la nube clasificada ANTES de generar el MDT)
# ------------------------------------------------------------------------------


def _ground_points(src: str, cfg: dict[str, Any], tmp: str, tag: str, progress: Progress):
    """Suelo (limpio de picos) de un archivo ya adelgazado, con el filtro de `cfg` (PDAL)."""
    out = os.path.join(tmp, f"g_{tag}.las")
    _pdal([{"type": "readers.las", "filename": src}, NOISE, NO_NOISE, _ground_stage(cfg), ONLY_GROUND,
           {"type": "writers.las", "filename": out, "forward": "all"}], 1800, progress)
    gx, gy, gz = _read_ground(out)
    if len(gx) < 50:
        return gx, gy, gz
    keep = local_spikes(gx, gy, gz)
    return gx[keep], gy[keep], gz[keep]


def grid_origin(input_path: str, resolution: float) -> tuple[float, float]:
    """Esquina superior izquierda de la rejilla GLOBAL del MDT (alineada a `resolution`): todas las zonas comparten
    celdas exactas, así se pueden unir en un mosaico sin costuras ni remuestreo."""

    with pdal_cli.open_las(input_path) as r:
        mn, mx = r.header.mins, r.header.maxs
    return (math.floor(mn[0] / resolution) * resolution, math.ceil(mx[1] / resolution) * resolution)


class ZoneProducts:
    """MDT (y DSM opcional) por zona sobre la rejilla global. Cada zona se calcula con su margen (sin bordes falsos entre
    zonas), se recorta a su núcleo y se guarda; el mosaico (`mdt_path`/`dsm_path`) se reconstruye tras cada zona, así se ve
    el avance y las corridas sucesivas se acumulan. Volver a procesar una zona reemplaza la suya."""

    def __init__(self, folder: str, mdt_path: str | None, dsm_path: str | None, resolution: float, origin: tuple[float, float],
                 smooth: float = 0.7, fill_cells: int = 3):
        self.folder, self.mdt_path, self.dsm_path = folder, mdt_path, dsm_path
        self.res, self.origin, self.smooth, self.fill_cells = float(resolution), origin, float(smooth), int(fill_cells)
        self._lock = threading.Lock()                  # el mosaico se reescribe una zona a la vez aunque varias se procesen en paralelo
        os.makedirs(folder, exist_ok=True)

    @staticmethod
    def _key(name: str, core: list[float]) -> str:
        import hashlib
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name)
        return f"{safe}_{hashlib.md5(','.join(f'{v:.2f}' for v in core).encode()).hexdigest()[:8]}"

    def _crop_write(self, data: np.ndarray, left: float, top: float, core: list[float], crs, path: str) -> bool:
        from rasterio.transform import from_origin
        import rasterio

        res = self.res
        h, w = data.shape
        c0 = max(0, math.ceil((core[0] - left) / res - 0.5)); c1 = min(w, math.ceil((core[2] - left) / res - 0.5))
        r0 = max(0, math.floor((top - core[3]) / res - 0.5) + 1); r1 = min(h, math.floor((top - core[1]) / res - 0.5) + 1)
        if c1 <= c0 or r1 <= r0:
            return False
        sub = np.where(np.isfinite(data[r0:r1, c0:c1]), data[r0:r1, c0:c1], NODATA).astype("float32")
        with rasterio.open(path, "w", driver="GTiff", height=sub.shape[0], width=sub.shape[1], count=1, dtype="float32", crs=crs,
                           transform=from_origin(left + c0 * res, top - r0 * res, res, res), nodata=NODATA, compress="deflate") as dst:
            dst.write(sub, 1)
        return True

    def add(self, name: str, core: list[float], region, ground: tuple[np.ndarray, np.ndarray, np.ndarray], tmp: str,
            progress: Progress = _noop) -> None:
        import laspy
        import rasterio

        res, (ox, oy) = self.res, self.origin
        rx, ry = np.asarray(region.x), np.asarray(region.y)
        left = ox + math.floor((rx.min() - ox) / res) * res
        bottom = oy - math.ceil((oy - ry.min()) / res) * res
        width, height = int(math.ceil((rx.max() - left) / res)) + 1, int(math.ceil((ry.max() - bottom) / res)) + 1
        top = bottom + height * res
        key = self._key(name, core)
        crs = None
        if self.mdt_path:
            gx, gy, gz = ground
            hdr = laspy.LasHeader(version=region.header.version, point_format=region.header.point_format)
            hdr.scales = region.header.scales
            hdr.offsets = [float(gx.min()), float(gy.min()), float(gz.min())]
            hdr.vlrs.extend(region.header.vlrs)
            gl = laspy.LasData(hdr)
            gl.x, gl.y, gl.z = gx, gy, gz
            gl.classification = np.full(len(gx), 2, dtype=np.uint8)
            gpath, raw = os.path.join(tmp, "ground_zone.las"), os.path.join(tmp, "mdt_zone.tif")
            gl.write(gpath)
            _pdal([{"type": "readers.las", "filename": gpath}, {"type": "filters.delaunay"},
                   {"type": "filters.faceraster", "resolution": res, "origin_x": float(left), "origin_y": float(bottom),
                    "width": width, "height": height},
                   {"type": "writers.raster", "filename": raw, "gdaldriver": "GTiff", "data_type": "float32", "nodata": NODATA}],
                  1800, progress)
            with rasterio.open(raw) as ds:
                band, crs = ds.read(1, masked=True), ds.crs
            data, _, _ = _fill_and_smooth(band, self.fill_cells, self.smooth)
            if self._crop_write(data, left, top, core, crs, os.path.join(self.folder, f"mdt_{key}.tif")):
                self.mosaic("mdt_", self.mdt_path)
        if self.dsm_path:
            cls = np.asarray(region.classification)
            keep = cls != 7
            col = np.floor((rx[keep] - left) / res).astype(np.int64)
            row = np.floor((top - ry[keep]) / res).astype(np.int64)
            ok = (col >= 0) & (col < width) & (row >= 0) & (row < height)
            surf = np.full(width * height, -np.inf)
            np.maximum.at(surf, row[ok] * width + col[ok], np.asarray(region.z)[keep][ok])
            dsm = surf.reshape(height, width)
            dsm[~np.isfinite(dsm)] = np.nan
            if crs is None:
                try:
                    crs = region.header.parse_crs()
                except Exception:  # noqa: BLE001
                    crs = None
            if self._crop_write(dsm, left, top, core, crs, os.path.join(self.folder, f"dsm_{key}.tif")):
                self.mosaic("dsm_", self.dsm_path)

    def mosaic(self, prefix: str, out_path: str) -> None:
        """Une los recortes de zona (`<prefix>*.tif`) en `out_path` (atómico; si el visor lo tiene abierto se omite esta vez)."""
        import glob

        import rasterio
        from rasterio.merge import merge

        with self._lock:
            self._mosaic_locked(glob, rasterio, merge, prefix, out_path)

    def _mosaic_locked(self, glob, rasterio, merge, prefix: str, out_path: str) -> None:
        files = sorted(glob.glob(os.path.join(self.folder, prefix + "*.tif")))
        if not files:
            return
        srcs = [rasterio.open(f) for f in files]
        try:
            arr, tr = merge(srcs, nodata=NODATA)
            prof = srcs[0].profile
            prof.update(height=arr.shape[1], width=arr.shape[2], transform=tr, nodata=NODATA, compress="deflate")
            prof.pop("blockxsize", None)
            prof.pop("blockysize", None)
            prof["tiled"] = False
        finally:
            for d in srcs:
                d.close()
        tmp_out = out_path + ".tmp.tif"
        try:
            with rasterio.open(tmp_out, "w", **prof) as dst:
                dst.write(arr)
            os.replace(tmp_out, out_path)
        except OSError:
            try:
                os.remove(tmp_out)
            except OSError:
                pass


def _in_ground_set(las, gx: np.ndarray, gy: np.ndarray, gz: np.ndarray) -> np.ndarray:
    """Máscara de los puntos de `las` que son EXACTAMENTE alguno de los puntos de suelo (x, y, z), comparando las
    coordenadas enteras del LAS (sin interpolar ninguna superficie: mucho más rápido en nubes adelgazadas)."""
    sc, of = las.header.scales, las.header.offsets
    ks = np.c_[np.rint((gx - of[0]) / sc[0]), np.rint((gy - of[1]) / sc[1]), np.rint((gz - of[2]) / sc[2])].astype(np.int64)
    kp = np.c_[np.asarray(las.X), np.asarray(las.Y), np.asarray(las.Z)].astype(np.int64)
    dt = np.dtype((np.void, 24))
    return np.isin(np.ascontiguousarray(kp).view(dt).ravel(), np.ascontiguousarray(ks).view(dt).ravel())


def make_zone_classifier(cfg: dict[str, Any], resolution: float = 1.0, consensus: bool = True, consensus_tol: float = 0.3,
                         progress: Progress = _noop, adaptive: bool = True, products: ZoneProducts | None = None,
                         membership: bool = False, complete: bool = False):
    """Devuelve `f(las, nombre, núcleo) -> (clases, info)` para `ml_classify.classify_zones(zone_classifier=...)`.

    Por zona: adelgaza (punto más bajo por celda) -> [si el terreno de la zona es de otro tipo que el de la calibración,
    calibra su propia configuración una vez por tipo] -> filtro de suelo (PDAL) -> limpia picos -> contraste con el otro
    método (consenso) -> superficie del suelo en rejilla -> a TODOS los puntos de la zona les asigna clase 2 (suelo) si están
    a <= tolerancia de esa superficie, y el resto pasa de suelo (2) a sin clasificar. Las clases que ya traía la nube
    (vegetación, edificios...) se respetan. Con `complete`, en la MISMA zona (RAM acotada a la zona) se completan las demás
    clases: ruido 7, edificios 6, vegetación 3/4/5 y el resto 1 (`complete_classes.classify_arrays`). Con `products`, además genera el MDT (y DSM) de la zona con el MISMO suelo limpio."""
    thin = thin_cell_for(resolution)
    prof0 = cfg.get("_profile")
    key0 = (prof0["label"], bool(prof0["objects_dense"])) if prof0 else None
    configs: dict[tuple[str, bool], dict[str, Any]] = {key0: cfg} if key0 else {}
    cfg_lock = threading.Lock()                     # varias zonas pueden procesarse a la vez (hilos): una calibración por tipo
    quiet = lambda m: progress(re.sub(r"^\[\s*\d+%\]\s*", "", m))  # noqa: E731  (sin porcentajes internos)

    def classify(las, name: str, core: list[float] | None = None):
        import laspy
        from scipy import ndimage
        from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

        x, y, z = np.asarray(las.x), np.asarray(las.y), np.asarray(las.z)
        x0, y0 = float(x.min()), float(y.min())
        zbox = core or [x0, y0, float(x.max()), float(y.max())]
        tmp = tempfile.mkdtemp(prefix="atlasgeo_autodtm_")
        try:
            th = laspy.LasData(las.header)
            th.points = las.points[lowest_per_cell(x, y, z, thin, x0, y0)]
            use, note = cfg, ""
            if adaptive and key0 is not None:
                pr = terrain_profile(np.asarray(th.x), np.asarray(th.y), np.asarray(th.z))
                key = (pr["label"], bool(pr["objects_dense"]))
                if key != key0:
                    with cfg_lock:
                        if key not in configs:
                            quiet(f"{name}: terreno {pr['label']}, distinto de la calibración ({prof0['label']}): calibrando su propia configuración")
                            c2 = calibrate_las(th, zbox, quiet, resolution, (0, 100), name)
                            configs[key] = {**c2["best"], "_profile": c2["profile"]} if "error" not in c2 else cfg
                    use = configs[key]
                    note = f"config propia: {use['name']}" if use is not cfg else ""
            uprof = use.get("_profile") or prof0 or {"label": "ondulado", "objects_dense": False}
            tol = {"llano": 0.15, "ondulado": 0.25, "escarpado": 0.40}.get(uprof["label"], 0.25)
            src = os.path.join(tmp, "z.las")
            th.write(src)
            gx, gy, gz = _ground_points(src, use, tmp, "a", progress)
            if consensus and len(gx) >= 80:
                cfg2 = complement(use, uprof)
                if cfg2["method"] != use["method"]:
                    bx, by, bz = _ground_points(src, cfg2, tmp, "b", progress)
                    if len(bx) >= 80:
                        gx, gy, gz, st, _ = consensus_merge((gx, gy, gz), (bx, by, bz), 5.0, consensus_tol)
                        note = (note + " · " if note else "") + f"coinciden {round(100 * st['cells_agree'] / max(st['cells_both'], 1))}% con {cfg2['method'].upper()}"
            if len(gx) < 50:
                raise RuntimeError("casi sin suelo en la zona (¿vegetación muy densa o zona vacía?)")
            if membership:
                # nube ya adelgazada: suelo = los propios puntos que sobrevivieron al filtro (sin interpolar superficie)
                ground = _in_ground_set(las, gx, gy, gz)
            else:
                cell = max(thin, 0.25)
                nx, ny = int(np.ceil((x.max() - x0) / cell)) + 2, int(np.ceil((y.max() - y0) / cell)) + 2
                gxs, gys = (np.arange(nx) + 0.5) * cell, (np.arange(ny) + 0.5) * cell
                xx, yy = np.meshgrid(gxs, gys, indexing="ij")
                pts = np.c_[gx - x0, gy - y0]
                surf = LinearNDInterpolator(pts, gz)(np.c_[xx.ravel(), yy.ravel()]).reshape(nx, ny)
                hole = np.isnan(surf)
                if hole.any():
                    surf[hole] = NearestNDInterpolator(pts, gz)(np.c_[xx[hole], yy[hole]])
                s_at = ndimage.map_coordinates(surf, [(x - x0) / cell - 0.5, (y - y0) / cell - 0.5], order=1, mode="nearest")
                ground = np.abs(z - s_at) <= tol
            old = np.asarray(las.classification)
            new = np.where(ground, 2, np.where((old == 2) | (old == 0), 1, old)).astype(old.dtype)   # 0 «nunca clasificado» -> 1
            if complete:
                from atlasgeo_ai.builtin_mcps.lidar import complete_classes
                full = complete_classes.classify_arrays(x, y, z, new, complete_classes.multi_returns(las))
                if full is not None:
                    new = full.astype(old.dtype)
            if products is not None:
                try:
                    products.add(name, zbox, las, (gx, gy, gz), tmp, progress)
                except Cancelled:
                    raise
                except Exception as exc:  # noqa: BLE001   (la clasificación de la zona sigue siendo válida)
                    progress(f"aviso: no se pudo generar el MDT/DSM de {name}: {str(exc)[:120]}")
            return new, {"metrics": {"ground_pct": round(100.0 * float(ground.mean()), 1), "tol_m": tol, "note": note},
                         "mean_confidence": None}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    return classify


# ------------------------------------------------------------------------------
# Generación con toda la nube (por teselas)
# ------------------------------------------------------------------------------


def _split_tiles(input_path: str, tmp: str, progress: Progress, span: tuple[int, int] = (0, 100), thin_cell: float | None = None):
    """Reparte la nube en teselas con margen en UNA pasada (RAM acotada). Devuelve [(core_bbox, path|None)]."""
    import laspy

    with pdal_cli.open_las(input_path) as r:
        h = r.header
        total = int(h.point_count)
        mn, mx = h.mins, h.maxs
        wx, wy = max(mx[0] - mn[0], 1.0), max(mx[1] - mn[1], 1.0)
        est = min(total, int(wx * wy / (thin_cell ** 2))) if thin_cell else total       # puntos tras adelgazar (cota superior)
        n_t = max(1, math.ceil(est / TILE_TARGET_POINTS))
        nx = max(1, round(math.sqrt(n_t * wx / wy)))
        ny = max(1, math.ceil(n_t / nx))
        if nx * ny > MAX_TILES:
            raise RuntimeError(f"La nube requeriría {nx * ny} teselas (máx. {MAX_TILES}); usa zonas o una resolución más gruesa.")
        if nx * ny == 1 and est >= 0.7 * total:
            return [([mn[0], mn[1], mx[0], mx[1]], input_path)], (nx, ny)
        tw, th = wx / nx, wy / ny
        writers: dict[tuple[int, int], Any] = {}
        paths: dict[tuple[int, int], str] = {}
        seen = 0
        try:
            for chunk in r.chunk_iterator(2_000_000):
                progress("")
                seen += len(chunk)
                if int(seen * 20 / max(total, 1)) != int((seen - len(chunk)) * 20 / max(total, 1)) or seen >= total:
                    _pct(progress, span, seen / max(total, 1), f"repartiendo en {nx * ny} teselas: {seen:,} de {total:,} puntos")
                if thin_cell:
                    chunk = chunk[lowest_per_cell(np.asarray(chunk.x), np.asarray(chunk.y), np.asarray(chunk.z), thin_cell, mn[0], mn[1])]
                px, py = np.asarray(chunk.x), np.asarray(chunk.y)
                for i in range(nx):
                    x0, x1 = mn[0] + i * tw - TILE_BUFFER_M, mn[0] + (i + 1) * tw + TILE_BUFFER_M
                    mi = (px >= x0) & (px < x1)
                    if not mi.any():
                        continue
                    for j in range(ny):
                        y0, y1 = mn[1] + j * th - TILE_BUFFER_M, mn[1] + (j + 1) * th + TILE_BUFFER_M
                        m = mi & (py >= y0) & (py < y1)
                        if m.any():
                            if (i, j) not in writers:
                                paths[(i, j)] = os.path.join(tmp, f"tile_{i}_{j}.las")
                                hdr = laspy.LasHeader(version=h.version, point_format=h.point_format)
                                hdr.scales, hdr.offsets = h.scales, h.offsets
                                hdr.vlrs.extend(h.vlrs)
                                writers[(i, j)] = laspy.open(paths[(i, j)], mode="w", header=hdr)
                            writers[(i, j)].write_points(chunk[m])
        finally:
            for w in writers.values():
                w.close()
    tiles = []
    if thin_cell:
        for pth in paths.values():
            progress("")
            _thin_file(pth, thin_cell, mn[0], mn[1])
    for (i, j), pth in sorted(paths.items()):
        tiles.append(([mn[0] + i * tw, mn[1] + j * th, mn[0] + (i + 1) * tw, mn[1] + (j + 1) * th], pth))
    return tiles, (nx, ny)


def _fill_and_smooth(band: np.ma.MaskedArray, fill_cells: int, sigma: float):
    from scipy import ndimage

    data = np.ma.filled(band.astype("float64"), np.nan)
    valid = np.isfinite(data)
    n_valid0 = int(valid.sum())
    filled = 0
    if fill_cells > 0 and n_valid0 < data.size:
        dist, (ri, ci) = ndimage.distance_transform_edt(~valid, return_indices=True)
        near = data[ri, ci]
        gap = (~valid) & (dist <= fill_cells)
        # solo huecos rodeados de datos (no el borde exterior de la nube): interior al cierre morfológico
        closed = ndimage.binary_closing(valid, structure=np.ones((3, 3)), iterations=fill_cells)
        gap &= closed
        data = np.where(gap, near, data)
        filled = int(gap.sum())
        valid = np.isfinite(data)
    # el borde exterior de la malla no tiene vecinos: el filtro de suelo y la interpolación son poco fiables ahí, se recorta 1 celda
    valid = ndimage.binary_erosion(valid, iterations=1, border_value=0)
    data = np.where(valid, data, np.nan)
    if sigma > 0:
        num = ndimage.gaussian_filter(np.where(valid, data, 0.0), sigma)
        den = ndimage.gaussian_filter(valid.astype("float64"), sigma)
        data = np.where(valid & (den > 1e-6), num / np.maximum(den, 1e-6), np.nan)
    return data, n_valid0, filled



def run_auto_dtm(input_path: str, output_path: str, resolution: float = 1.0, params: dict[str, Any] | None = None,
                 bbox: list[float] | None = None, smooth: float = 0.7, fill_cells: int = 3, progress: Progress = _noop,
                 adaptive: bool = True, consensus: bool = True, consensus_tol: float = 0.3) -> dict[str, Any]:
    """MDT completo: calibra (si no hay `params`), filtra suelo por teselas, limpia picos, TIN, rellena y suaviza.

    `adaptive`: cada tesela se perfila; si su terreno es de otro tipo que el de la calibración (p. ej. calibraste en
    cerros y la tesela es llana) se calibra UNA vez por tipo de terreno en una ventana de esa tesela y se usa su propia
    configuración. Así una calibración hecha en cerros no degrada las zonas llanas (ni al revés).

    `consensus`: en cada tesela se corre además un método de OTRA familia (SMRF <-> CSF) y se fusionan por celdas
    (ver `consensus_merge`). Da un mapa de discrepancia (`<mdt>_discrepancia.tif`, Δz en m entre métodos) y marca las
    teselas donde los métodos no coinciden, sin necesitar puntos de control."""
    err = deps_error()
    if err:
        return {"error": err}
    import laspy
    import rasterio

    t0 = time.time()
    cal = None
    if params is None:
        win = bbox or auto_window(input_path, progress=progress, span=(0, 5))
        if win is None:
            return {"error": "No se halló una ventana con puntos para calibrar; dibuja una zona y usa «Calibrar»."}
        cal = calibrate(input_path, win, progress, resolution, span=(5, 22), label="Calibración")
        if "error" in cal:
            return cal
        params = {**cal["best"], "_profile": cal["profile"]}
        _pct(progress, (22, 22), 0, f"configuración elegida: {params['name']}")
    prof0 = params.get("_profile")
    key0 = (prof0["label"], bool(prof0["objects_dense"])) if prof0 else None
    configs: dict[tuple[str, bool], dict[str, Any]] = {key0: params} if key0 else {}
    tmp = tempfile.mkdtemp(prefix="atlasgeo_autodtm_")
    rng = np.random.default_rng(11)
    try:
        tiles, grid = _split_tiles(input_path, tmp, progress, (22, 34), thin_cell_for(resolution))
        _pct(progress, (34, 34), 0, f"{len(tiles)} tesela(s) · filtrando suelo{' (configuración por tipo de terreno)' if adaptive else ''}")
        radius = max(resolution * 0.5, 0.25)
        gx_all: list[np.ndarray] = []
        gy_all: list[np.ndarray] = []
        gz_all: list[np.ndarray] = []
        rows: list[dict[str, Any]] = []
        spikes_total = 0
        cons_tot = {"cells_both": 0, "cells_agree": 0, "cells_disagree": 0, "cells_union": 0, "disagree_big": 0}
        cx_all: list[np.ndarray] = []
        cy_all: list[np.ndarray] = []
        cz_all: list[np.ndarray] = []
        tspan = (34, 84)
        for k, (core, tpath) in enumerate(tiles, 1):
            progress("")
            frac0 = (k - 1) / len(tiles)
            cfg, cfg_note = params, ""
            if adaptive:
                try:
                    tl = laspy.read(tpath)
                    if len(tl.points) >= 2000:
                        pr = terrain_profile(np.asarray(tl.x), np.asarray(tl.y), np.asarray(tl.z))
                        key = (pr["label"], bool(pr["objects_dense"]))
                        if key0 is None and key not in configs:
                            configs[key] = params            # sin perfil de referencia: la común vale para el primer tipo visto
                        if key not in configs:
                            cx, cy = (core[0] + core[2]) / 2, (core[1] + core[3]) / 2
                            hw = min(100.0, (core[2] - core[0]) / 2, (core[3] - core[1]) / 2)
                            _pct(progress, tspan, frac0, f"tesela {k}/{len(tiles)}: terreno {pr['label']} distinto de la calibración "
                                                         f"({prof0['label'] if prof0 else '—'}) → calibrando su propia configuración")
                            lo = int(tspan[0] + (tspan[1] - tspan[0]) * frac0)
                            c2 = calibrate(tpath, [cx - hw, cy - hw, cx + hw, cy + hw], progress, resolution,
                                           span=(lo, max(lo + 1, int(tspan[0] + (tspan[1] - tspan[0]) * (frac0 + 0.6 / len(tiles))))),
                                           label=f"Tesela {k}")
                            configs[key] = {**c2["best"], "_profile": c2["profile"]} if "error" not in c2 else params
                        cfg = configs[key]
                        cfg_note = cfg["name"] if cfg is not params else ""
                    del tl
                except Cancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    progress(f"tesela {k}: no se pudo perfilar ({str(exc)[:80]}); se usa la configuración común")
            out = os.path.join(tmp, f"ground_{k}.las")
            _pct(progress, tspan, frac0, f"tesela {k}/{len(tiles)}: clasificando suelo (PDAL) con {cfg['name']}…")
            try:
                _pdal([{"type": "readers.las", "filename": tpath}, NOISE, NO_NOISE, _ground_stage(cfg), ONLY_GROUND,
                       {"type": "filters.sample", "radius": radius},
                       {"type": "writers.las", "filename": out, "forward": "all"}], 3600, progress)
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001
                rows.append({"tile": k, "bbox": [round(v, 1) for v in core], "error": str(exc)[:160]})
                _pct(progress, tspan, k / len(tiles), f"tesela {k}/{len(tiles)}: error {str(exc)[:120]}")
                continue
            gx, gy, gz = _read_ground(out)
            if len(gx) < 80:
                rows.append({"tile": k, "bbox": [round(v, 1) for v in core], "ground_points": int(len(gx)), "error": "casi sin suelo"})
                _pct(progress, tspan, k / len(tiles), f"tesela {k}/{len(tiles)}: casi sin suelo")
                continue
            progress("")
            keep = local_spikes(gx, gy, gz)
            gx, gy, gz = gx[keep], gy[keep], gz[keep]
            spikes = int((~keep).sum())
            cons_row: dict[str, Any] = {}
            if consensus:
                try:
                    cfg2 = complement(cfg, cfg.get("_profile") or prof0)
                    if cfg2["method"] != cfg["method"]:
                        _pct(progress, tspan, (k - 0.5) / len(tiles), f"tesela {k}/{len(tiles)}: método de contraste {cfg2['name']}…")
                        out2 = os.path.join(tmp, f"ground_{k}_b.las")
                        _pdal([{"type": "readers.las", "filename": tpath}, NOISE, NO_NOISE, _ground_stage(cfg2), ONLY_GROUND,
                               {"type": "filters.sample", "radius": radius},
                               {"type": "writers.las", "filename": out2, "forward": "all"}], 3600, progress)
                        bx, by, bz = _read_ground(out2)
                        if len(bx) >= 80:
                            kb = local_spikes(bx, by, bz)
                            gx, gy, gz, st, (ccx, ccy, cdz) = consensus_merge((gx, gy, gz), (bx[kb], by[kb], bz[kb]), 5.0, consensus_tol)
                            ins = (ccx >= core[0]) & (ccx < core[2]) & (ccy >= core[1]) & (ccy < core[3])
                            cx_all.append(ccx[ins]); cy_all.append(ccy[ins]); cz_all.append(cdz[ins])
                            for kk in cons_tot:
                                cons_tot[kk] += st[kk]
                            cons_row = {"contraste": cfg2["name"],
                                        "coinciden_pct": round(100 * st["cells_agree"] / max(st["cells_both"], 1), 1),
                                        "discrepan_pct": round(100 * st["cells_disagree"] / max(st["cells_both"], 1), 1)}
                except Cancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    progress(f"tesela {k}: no se pudo contrastar con el 2.º método ({str(exc)[:80]})")
            m = holdout(gx, gy, gz, rng)
            inside = (gx >= core[0]) & (gx < core[2]) & (gy >= core[1]) & (gy < core[3])
            spikes_total += spikes
            gx_all.append(gx[inside]); gy_all.append(gy[inside]); gz_all.append(gz[inside])
            rows.append({"tile": k, "bbox": [round(v, 1) for v in core], "ground_points": int(inside.sum()), "spikes_removed": spikes,
                         **({"config": cfg_note} if cfg_note else {}), **cons_row, **({kk: round(v, 3) for kk, v in m.items()} if m else {})})
            _pct(progress, tspan, k / len(tiles), f"tesela {k}/{len(tiles)} lista: {int(inside.sum()):,} pts de suelo · picos {spikes}"
                 + (f" · RMSE {m['rmse']:.3f} m" if m else "") + (f" · config propia: {cfg_note}" if cfg_note else "")
                 + (f" · coinciden {cons_row['coinciden_pct']}%" if cons_row else ""))
            try:
                os.remove(tpath) if tpath != input_path else None
            except OSError:
                pass
        if not gx_all:
            return {"error": "Ninguna tesela produjo suelo. Revisa la calibración o la clasificación."}
        gx, gy, gz = np.concatenate(gx_all), np.concatenate(gy_all), np.concatenate(gz_all)
        _pct(progress, (84, 84), 0, f"{len(gx):,} puntos de suelo limpios · construyendo la malla TIN (PDAL)…")
        with pdal_cli.open_las(input_path) as r0:
            src = r0.header
            hdr = laspy.LasHeader(version=src.version, point_format=src.point_format)
            hdr.scales = src.scales
            hdr.offsets = [float(gx.min()), float(gy.min()), float(gz.min())]
            hdr.vlrs.extend(src.vlrs)
        las = laspy.LasData(hdr)
        las.x, las.y, las.z = gx, gy, gz
        las.classification = np.full(len(gx), 2, dtype=np.uint8)
        clean = os.path.join(tmp, "ground_clean.las")
        las.write(clean)
        raw_tif = os.path.join(tmp, "tin.tif")
        _pdal([{"type": "readers.las", "filename": clean}, {"type": "filters.delaunay"},
               {"type": "filters.faceraster", "resolution": float(resolution)},
               {"type": "writers.raster", "filename": raw_tif, "gdaldriver": "GTiff", "data_type": "float32", "nodata": NODATA}], 3600, progress)
        _pct(progress, (92, 92), 0, "rellenando huecos pequeños, recortando el borde y suavizando…")
        with rasterio.open(raw_tif) as ds:
            band = ds.read(1, masked=True)
            prof = ds.profile
            epsg = ds.crs.to_epsg() if ds.crs else None
            tin_crs = ds.crs
        data, n_valid0, filled = _fill_and_smooth(band, int(fill_cells), float(smooth))
        arr = np.where(np.isfinite(data), data, NODATA).astype("float32")
        prof.update(dtype="float32", nodata=NODATA, count=1, compress="deflate", tiled=True, blockxsize=256, blockysize=256)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        with rasterio.open(output_path, "w", **prof) as dst:
            dst.write(arr, 1)
        valid = arr[arr != NODATA]
        disc_path = None
        if cx_all:
            from rasterio.transform import from_origin

            cxs, cys, czs = np.concatenate(cx_all), np.concatenate(cy_all), np.concatenate(cz_all)
            cell = 5.0
            gx0, gy1 = float(cxs.min() - cell / 2), float(cys.max() + cell / 2)
            w, h = int(np.ceil((cxs.max() + cell / 2 - gx0) / cell)), int(np.ceil((gy1 - (cys.min() - cell / 2)) / cell))
            grid_dz = np.full((h, w), NODATA, dtype="float32")
            grid_dz[np.clip(((gy1 - cys) / cell).astype(int), 0, h - 1), np.clip(((cxs - gx0) / cell).astype(int), 0, w - 1)] = czs
            disc_path = os.path.splitext(output_path)[0] + "_discrepancia.tif"
            with rasterio.open(disc_path, "w", driver="GTiff", height=h, width=w, count=1, dtype="float32", crs=tin_crs,
                               transform=from_origin(gx0, gy1, cell, cell), nodata=NODATA, compress="deflate") as dd:
                dd.write(grid_dz, 1)
        _pct(progress, (100, 100), 0, "GeoTIFF escrito")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    good = [r for r in rows if "rmse" in r]
    tot_n = sum(r["n"] for r in good)
    rmse = math.sqrt(sum(r["rmse"] ** 2 * r["n"] for r in good) / tot_n) if tot_n else None
    med = float(np.median([r["rmse"] for r in good])) if good else 0.0
    for r in good:
        r["revisar"] = bool(r["rmse"] > max(3 * med, 0.5) or r.get("discrepan_pct", 0) > 10.0)
    qc = {"rmse_m": round(rmse, 3) if rmse is not None else None, "p95_m": round(max((r["p95"] for r in good), default=0.0), 3),
          "spikes_removed": spikes_total, "cells_filled": filled, "cells_valid": n_valid0,
          "filled_pct": round(100 * filled / max(n_valid0, 1), 2), "smooth_sigma_cells": smooth,
          "configs_used": sorted({c["name"] for c in configs.values()}),
          "consensus": ({"cells_compared": cons_tot["cells_both"],
                         "agree_pct": round(100 * cons_tot["cells_agree"] / max(cons_tot["cells_both"], 1), 1),
                         "disagree_pct": round(100 * cons_tot["cells_disagree"] / max(cons_tot["cells_both"], 1), 1),
                         "disagree_big_pct": round(100 * cons_tot["disagree_big"] / max(cons_tot["cells_both"], 1), 1),
                         "tol_m": consensus_tol, "map": disc_path} if cons_tot["cells_both"] else None),
          "tiles": rows, "tiles_to_review": [r["tile"] for r in good if r["revisar"]],
          "note": "RMSE por validación cruzada interna (5 % de puntos de suelo apartados); mide consistencia, no exactitud absoluta."}
    return {"input_path": input_path, "output_path": output_path, "method": "auto-tin-pdal", "surface": "dtm", "resolution": resolution,
            "shape": [int(arr.shape[0]), int(arr.shape[1])], "epsg": epsg, "params": params, "calibration": cal, "qc": qc,
            "elevation_min": round(float(valid.min()), 3) if valid.size else None,
            "elevation_max": round(float(valid.max()), 3) if valid.size else None, "seconds": round(time.time() - t0, 1)}
