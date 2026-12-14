# ==============================================================================
# SCRIPT_ID: lidar_classify_calibration_calibrate
# DESCRIPTION: Calibración del filtro de suelo en una ventana por validación cruzada (sin puntos de control).
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Calibración del filtro de suelo en una ventana por validación cruzada (sin puntos de control)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.metrics import _cover, _score, holdout, local_spikes, thin_mean
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.profile import (
    NO_NOISE,
    NOISE,
    ONLY_GROUND,
    _ground_stage,
    candidates,
    terrain_profile,
)
from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled, Progress, _noop
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import lowest_per_cell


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
    exe = pdal_cli.find_pdal_exe()
    if exe is None:
        raise RuntimeError("No se encontró PDAL.")
    # ignore_cleanup_errors: en Windows pdal tarda en soltar out.txt tras matarlo, y el error de borrado tapaba
    # `Cancelled` o el error real (lo que quede lo barre `atlasgeo limpiar`).
    with tempfile.TemporaryDirectory(prefix="atlasgeo_pdal_", ignore_cleanup_errors=True) as td:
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
                pdal_cli._kill_tree(proc)     # el arbol entero: los hijos de pdal seguian vivos consumiendo RAM
                raise
            if proc.returncode != 0:
                log.seek(0)
                raise RuntimeError((log.read() or f"pdal terminó con código {proc.returncode}").strip()[-800:])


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
