# ==============================================================================
# SCRIPT_ID: lidar_classify_calibration_zone_classifier
# DESCRIPTION: Clasificador de suelo por zona con una calibración dada y productos (MDT/DSM) por zona.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Clasificador de suelo por zona con una calibración dada y productos (MDT/DSM) por zona."""

from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import tempfile
import threading
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.complete import classify_arrays, multi_returns
from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.calibrate import _pdal, _read_ground, calibrate_las, thin_cell_for
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.full_run import _fill_and_smooth
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.metrics import complement, consensus_merge, local_spikes
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.profile import NOISE, NO_NOISE, ONLY_GROUND, _ground_stage, terrain_profile
from atlasgeo_ai.builtin_mcps.lidar.core.deps import NODATA
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled, Progress, _noop
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import lowest_per_cell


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
        except BaseException as exc:
            try:
                os.remove(tmp_out)
            except OSError:
                pass
            if not isinstance(exc, OSError):   # archivo en uso por el visor: se reintenta en la siguiente vista previa
                raise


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
    """Devuelve `f(las, nombre, núcleo) -> (clases, info)` para `classify_zones(zone_classifier=...)`.

    Por zona: adelgaza (punto más bajo por celda) -> [si el terreno de la zona es de otro tipo que el de la calibración,
    calibra su propia configuración una vez por tipo] -> filtro de suelo (PDAL) -> limpia picos -> contraste con el otro
    método (consenso) -> superficie del suelo en rejilla -> a TODOS los puntos de la zona les asigna clase 2 (suelo) si están
    a <= tolerancia de esa superficie, y el resto pasa de suelo (2) a sin clasificar. Las clases que ya traía la nube
    (vegetación, edificios...) se respetan. Con `complete`, en la MISMA zona (RAM acotada a la zona) se completan las demás
    clases: ruido 7, edificios 6, vegetación 3/4/5 y el resto 1 (`classify_arrays`). Con `products`, además genera el MDT (y DSM) de la zona con el MISMO suelo limpio."""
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
                full = classify_arrays(x, y, z, new, multi_returns(las))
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
