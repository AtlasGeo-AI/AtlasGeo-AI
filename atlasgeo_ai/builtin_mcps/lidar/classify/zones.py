# ==============================================================================
# SCRIPT_ID: lidar_classify_zones
# DESCRIPTION: Clasificación de nubes grandes por zonas (rectángulos), una tras otra y con RAM acotada.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Clasificación de nubes grandes por zonas (rectángulos), una tras otra y con RAM acotada."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from typing import Any, Callable

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.classifier import _class_names, _classify_las, _counts, deps_error
from atlasgeo_ai.builtin_mcps.lidar.core.deps import laspy
from atlasgeo_ai.builtin_mcps.lidar.core.io import _rm_quiet, _same_file
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled, Progress, _noop
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import lowest_per_cell


def _thin_zone_file(path: str, cell: float, x0: float, y0: float, both: bool) -> None:
    """Adelgaza el archivo de una zona en el sitio (quita los duplicados entre bloques del archivo de entrada)."""
    las = pdal_cli.read_las(path)
    n = len(las.points)
    if n < 1000:
        return
    idx = lowest_per_cell(np.asarray(las.x), np.asarray(las.y), np.asarray(las.z), cell, x0, y0, both)
    if idx.size < 0.85 * n:
        las.points = las.points[idx]
        las.write(path)


