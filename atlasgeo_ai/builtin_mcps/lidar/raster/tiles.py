# ==============================================================================
# SCRIPT_ID: lidar_raster_tiles
# DESCRIPTION: Generación de MDT/DSM por teselas con RAM acotada.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Generación de MDT/DSM por teselas con RAM acotada."""

from __future__ import annotations

import math
import os
import shutil
import tempfile
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.classify.zones import _split_zone_files
from atlasgeo_ai.builtin_mcps.lidar.core.deps import MAX_GRID_CELLS, NODATA, _PDAL_EXE, _missing_deps, from_origin, rasterio
from atlasgeo_ai.builtin_mcps.lidar.core.io import _SAME_FILE_ERROR, _ensure_parent, _pos, _read_las, _rm_quiet, _same_file
from atlasgeo_ai.builtin_mcps.lidar.raster.postprocess import _point_counts, _postprocess_dem


# Tope de teselas del modo por teselas (una extensión absurda por coordenadas atípicas daría millones).
MAX_TILES = 50_000


def _generate_dem_tiled_impl(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    surface: str = "dtm",
    classes: list[int] | None = None,
    tile_m: float = 500.0,
    progress: Any = None,
    clean_objects: bool = True,
    clean_max_slope: float = 8.0,
    fill_gaps: bool = True,
) -> dict[str, Any]:
    """MDT/DSM POR TESELAS (opcional): usa poca RAM porque cada tesela se lee, se calcula, se escribe en su ventana del
    GeoTIFF final y se libera. La rejilla es global (las teselas encajan exactas); cada tesela se calcula con un margen de
    puntos para que la malla TIN no se «corte» en el borde. Puede dejar diferencias mínimas en los bordes de las teselas
    respecto al cálculo de toda la nube (por eso NO es el modo por defecto)."""
    from rasterio.windows import Window

    progress = progress or (lambda _m: None)
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar el DEM. " + " ".join(missing)}
    if surface not in ("dtm", "dsm"):
        return {"error": "surface debe ser 'dtm' o 'dsm'."}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if not _pos(resolution):
        return {"error": "resolution debe ser > 0."}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    if not _pos(tile_m):
        tile_m = 500.0

    classes = list(classes) if classes else ([2] if surface == "dtm" else None)
    use_pdal = surface == "dtm" and _PDAL_EXE is not None
    try:
        with pdal_cli.open_las(input_path) as r:
            h = r.header
            minx, miny, maxx, maxy = float(h.mins[0]), float(h.mins[1]), float(h.maxs[0]), float(h.maxs[1])
            try:
                crs = h.parse_crs()
            except Exception:  # noqa: BLE001
                crs = None
        epsg = crs.to_epsg() if crs is not None else None
        cols = max(1, int(np.ceil((maxx - minx) / resolution)))
        rows = max(1, int(np.ceil((maxy - miny) / resolution)))
    except Exception as exc:  # noqa: BLE001 - archivo corrupto/vacío o extensión degenerada
        return {"error": f"No se pudo leer la cabecera de '{input_path}': {exc}"}
    # una tesela es una grilla densa en RAM: nunca más de MAX_GRID_CELLS celdas por tesela
    tile_cells = max(50, int(round(float(tile_m) / resolution)))
    tile_cells = min(tile_cells, max(50, int(math.isqrt(MAX_GRID_CELLS))))
    n_tiles = (-(-cols // tile_cells)) * (-(-rows // tile_cells))
    if n_tiles > MAX_TILES:
        return {"error": f"La extensión de la nube daría {n_tiles:,} teselas (> {MAX_TILES:,}): sube resolution "
                         "o recorta la nube (¿coordenadas atípicas en el LAS?)."}
    wins = []
    for r0 in range(0, rows, tile_cells):
        for c0 in range(0, cols, tile_cells):
            nc, nr = min(tile_cells, cols - c0), min(tile_cells, rows - r0)
            wins.append((c0, r0, nc, nr, minx + c0 * resolution, maxy - (r0 + nr) * resolution,
                         minx + (c0 + nc) * resolution, maxy - r0 * resolution))
    buf = max(10.0, 10.0 * resolution)
    boxes = {i: [w[4] - buf, w[5] - buf, w[6] + buf, w[7] + buf] for i, w in enumerate(wins)}
    tmp = tempfile.mkdtemp(prefix="atlasgeo_dem_tiles_")
    done = 0
    skipped: list[str] = []
    lo, hi = float("inf"), float("-inf")
    try:
        progress(f"Por teselas: {len(wins)} tesela(s) de ≈{tile_cells * resolution:g} m (malla {cols}×{rows})")
        files = _split_zone_files(input_path, boxes, tmp, progress=progress)
        _ensure_parent(output_path)
        with rasterio.open(output_path, "w", driver="GTiff", height=rows, width=cols, count=1, dtype="float32", crs=crs,
                           transform=from_origin(minx, maxy, resolution, resolution), nodata=NODATA, tiled=True,
                           blockxsize=256, blockysize=256, compress="deflate") as dst:
            for i, (c0, r0, nc, nr, x0, y0, x1, y1) in enumerate(wins):
                pdal_cli.check_cancel()
                progress("")
                path = files.get(i)
                if not path or not os.path.isfile(path):
                    continue
                arr = None
                if use_pdal:
                    tif = os.path.join(tmp, f"tile_{i}.tif")
                    limits = ",".join(f"Classification[{int(c)}:{int(c)}]" for c in classes)
                    mg = int(np.ceil(min(buf, 8.0) / resolution)) if (clean_objects or fill_gaps) else 0   # margen: ver el hueco entero
                    ox, oy, bw, bh = x0 - mg * resolution, y0 - mg * resolution, nc + 2 * mg, nr + 2 * mg
                    spec = {"pipeline": [
                        {"type": "readers.las", "filename": path},
                        {"type": "filters.range", "limits": limits},
                        {"type": "filters.delaunay"},
                        {"type": "filters.faceraster", "resolution": float(resolution), "origin_x": ox, "origin_y": oy,
                         "width": bw, "height": bh},
                        {"type": "writers.raster", "filename": tif, "gdaldriver": "GTiff", "data_type": "float32", "nodata": NODATA},
                    ]}
                    try:
                        pdal_cli.run_pipeline(_PDAL_EXE, spec)
                        with rasterio.open(tif) as ds:
                            arr = ds.read(1)
                        if (clean_objects or fill_gaps) and arr.shape == (bh, bw):
                            cnt, every = _point_counts(_read_las(path), classes, ox, oy + bh * resolution, resolution, bh, bw)
                            arr, _st = _postprocess_dem(arr, cnt, every, resolution, NODATA, clean_objects, clean_max_slope,
                                                        fill_gaps)
                        if mg:
                            arr = arr[mg:mg + nr, mg:mg + nc]
                    except pdal_cli.PipelineCancelled:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        skipped.append(f"tesela {i + 1}: {str(exc)[:120]}")     # p. ej. sin suficiente suelo para triangular
                    finally:
                        _rm_quiet(tif)
                else:
                    las = _read_las(path)
                    xs, ys, zs = (np.asarray(las.x, dtype=np.float64), np.asarray(las.y, dtype=np.float64),
                                  np.asarray(las.z, dtype=np.float64))
                    m = (xs >= x0) & (xs < x1) & (ys > y0) & (ys <= y1)
                    if classes:
                        m &= np.isin(np.asarray(las.classification), classes)
                    if m.any():
                        ci = np.clip(((xs[m] - minx) / resolution).astype(np.int64) - c0, 0, nc - 1)
                        ri = np.clip(((maxy - ys[m]) / resolution).astype(np.int64) - r0, 0, nr - 1)
                        cell = ri * nc + ci
                        acc = np.full(nr * nc, NODATA, dtype=np.float64)
                        ids = np.unique(cell)
                        if surface == "dsm":
                            np.maximum.at(acc, cell, zs[m])
                        else:
                            sums = np.zeros(nr * nc)
                            cnt = np.zeros(nr * nc, dtype=np.int64)
                            np.add.at(sums, cell, zs[m])
                            np.add.at(cnt, cell, 1)
                            acc[ids] = sums[ids] / cnt[ids]
                        arr = acc.reshape(nr, nc).astype(np.float32)
                _rm_quiet(path)
                if arr is None:
                    continue
                valid = arr[arr != NODATA]
                if valid.size:
                    dst.write(arr.astype(np.float32), 1, window=Window(c0, r0, nc, nr))
                    done += 1
                    lo, hi = min(lo, float(valid.min())), max(hi, float(valid.max()))
                progress(f"{surface.upper()} por teselas: {i + 1} de {len(wins)}")
        if not done:
            _rm_quiet(output_path)
            why = f" ({skipped[0]})" if skipped else ""
            return {"error": "Ninguna tesela produjo datos: ¿la nube tiene suelo clasificado (clase 2)?" + why}
        return {
            "input_path": input_path, "output_path": output_path, "surface": surface,
            "method": "tin-pdal-tiles" if use_pdal else "mean-tiles", "resolution": resolution, "shape": [rows, cols],
            "epsg": epsg, "crs_warning": None if epsg else "El GeoTIFF no tiene CRS asignado (revisa el CRS de la nube).",
            "elevation_min": round(lo, 3), "elevation_max": round(hi, 3), "points_used": None,
            "tiles": len(wins), "tiles_with_data": done, "tiles_skipped": skipped,
        }
    except pdal_cli.PipelineCancelled:
        _rm_quiet(output_path)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
