# ==============================================================================
# SCRIPT_ID: lidar_raster_dem
# DESCRIPTION: Generación de MDT/DSM: malla TIN con PDAL o promedio por celda, con freno por RAM.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Generación de MDT/DSM: malla TIN con PDAL o promedio por celda, con freno por RAM."""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.core.deps import MAX_GRID_CELLS, NODATA, _PDAL_ERROR, _PDAL_EXE, _RASTERIO_AVAILABLE, _RASTERIO_ERROR, _missing_deps, from_origin, log, rasterio
from atlasgeo_ai.builtin_mcps.lidar.core.io import _SAME_FILE_ERROR, _atomic_out, _ensure_parent, _header_cells, _pos, _ram_error, _read_las, _rm_quiet, _same_file
from atlasgeo_ai.builtin_mcps.lidar.raster.postprocess import _clean_dem_file
from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl


def _dem_tin_pdal_impl(input_path: str, output_path: str, resolution: float, classes: list[int],
                       clean_objects: bool = True, clean_max_slope: float = 8.0, fill_gaps: bool = True) -> dict[str, Any]:
    """MDT por MALLA: PDAL filtra las clases pedidas, triangula (Delaunay/TIN) y rasteriza la malla a `resolution` m.
    Interpola de verdad entre puntos de suelo (sin huecos por celdas sin puntos), sin cargar la nube en RAM de Python.

    Todo se calcula sobre un archivo TEMPORAL junto a `output_path` y solo al terminar bien se reemplaza (os.replace):
    un fallo (o una cancelación) nunca borra ni deja a medias un GeoTIFF previo del usuario. Si falta scipy el TIN se
    conserva sin la limpieza de huellas (`object_traces` explica el motivo)."""
    limits = ",".join(f"Classification[{int(c)}:{int(c)}]" for c in classes)
    _ensure_parent(output_path)
    tmp_tif = output_path + ".tin.tmp.tif"
    spec = {"pipeline": [
        {"type": "readers.las", "filename": input_path},
        {"type": "filters.range", "limits": limits},
        {"type": "filters.delaunay"},
        {"type": "filters.faceraster", "resolution": float(resolution)},
        {"type": "writers.raster", "filename": tmp_tif, "gdaldriver": "GTiff", "data_type": "float32", "nodata": NODATA},
    ]}
    try:
        pdal_cli.run_pipeline(_PDAL_EXE, spec)
        try:                                     # el borde exterior de la malla se interpola sin vecinos: se recorta 1 celda
            from scipy import ndimage

            with rasterio.open(tmp_tif) as ds0:
                b0, prof0 = ds0.read(1), ds0.profile
                if not prof0.get("tiled"):
                    prof0.pop("blockxsize", None)
                    prof0.pop("blockysize", None)
                nod = ds0.nodata if ds0.nodata is not None else NODATA
            ok0 = b0 != nod
            trimmed = ndimage.binary_erosion(ok0, iterations=1, border_value=0)
            if trimmed.sum() > 0:
                b0 = np.where(trimmed, b0, nod).astype(b0.dtype)
                with rasterio.open(tmp_tif, "w", **prof0) as dst0:
                    dst0.write(b0, 1)
        except ImportError:
            pass
        post: dict[str, Any] = {}
        if clean_objects or fill_gaps:
            try:
                post = _clean_dem_file(input_path, tmp_tif, classes, resolution, clean_max_slope, clean_objects, fill_gaps)
            except ImportError as exc:           # sin scipy: se entrega el TIN sin retoques (no se descarta)
                post = {"object_traces": {"skipped": f"retoques del MDT omitidos: falta scipy ({exc})"}}
                log.warning(f"[lidar] {post['object_traces']['skipped']}")
        traces = post.get("object_traces")
        with rasterio.open(tmp_tif) as ds:
            band = ds.read(1, masked=True)
            valid = band.compressed()
            if not valid.size:
                raise RuntimeError("la malla no produjo celdas con datos")
            epsg = ds.crs.to_epsg() if ds.crs else None
            rep = {
                "input_path": input_path, "output_path": output_path, "surface": "dtm", "method": "tin-pdal",
                "resolution": resolution, "shape": [ds.height, ds.width], "epsg": epsg,
                "crs_warning": None if epsg else "El GeoTIFF no tiene CRS asignado (revisa el CRS de la nube).",
                "elevation_min": round(float(valid.min()), 3), "elevation_max": round(float(valid.max()), 3),
                "points_used": None, "object_traces": traces, "gaps": post.get("gaps"),
                "ground_spacing_m": post.get("ground_spacing_m"),
            }
        os.replace(tmp_tif, output_path)
        return rep
    except Exception as exc:  # noqa: BLE001
        _rm_quiet(tmp_tif)                       # solo el temporal: el archivo previo del usuario no se toca
        if isinstance(exc, pdal_cli.PipelineCancelled):
            raise                                # cancelado por el usuario: no caer al promedio por celda
        return {"error": f"TIN con PDAL falló: {exc}"}
    except BaseException:
        _rm_quiet(tmp_tif)
        raise


