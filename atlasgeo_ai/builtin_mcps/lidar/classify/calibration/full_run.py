# ==============================================================================
# SCRIPT_ID: lidar_classify_calibration_full_run
# DESCRIPTION: MDT automático de la nube completa por teselas con la configuración calibrada.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""MDT automático de la nube completa por teselas con la configuración calibrada."""

from __future__ import annotations

import math
import os
import shutil
import tempfile
import time
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.calibrate import _pct, _pdal, _read_ground, _thin_file, auto_window, calibrate, deps_error, thin_cell_for
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.metrics import complement, consensus_merge, holdout, local_spikes
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.profile import NOISE, NO_NOISE, ONLY_GROUND, _ground_stage, terrain_profile
from atlasgeo_ai.builtin_mcps.lidar.core.deps import NODATA, from_origin, laspy, rasterio
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled, Progress, _noop
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import lowest_per_cell


TILE_TARGET_POINTS = 5_000_000

TILE_BUFFER_M = 25.0

MAX_AUTO_TILES = 200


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
        if nx * ny > MAX_AUTO_TILES:
            raise RuntimeError(f"La nube requeriría {nx * ny} teselas (máx. {MAX_AUTO_TILES}); usa zonas o una resolución más gruesa.")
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