def _split_zone_files(input_path: str, boxes: dict[int, list[float]], tmp_dir: str, progress: Progress = _noop,
                      batch: int = 60, thin_cell: float | None = None, keep_top: bool = False) -> dict[int, str]:
    """Reparte la nube en un archivo LAS temporal por zona (con su margen) recorriendo el archivo UNA vez por lote de
    `batch` zonas, en lugar de recorrerlo entero por cada zona. Devuelve {índice de zona: ruta} (sin entrada = sin puntos).

    Con `thin_cell` cada bloque se adelgaza (punto más bajo por celda; más el más alto con `keep_top`) ANTES de repartirlo:
    las zonas quedan con una fracción de los puntos y su procesado no depende de la densidad de la nube."""
    files: dict[int, str] = {}
    keys = sorted(boxes)
    n_batches = max(1, -(-len(keys) // batch))
    for bi in range(n_batches):
        group = keys[bi * batch:(bi + 1) * batch]
        with pdal_cli.open_las(input_path) as r:
            h = r.header
            total = max(int(h.point_count), 1)
            writers: dict[int, Any] = {}
            seen = 0
            try:
                for chunk in r.chunk_iterator(2_000_000):
                    progress("")
                    if thin_cell:
                        chunk = chunk[lowest_per_cell(np.asarray(chunk.x), np.asarray(chunk.y), np.asarray(chunk.z), thin_cell,
                                                      float(h.mins[0]), float(h.mins[1]), keep_top)]
                    x, y = np.asarray(chunk.x), np.asarray(chunk.y)
                    cx0, cx1, cy0, cy1 = x.min(), x.max(), y.min(), y.max()
                    for k in group:
                        bx = boxes[k]
                        if bx[0] > cx1 or bx[2] < cx0 or bx[1] > cy1 or bx[3] < cy0:
                            continue
                        m = (x >= bx[0]) & (x <= bx[2]) & (y >= bx[1]) & (y <= bx[3])
                        if not m.any():
                            continue
                        w = writers.get(k)
                        if w is None:
                            hdr = laspy.LasHeader(version=h.version, point_format=h.point_format)
                            hdr.scales, hdr.offsets = h.scales, h.offsets
                            hdr.vlrs.extend(h.vlrs)
                            files[k] = os.path.join(tmp_dir, f"zone_{k}.las")
                            w = writers[k] = laspy.open(files[k], mode="w", header=hdr)
                        w.write_points(chunk[m])
                    prev = seen
                    seen += len(chunk)
                    if int(seen * 10 / total) != int(prev * 10 / total) or seen >= total:
                        progress(f"repartiendo {len(keys)} zona(s) en una pasada"
                                 + (f" (lote {bi + 1}/{n_batches})" if n_batches > 1 else "")
                                 + f": {seen:,} de {total:,} puntos")
            finally:
                for w in writers.values():
                    w.close()
            if thin_cell:
                for k in group:
                    if k in files and os.path.isfile(files[k]):
                        progress("")
                        _thin_zone_file(files[k], thin_cell, float(h.mins[0]), float(h.mins[1]), keep_top)
    return files


def classify_zones(input_path: str, output_path: str, zones: list[dict[str, Any]], model: str = "auto", *,
                   buffer_m: float = 15.0, min_building_height: float = 2.5, smooth: bool = True, device: str = "auto",
                   merge_existing: bool = True, progress: Progress = _noop, on_zone: Callable[[str, str, dict[str, Any]], None] | None = None,
                   zone_classifier: Callable[[Any, str, list[float]], tuple[Any, dict[str, Any]]] | None = None,
                   thin_cell: float | None = None, keep_top: bool = False, workers: int = 1) -> dict[str, Any]:
    """Clasifica cada zona `{"name", "bbox": [minx, miny, maxx, maxy]}` por separado y las escribe en UN solo LAS.

    Cada zona se lee con `buffer_m` de margen (para que los bordes no pierdan contexto vecino) y solo se guardan
    los puntos de dentro del rectángulo; los solapes entre zonas no se duplican. Si el usuario detiene el proceso
    (`progress("")` lanza `Cancelled`) el archivo queda con las zonas ya terminadas.

    `thin_cell`: adelgaza la nube al repartirla (un punto por celda de ese tamaño; `keep_top` conserva además el más alto
    por celda, necesario para un DSM). El resultado trae entonces la nube adelgazada, no todos los puntos: a cambio el
    tiempo y la memoria por zona no dependen de la densidad. Sin `thin_cell` se procesan todos los puntos (lento).

    `workers`: zonas procesadas a la vez (solo con `zone_classifier` y `thin_cell`; la escritura sigue en orden).

    `zone_classifier(las, nombre, [minx, miny, maxx, maxy]) -> (clases, info)`: si se da, sustituye al ML (p. ej. el suelo calibrado de `classify.calibration`);
    `info` puede traer "metrics" y "mean_confidence". El resto del flujo (buffer, acumulado, avance parcial) es el mismo.

    `merge_existing`: si `output_path` ya existe (corridas anteriores sobre otras zonas de la misma nube) su contenido
    se conserva —copiado por bloques, sin cargarlo entero— salvo lo que caiga dentro de las zonas que se re-procesan.
    Así se puede clasificar una zona, revisarla y luego lanzar el resto: el resultado va acumulándose en un solo archivo.
    """
    err = deps_error()
    if err:
        return {"error": err}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "input_path y output_path no pueden coincidir (no se sobrescribe el original)."}
    if not zones:
        return {"error": "Dibuja al menos una zona."}
    notify = on_zone or (lambda *_: None)
    t0 = time.time()
    with pdal_cli.open_las(input_path) as r0:
        src = r0.header
        hdr = laspy.LasHeader(version=src.version, point_format=src.point_format)
        hdr.scales, hdr.offsets = src.scales, src.offsets
        hdr.vlrs.extend(src.vlrs)
        live_rate = min(1.0, 150_000 / max(int(src.point_count), 1))
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    totals: dict[str, int] = {}
    done: list[dict[str, Any]] = []
    cancelled = False
    # Instantánea ligera (~150 000 pts si todo termina) del avance, para verla en la WebUI sin esperar al final.
    live_file = os.path.splitext(output_path)[0] + ".live.las"
    live_parts: list[Any] = []
    live_rng = np.random.default_rng()

    def _live_add(rec: Any) -> None:
        if live_rate < 1.0:
            idx = np.flatnonzero(live_rng.random(len(rec)) < live_rate)
            if idx.size == 0:
                return
            rec = rec[idx]
        live_parts.append(rec)

    def _live_flush() -> None:
        if not live_parts:
            return
        tmp_live = os.path.splitext(output_path)[0] + ".live.tmp.las"
        try:
            with laspy.open(tmp_live, mode="w", header=hdr) as lw:
                for part in live_parts:
                    lw.write_points(part)
            os.replace(tmp_live, live_file)
        except Exception:  # noqa: BLE001  (el visor puede tener el archivo abierto; se omite esta instantánea)
            _rm_quiet(tmp_live)

    written = 0
    copied = 0
    device_info: dict[str, Any] = {}
    base, ext = os.path.splitext(output_path)
    tmp_path = f"{base}.tmp{ext or '.las'}"                          # se escribe aparte y se reemplaza al terminar
    new_boxes = []
    for z in zones:
        try:
            bx = [float(v) for v in z["bbox"]]
            if bx[2] > bx[0] and bx[3] > bx[1]:
                new_boxes.append(bx)
        except (KeyError, TypeError, ValueError, IndexError):
            pass
    zone_boxes: dict[int, list[float]] = {}
    for zi, z in enumerate(zones, 1):                                      # zonas válidas, con su margen
        try:
            zb = [float(v) for v in z["bbox"]]
            if zb[2] > zb[0] and zb[3] > zb[1]:
                zone_boxes[zi] = [zb[0] - buffer_m, zb[1] - buffer_m, zb[2] + buffer_m, zb[3] + buffer_m]
        except (KeyError, TypeError, ValueError, IndexError):
            pass
    split_dir = tempfile.mkdtemp(prefix="atlasgeo_zones_")
    try:
        writer = laspy.open(tmp_path, mode="w", header=hdr)
    except BaseException:      # carpeta sin permiso o disco lleno: la carpeta de zonas no se queda en %TEMP%
        shutil.rmtree(split_dir, ignore_errors=True)
        raise
    try:
        zone_files: dict[int, str] = {}
        try:
            if zone_boxes:
                zone_files = _split_zone_files(input_path, zone_boxes, split_dir, progress, thin_cell=thin_cell, keep_top=keep_top)
        except Cancelled:                                                  # Detener durante el reparto: no se procesa ninguna zona
            cancelled = True
        if merge_existing and os.path.isfile(output_path):
            progress("conservando lo ya clasificado…")
            with pdal_cli.open_las(output_path) as prev_r:
                for chunk in prev_r.chunk_iterator(2_000_000):
                    progress("")
                    px, py = np.asarray(chunk.x), np.asarray(chunk.y)
                    keep = np.ones(px.shape[0], dtype=bool)
                    for bx in new_boxes:                              # lo que se vuelve a procesar se reemplaza
                        keep &= ~((px >= bx[0]) & (px <= bx[2]) & (py >= bx[1]) & (py <= bx[3]))
                    if keep.any():
                        sel = chunk[keep]
                        writer.write_points(sel)
                        _live_add(sel)
                        copied += int(keep.sum())
                        for k, v in _counts(np.asarray(chunk.classification)[keep]).items():
                            totals[k] = totals.get(k, 0) + v
            _live_flush()
        valid_idx = [i for i in range(1, len(zones) + 1) if i in zone_boxes]

        def _compute_zone(i: int, z: dict[str, Any]) -> dict[str, Any]:
            """Parte pesada de una zona (puede correr en un hilo): lee su archivo y obtiene las clases de sus puntos."""
            name = str(z.get("name") or f"Zona {i}")
            minx, miny, maxx, maxy = (float(v) for v in z["bbox"])
            progress("")
            notify(name, "procesando", {"index": i, "of": len(zones)})
            zf = zone_files.get(i)
            las = laspy.read(zf) if zf else None
            if las is None or len(las.points) < 500:
                return {"empty": int(len(las.points)) if las is not None else 0, "zf": zf}
            t1 = time.time()
            if zone_classifier is not None:
                new, info = zone_classifier(las, name, [minx, miny, maxx, maxy])
                info = {"metrics": {}, "mean_confidence": None, **info}
            else:
                new, info = _classify_las(las, model, min_building_height=min_building_height, smooth=smooth, save_model="",
                                          only_unclassified=False, progress=progress, label=name, device=device)
            return {"las": las, "new": new, "info": info, "t1": t1, "zf": zf}

        # Con el suelo calibrado y la nube adelgazada cada zona es liviana: varias se procesan a la vez (los filtros de PDAL
        # son procesos aparte). La escritura sigue siendo ordenada y de un solo hilo.
        pool = None
        futs: dict[int, Any] = {}
        n_workers = max(1, int(workers or 1))
        if zone_classifier is not None and thin_cell and n_workers > 1 and len(valid_idx) > 1 and not cancelled:
            from concurrent.futures import ThreadPoolExecutor

            pool = ThreadPoolExecutor(max_workers=min(n_workers, len(valid_idx)))
            futs = {i: pool.submit(_compute_zone, i, zones[i - 1]) for i in valid_idx}
            progress(f"procesando {len(valid_idx)} zona(s) con {min(n_workers, len(valid_idx))} en paralelo")
        try:
            for i, z in enumerate(zones, 1):
                if cancelled:
                    break
                name = str(z.get("name") or f"Zona {i}")
                try:
                    minx, miny, maxx, maxy = (float(v) for v in z["bbox"])
                    if not (maxx > minx and maxy > miny):
                        raise ValueError("rectángulo vacío")
                except (KeyError, TypeError, ValueError) as exc:
                    notify(name, "error", {"error": f"bbox inválido: {exc}"})
                    done.append({"name": name, "status": "error"})
                    continue
                try:
                    res = futs[i].result() if i in futs else _compute_zone(i, z)
                    if "empty" in res:
                        notify(name, "vacía", {"points": res["empty"], "index": i})
                        done.append({"name": name, "status": "vacía"})
                        if res["zf"]:
                            _rm_quiet(res["zf"])
                        continue
                    las, new, info, t1, zf = res["las"], res["new"], res["info"], res["t1"], res["zf"]
                    x, y = np.asarray(las.x), np.asarray(las.y)
                    core = (x >= minx) & (x <= maxx) & (y >= miny) & (y <= maxy)
                    for prev in done:                                       # no duplicar puntos en solapes
                        pb = prev.get("bbox")
                        if pb:
                            core &= ~((x >= pb[0]) & (x <= pb[2]) & (y >= pb[1]) & (y <= pb[3]))
                    las.classification = new.astype(np.asarray(las.classification).dtype)
                    sel = las.points[core]
                    writer.write_points(sel)
                    _live_add(sel)
                    _live_flush()
                    written += int(core.sum())
                    counts = _counts(new[core])
                    for k, v in counts.items():
                        totals[k] = totals.get(k, 0) + v
                    rec = {"name": name, "index": i, "status": "hecho", "points": int(core.sum()), "bbox": [minx, miny, maxx, maxy],
                           "seconds": round(time.time() - t1, 1), "class_counts": counts, "metrics": info["metrics"],
                           "mean_confidence": info["mean_confidence"]}
                    done.append(rec)
                    device_info = device_info or info.get("device", {})
                    notify(name, "hecho", rec)
                    del las, new, res
                    if zf:
                        _rm_quiet(zf)                                                  # libera el disco a medida que avanza
                except Cancelled:
                    cancelled = True
                    notify(name, "cancelada", {})
                    break
                except Exception as exc:  # noqa: BLE001
                    done.append({"name": name, "status": "error"})
                    notify(name, "error", {"error": str(exc), "index": i})
        finally:
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
    except BaseException:
        writer.close()
        _rm_quiet(tmp_path)
        _rm_quiet(live_file)
        shutil.rmtree(split_dir, ignore_errors=True)
        raise
    writer.close()
    _rm_quiet(live_file)
    shutil.rmtree(split_dir, ignore_errors=True)
    if written == 0:                                                     # nada nuevo: el resultado anterior (si había) queda intacto
        _rm_quiet(tmp_path)
        return {"error": "Detenido antes de terminar ninguna zona." if cancelled else "Ninguna zona produjo puntos (revisa los rectángulos y los errores)."}
    try:
        os.replace(tmp_path, output_path)
    except OSError as exc:     # la salida esta abierta en otro programa: la nube temporal (GB) no se deja tirada
        _rm_quiet(tmp_path)
        return {"error": f"No se pudo escribir {output_path} (¿esta abierto en otro programa?): {exc}"}
    return {"input_path": input_path, "output_path": output_path, "engine": "ml", "zones": done, "cancelled": cancelled,
            "total_points": written + copied, "new_points": written, "kept_points": copied, "device": device_info,
            "class_counts": totals, "class_names": _class_names(totals), "seconds": round(time.time() - t0, 1)}