def _generate_dem_impl(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    surface: str = "dtm",
    classes: list[int] | None = None,
    method: str = "auto",
    clean_objects: bool = True,
    clean_max_slope: float = 8.0,
    fill_gaps: bool = True,
) -> dict[str, Any]:
    """Lógica plana (sin async/MCP) de `generate_dem`, reutilizable por la WebUI.
    `clean_objects` (solo MDT con malla TIN): alisa las huellas de edificios/objetos (ver raster.clean).
    `fill_gaps` (solo MDT con malla TIN): rellena con superficie suave los huecos sin suelo y deja sin dato lo que queda
    fuera de la cobertura del vuelo (ver raster.gaps).

    Ver docstring de la tool `generate_dem` para el contrato completo.
    `method`: "tin" = malla Delaunay + rasterizado con PDAL (solo DTM; error si no hay PDAL o puntos), "mean" = promedio por
    celda (sin interpolar), "auto" (defecto) = TIN si PDAL está disponible y hay puntos, si no promedio por celda.
    `classes`: si se indica, SOLO esas clases ASPRS entran en la superficie (estricto: sin fallback a todos los puntos;
    error si ninguna existe). Con None se mantiene el comportamiento clásico (DTM = clase 2, o todo si no hay suelo).
    """
    missing = _missing_deps()
    if missing:
        return {"error": "No se puede generar el DEM. " + " ".join(missing)}
    if not _RASTERIO_AVAILABLE:
        return {"error": "No se puede generar el DEM (GeoTIFF). " + _RASTERIO_ERROR}
    if surface not in ("dtm", "dsm"):
        return {"error": "surface debe ser 'dtm' o 'dsm'."}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if method not in ("auto", "tin", "mean"):
        return {"error": "method debe ser 'auto', 'tin' o 'mean'."}
    if not _pos(resolution):
        return {"error": "resolution debe ser > 0."}
    if _same_file(input_path, output_path):
        return {"error": _SAME_FILE_ERROR}
    cells = _header_cells(input_path, resolution)
    if cells is not None and cells > MAX_GRID_CELLS:
        # la grilla densa no cabe en RAM: se procesa por teselas (RAM acotada) en vez de reventar la memoria
        rep = _generate_dem_tiled_impl(input_path, output_path, resolution, surface, list(classes) if classes else None,
                                       clean_objects=clean_objects, clean_max_slope=clean_max_slope, fill_gaps=fill_gaps)
        if "error" not in rep:
            rep["engine_note"] = (f"La grilla ({cells:,} celdas) supera el tope de {MAX_GRID_CELLS:,}: se generó por "
                                  "teselas (puede haber diferencias mínimas en los bordes de las teselas).")
        return rep
    low = _ram_error(input_path, resolution, "El MDT" if surface == "dtm" else "El DSM")
    if low:
        return {"error": low, "suggest_tiled": True}

    if surface == "dtm" and method != "mean":
        if _PDAL_EXE is None:
            if method == "tin":
                return {"error": "method='tin' requiere PDAL. " + _PDAL_ERROR}
        else:
            tin = _dem_tin_pdal_impl(input_path, output_path, resolution, list(classes) if classes else [2], clean_objects,
                                   clean_max_slope, fill_gaps)
            if "error" not in tin or method == "tin":
                return tin
            log.warning(f"[lidar] {tin['error']}; se usa el promedio por celda")

    try:
        pdal_cli.check_cancel()
        las = _read_las(input_path)
        x_all = np.asarray(las.x, dtype=np.float64)
        y_all = np.asarray(las.y, dtype=np.float64)
        z_all = np.asarray(las.z, dtype=np.float64)
        pdal_cli.check_cancel()

        if classes:
            sel_mask = np.isin(np.asarray(las.classification), list(classes))
            if not sel_mask.any():
                return {"error": f"La nube no tiene puntos de las clases {sorted(classes)}. "
                                 "Clasifica el suelo primero o elige otras clases visibles."}
            x, y, z = x_all[sel_mask], y_all[sel_mask], z_all[sel_mask]
        elif surface == "dtm":
            ground_mask = np.asarray(las.classification) == 2
            if not ground_mask.any():
                log.warning(
                    f"[lidar] {input_path} no tiene puntos clase 2 (ground); "
                    "usando todos los puntos para el DTM. Corre classify_ground primero."
                )
                ground_mask = np.ones_like(x_all, dtype=bool)
            x, y, z = x_all[ground_mask], y_all[ground_mask], z_all[ground_mask]
        else:
            x, y, z = x_all, y_all, z_all

        minx, maxx = float(x.min()), float(x.max())
        miny, maxy = float(y.min()), float(y.max())
        cols = max(1, int(np.ceil((maxx - minx) / resolution)))
        rows = max(1, int(np.ceil((maxy - miny) / resolution)))

        col_idx = np.clip(((x - minx) / resolution).astype(np.int64), 0, cols - 1)
        row_idx = np.clip(((maxy - y) / resolution).astype(np.int64), 0, rows - 1)  # fila 0 = norte
        cell_id = row_idx * cols + col_idx

        pdal_cli.check_cancel()
        arr = np.full(rows * cols, NODATA, dtype=np.float64)
        if surface == "dsm":
            np.maximum.at(arr, cell_id, z)
            filled_ids = np.unique(cell_id)
        else:
            sums = np.zeros(rows * cols, dtype=np.float64)
            counts = np.zeros(rows * cols, dtype=np.int64)
            np.add.at(sums, cell_id, z)
            np.add.at(counts, cell_id, 1)
            filled_ids = np.unique(cell_id)
            arr[filled_ids] = sums[filled_ids] / counts[filled_ids]

        dem = arr.reshape(rows, cols).astype(np.float32)

        epsg = None
        crs = None
        try:
            crs = las.header.parse_crs()
            if crs is not None:
                epsg = crs.to_epsg()
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[lidar] no se pudo parsear CRS para generate_dem: {exc}")

        transform = from_origin(minx, maxy, resolution, resolution)
        _ensure_parent(output_path)
        with _atomic_out(output_path) as tmp_out:
            with rasterio.open(
                tmp_out,
                "w",
                driver="GTiff",
                height=rows,
                width=cols,
                count=1,
                dtype="float32",
                crs=crs,
                transform=transform,
                nodata=NODATA,
            ) as dst:
                dst.write(dem, 1)

        valid = dem[dem != NODATA]
        return {
            "input_path": input_path,
            "output_path": output_path,
            "surface": surface,
            "resolution": resolution,
            "shape": [rows, cols],
            "epsg": epsg,
            "crs_warning": None if epsg else "No se encontró CRS en el header LAS; el GeoTIFF se escribió sin CRS asignado.",
            "elevation_min": round(float(valid.min()), 3) if valid.size else None,
            "elevation_max": round(float(valid.max()), 3) if valid.size else None,
            "points_used": int(len(x)),
        }
    except pdal_cli.PipelineCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        log.error(f"[lidar] error en generate_dem({input_path}): {exc}")
        return {"error": f"Falló la generación del DEM: {exc}"}
