"""Jobs de LiDAR: llaman a las funciones de builtin_mcps/lidar sin pasar por MCP ni LLM."""

from __future__ import annotations

import asyncio
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools import lidar_stage
from atlasgeo_ai.views.webui.jobs.job import Job, JobCancelled
from atlasgeo_ai.views.webui.jobs.process import _rescan_after, _within_workspace


def _lidar_path(p: dict[str, Any], key: str = "path") -> str:
    raw = (p.get(key) or "").strip().strip('"')
    if not raw:
        raise SystemExit(f"'{key}' requerido")
    if not (_within_workspace(Path(raw)) or lidar_stage.is_staged(raw)):
        raise SystemExit("ruta fuera de workspaces registrados")
    return raw


def _lidar_flag(raw: Any) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _lidar_output_path(input_path: str, suffix: str) -> str:
    src = Path(input_path)
    return str(src.with_name(f"{src.stem}{suffix}{src.suffix or '.las'}"))


def _lidar_out(p: dict[str, Any], input_path: str, suffix: str, need_bytes: float | None = None) -> str:
    """Salida de un Job LiDAR: la explícita (la WebUI guarda directo en el workspace), o (stage=1) el área de vista
    previa, o junto al original (CLI/LLM). Antes de procesar comprueba que quepa: por defecto, tanto como la entrada
    (una nube clasificada tiene los mismos puntos); `need_bytes=0` omite la comprobación."""
    explicit = (p.get("output_path") or "").strip()
    if explicit:
        out = explicit
    elif _lidar_flag(p.get("stage")):
        out = lidar_stage.stage_path(input_path, suffix)
    else:
        out = _lidar_output_path(input_path, suffix)
    need = need_bytes if need_bytes is not None else (os.path.getsize(input_path) if os.path.isfile(input_path) else 0)
    if need:
        _lidar_check_space(out, need)
    return out


def _lidar_check_space(out: str, need_bytes: float, what: str = "la nube clasificada") -> None:
    folder = Path(out).parent
    if not folder.is_dir():
        return
    try:
        lidar_stage.ensure_space(folder, need_bytes, what)
    except OSError as exc:
        raise SystemExit(str(exc)) from None


def _round_up(v: float, step: float = 0.1) -> float:
    """Redondea hacia arriba a `step` (resolución sugerida, p. ej. 0.32 -> 0.4)."""
    return round(math.ceil(v / step - 1e-9) * step, 2)


def _lidar_stage_on(p: dict[str, Any]) -> bool:
    return _lidar_flag(p.get("stage"))


def _lidar_progress(job: "Job"):
    """Callback de progreso seguro para hilos (los impl corren en asyncio.to_thread)."""
    from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled

    loop = asyncio.get_running_loop()

    def progress(msg: str) -> None:
        if job.cancelled:                       # "" = latido: solo comprueba si el usuario detuvo el Job
            raise Cancelled()
        if msg:
            loop.call_soon_threadsafe(job.emit, "sys", msg)

    return progress


def _lidar_int_list(raw: Any) -> list[int] | None:
    """Convierte '2,3, 4' o [2,3,4] a [2,3,4]; cadena vacía/None -> None."""
    if raw is None:
        return None
    if isinstance(raw, list):
        vals = raw
    else:
        raw = str(raw).strip()
        if not raw:
            return None
        vals = [v.strip() for v in raw.split(",") if v.strip()]
    out = [int(float(v)) for v in vals if str(v).strip() != ""]
    return out or None


def _lidar_float(raw: Any) -> float | None:
    raw = "" if raw is None else str(raw).strip()
    if not raw:
        return None
    return float(raw)


async def h_lidar_info(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.info import _las_info_impl

    path = _lidar_path(p)
    job.emit("sys", f"Leyendo metadatos de {path}")
    rep = await asyncio.to_thread(_las_info_impl, path)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"{rep['point_count']} puntos · formato {rep['point_format_id']} · LAS {rep['las_version']}")
    job.emit("out", f"EPSG: {rep.get('epsg') or 'no declarado'}")
    job.emit("out", f"BBox min: {rep['bbox']['min']}")
    job.emit("out", f"BBox max: {rep['bbox']['max']}")
    for cls, count in rep["classification_histogram"].items():
        job.emit("out", f"  clase {cls}: {count}")


async def h_lidar_classify_ground(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify.ground import _classify_ground_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_ground")
    cell_size = float(p.get("cell_size") or 1.0)
    height_threshold = float(p.get("height_threshold") or 0.5)
    engine = (p.get("engine") or "auto").strip().lower()
    pdal_method = (p.get("pdal_method") or "smrf").strip().lower()
    job.emit("sys", f"Clasificando suelo (motor={engine}) en {input_path}")
    rep = await asyncio.to_thread(
        _classify_ground_impl, input_path, output_path, cell_size, height_threshold, engine, pdal_method
    )
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit(
        "ok",
        f"[{rep['method']}] Suelo: {rep['ground_points']}/{rep['total_points']} puntos ({rep['ground_pct']}%) "
        f"-> {rep['output_path']}",
    )
    await _rescan_after(job, rep["output_path"])
    if rep.get("engine_note"):
        job.emit("warn", rep["engine_note"])


async def h_lidar_classify_noise(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_noise_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_sinruido")
    job.emit("sys", f"Detectando ruido en {input_path}")
    rep = await asyncio.to_thread(_classify_noise_impl, input_path, output_path)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"[{rep['method']}] Ruido (clase 7): {rep['noise_points']}/{rep['total_points']} ({rep['noise_pct']}%) -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])


async def h_lidar_classify_vegetation(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_vegetation_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_veg")
    job.emit("sys", f"Clasificando vegetación por altura en {input_path}")
    rep = await asyncio.to_thread(_classify_vegetation_impl, input_path, output_path)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"Vegetación baja {rep['low_vegetation']} · media {rep['medium_vegetation']} · alta {rep['high_vegetation']} -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])


def _lidar_report_classes(job: "Job", rep: dict[str, Any]) -> None:
    total = rep["total_points"] or 1
    for cls, count in sorted(rep["class_counts"].items(), key=lambda kv: int(kv[0])):
        name = rep["class_names"].get(cls, f"clase {cls}")
        job.emit("out", f"  {cls:>2} {name:<12} {count:>10,}  ({100.0 * count / total:.1f}%)")


def _lidar_report_device(job: "Job", rep: dict[str, Any]) -> None:
    d = rep.get("device") or {}
    if d:
        job.emit("out", f"Procesado en {'GPU' if d.get('device') == 'gpu' else 'CPU'} ({d.get('engine')})")
        if d.get("fallback"):
            job.emit("warn", d["fallback"])


async def h_lidar_classify_ml(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    input_path = _lidar_path(p)
    model = (p.get("model") or "auto").strip() or "auto"
    output_path = _lidar_out(p, input_path, "_ml")
    job.emit("sys", f"Clasificación ML ({'auto-entrenada en la propia nube' if model == 'auto' else 'modelo ' + model}) de {input_path}")
    progress = _lidar_progress(job)          # se crea en el hilo del loop, no dentro del worker
    rep = await asyncio.to_thread(
        lambda: ml.classify_ml(
            input_path, output_path, model,
            min_building_height=float(p.get("min_building_height") or 2.5),
            smooth=str(p.get("smooth", "1")).lower() not in ("0", "false", "no"),
            save_model=(p.get("save_model") or "").strip(),
            only_unclassified=str(p.get("only_unclassified") or "").lower() in ("1", "true", "yes"),
            device=(p.get("device") or "auto"), progress=progress,
        )
    )
    if "error" in rep:
        raise SystemExit(rep["error"])
    pr = rep["params"]
    job.emit("out", f"Parámetros estimados solos: celda {pr['cell_m']} m · pendiente {pr['slope_tan']} · tolerancia de suelo {pr['ground_tol_m']} m")
    _lidar_report_classes(job, rep)
    m = rep.get("metrics") or {}
    if m:
        job.emit("out", f"Validación ({m.get('validation')}): F1 macro {m['macro_f1']} · exactitud {m['accuracy']}")
    _lidar_report_device(job, rep)
    job.emit("ok", f"[{rep['method']}] {rep['total_points']:,} puntos en {rep['seconds']} s · confianza media {rep['mean_confidence']} "
                   f"({rep['low_confidence_pct']}% dudosos) -> {rep['output_path']}")
    if p.get("save_model"):
        job.emit("ok", f"Modelo guardado como '{p['save_model']}': reutilízalo en otras hojas con model={p['save_model']}")
    await _rescan_after(job, rep["output_path"])


async def h_lidar_classify_zones(job: "Job", p: dict[str, Any]) -> None:
    """Nubes grandes: clasifica con ML los rectángulos que dibujó el usuario, UNO tras otro (RAM = una zona).
    El usuario puede detener el proceso; lo ya terminado queda escrito."""
    from atlasgeo_ai.builtin_mcps.lidar.classify.zones import classify_zones

    input_path = _lidar_path(p)
    raw = p.get("zones") or "[]"
    try:
        zones = json.loads(raw) if isinstance(raw, str) else list(raw)
    except ValueError:
        raise SystemExit("'zones' inválido (JSON de [{name, bbox}])") from None
    if not zones:
        raise SystemExit("Dibuja al menos una zona")
    model = (p.get("model") or "auto").strip() or "auto"
    ground_auto = str(p.get("method") or "").strip().lower() == "ground-auto"
    zone_classifier = None
    thin_cell: float | None = None
    keep_top = False
    want_dsm = False
    if ground_auto:
        from atlasgeo_ai.builtin_mcps.lidar.classify import calibration

        try:
            cfg = json.loads(p["params"]) if isinstance(p.get("params"), str) else dict(p.get("params") or {})
        except ValueError:
            raise SystemExit("'params' inválido (JSON)") from None
        if not cfg.get("method"):
            raise SystemExit("Calibra primero en una zona («Calibrar en zona»): no hay configuración de suelo que aplicar")
        err = calibration.deps_error()
        if err:
            raise SystemExit(err)
        res_m = float(p.get("resolution") or 1.0)
        products = None
        want_mdt = str(p.get("mdt") or "1").strip().lower() not in ("0", "false", "no", "off")
        want_dsm = _lidar_flag(p.get("dsm"))
        full_cloud = _lidar_flag(p.get("full"))
        if not full_cloud:                       # por defecto la nube se adelgaza al repartirla (rápido y con poca RAM)
            thin_cell = calibration.thin_cell_for(res_m)
            keep_top = want_dsm or _lidar_flag(p.get("keep_top"))
        if want_mdt or want_dsm:
            base_out = _lidar_out(p, input_path, "_suelo_zonas", need_bytes=0)
            mdt_path = (lidar_stage.stage_path(input_path, "_mdt", ".tif") if _lidar_stage_on(p)
                        else str(Path(input_path).with_suffix("")) + "_mdt.tif") if want_mdt else None
            dsm_path = (lidar_stage.stage_path(input_path, "_dsm", ".tif") if _lidar_stage_on(p)
                        else str(Path(input_path).with_suffix("")) + "_dsm.tif") if want_dsm else None
            products = calibration.ZoneProducts(str(Path(base_out).with_name(Path(base_out).stem + "_zonas")), mdt_path, dsm_path,
                                             res_m, calibration.grid_origin(input_path, res_m),
                                             float(p.get("smooth") or 0.7), int(float(p.get("fill_cells") or 3)))
        complete = _lidar_flag(p.get("complete") if p.get("complete") is not None else "1")
        if complete:
            job.emit("sys", "En cada zona, tras el suelo se completan las clases: ruido (7), edificios (6), vegetación "
                            "baja/media/alta (3/4/5) y el resto sin clasificar (1). Edificios es una aproximación geométrica: revísala")
        zone_classifier = calibration.make_zone_classifier(cfg, res_m, progress=_lidar_progress(job), products=products,
                                                        membership=bool(thin_cell), complete=complete)
    output_path = _lidar_out(p, input_path, "_suelo_zonas" if ground_auto else "_zonas_ml", need_bytes=0)
    # espacio ANTES de procesar: la salida (lo que ya tenía + las zonas nuevas, se reescribe en un .tmp) y los recortes
    # temporales de cada zona (con su margen) en la carpeta temporal del sistema
    est = await asyncio.to_thread(lidar_stage.zone_bytes_estimate, input_path, zones, thin_cell, keep_top)
    prev = os.path.getsize(output_path) if os.path.isfile(output_path) else 0
    _lidar_check_space(output_path, prev + est)
    _lidar_check_space(os.path.join(tempfile.gettempdir(), "x"),
                       await asyncio.to_thread(lidar_stage.zone_bytes_estimate, input_path, zones, thin_cell, keep_top,
                                               float(p.get("buffer_m") or 15.0)),
                       "los recortes temporales de las zonas")
    job.emit("sys", f"{len(zones)} zona(s) de {Path(input_path).name}: se procesan una a una "
                    + (f"(suelo con la calibración: {cfg.get('name')}; MDT{' y DSM' if want_dsm else ''} por zona)" if ground_auto else (f"(modelo guardado: {model})" if model not in ("", "auto")
                                                                  else "(modelo: AUTO — sin modelo guardado: se entrena en cada zona con pseudo-etiquetas; no es tu modelo entrenado)")))
    if ground_auto:
        job.emit("sys", (f"Nube adelgazada a 1 punto por celda de {thin_cell} m" + (" (más el más alto, para DSM/CHM)" if keep_top else "")
                         + ": rápido y con poca RAM; marca «Nube completa» para clasificar todos los puntos (lento)")
                 if thin_cell else "Nube completa: se clasifican TODOS los puntos de cada zona (lento y con más RAM)")
        job.emit("out", "[productos] " + json.dumps({"cloud": output_path, "mdt": products.mdt_path if products else None,
                                                      "dsm": products.dsm_path if products else None}))
    loop = asyncio.get_running_loop()
    n_zones = len(zones)
    finished = [0]                                     # con zonas en paralelo el avance es «zonas terminadas / total»

    def on_zone(name: str, status: str, info: dict[str, Any]) -> None:
        extra = ""
        idx = int(info.get("index") or 0)
        if status == "hecho":
            extra = f" · {info['points']:,} pts · {info['seconds']} s"
        elif status == "error":
            extra = f" · {info.get('error')}"
        loop.call_soon_threadsafe(job.emit, "ok" if status == "hecho" else "sys", f"[zona {name}] {status}{extra}")
        if status == "procesando" and idx:
            loop.call_soon_threadsafe(job.emit, "sys", f"[{int(100 * finished[0] / n_zones):3d}%] zona {idx}/{n_zones}: {name}…")
        elif status in ("hecho", "vacía", "error") and idx:
            finished[0] += 1
            loop.call_soon_threadsafe(job.emit, "sys", f"[{int(100 * finished[0] / n_zones):3d}%] zona {idx}/{n_zones} {status} "
                                                        f"({finished[0]}/{n_zones} terminadas)")

    progress = _lidar_progress(job)
    rep = await asyncio.to_thread(lambda: classify_zones(
        input_path, output_path, zones, model, buffer_m=float(p.get("buffer_m") or 15.0),
        min_building_height=float(p.get("min_building_height") or 2.5), device=(p.get("device") or "auto"),
        progress=progress, on_zone=on_zone, zone_classifier=zone_classifier, thin_cell=thin_cell, keep_top=keep_top,
        workers=(int(float(p.get("workers") or 0)) or min(4, max(1, (os.cpu_count() or 2) - 1))) if thin_cell else 1))
    if "error" in rep:
        if job.cancelled:
            raise JobCancelled()
        raise SystemExit(rep["error"])
    _lidar_report_classes(job, rep)
    _lidar_report_device(job, rep)
    if rep.get("kept_points"):
        job.emit("out", f"Se conservaron {rep['kept_points']:,} puntos de zonas procesadas antes; nuevos: {rep['new_points']:,}")
    ok = sum(1 for z in rep["zones"] if z["status"] == "hecho")
    used = (f" · modelo: {model}" if model not in ("", "auto") else " · modelo: auto") if not ground_auto else ""
    job.emit("ok", f"{ok}/{len(zones)} zonas clasificadas · {rep['total_points']:,} puntos{used} -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])
    if rep["cancelled"]:
        raise JobCancelled()


async def h_lidar_train_model(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.classify import ml

    raw = p.get("paths") or p.get("path") or ""
    paths = [_lidar_path({"path": s.strip()}) for s in (raw if isinstance(raw, list) else str(raw).replace(";", ",").split(",")) if s.strip()]
    name = (p.get("name") or "").strip()
    if not name:
        raise SystemExit("'name' requerido (nombre del modelo)")
    replace = str(p.get("replace") or "").lower() in ("1", "true", "yes")
    job.emit("sys", f"Entrenando el modelo '{name}' con {len(paths)} nube(s) ya clasificadas"
             + ("" if replace else " (si el modelo ya existe, se le AÑADEN: acumula lo aprendido)"))
    progress = _lidar_progress(job)
    rep = await asyncio.to_thread(lambda: ml.train_model(paths, name, add=not replace, device=(p.get("device") or "auto"), progress=progress))
    if "error" in rep:
        raise SystemExit(rep["error"])
    m = rep["metrics"]
    if m:
        job.emit("out", f"Validación ({m.get('validation')}): F1 macro {m['macro_f1']} · exactitud {m['accuracy']}")
    job.emit("ok", f"Modelo '{rep['name']}' guardado ({rep['seconds']} s): {rep['n_clouds']} nube(s) acumuladas, "
                   f"{rep['n_train']:,} puntos de muestra -> {rep['model_path']}")


async def h_lidar_filter_points(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.edit import _filter_points_impl

    input_path = _lidar_path(p)
    output_path = _lidar_out(p, input_path, "_filtered")
    keep = _lidar_int_list(p.get("keep_classifications"))
    remove = _lidar_int_list(p.get("remove_classifications"))
    min_z = _lidar_float(p.get("min_z"))
    max_z = _lidar_float(p.get("max_z"))
    sor = str(p.get("statistical_outlier_removal") or "").strip() not in ("", "0", "false", "False")
    sor_k = int(p.get("sor_k") or 8)
    sor_std_ratio = float(p.get("sor_std_ratio") or 2.0)
    job.emit("sys", f"Filtrando puntos de {input_path}")
    rep = await asyncio.to_thread(
        _filter_points_impl, input_path, output_path, keep, remove, min_z, max_z, sor, sor_k, sor_std_ratio
    )
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit(
        "ok",
        f"Conservados {rep['kept_points']}/{rep['total_points']} puntos "
        f"(eliminados {rep['removed_points']}, {rep['removed_pct']}%) -> {rep['output_path']}",
    )
    await _rescan_after(job, rep["output_path"])
    for crit, n in (rep.get("removed_by_criterion") or {}).items():
        job.emit("out", f"  {crit}: {n} puntos no cumplen el criterio")
    if rep.get("statistical_outlier_removal"):
        sor_info = rep["statistical_outlier_removal"]
        job.emit("out", f"  SOR (k={sor_info['k']}, std_ratio={sor_info['std_ratio']}): {sor_info['method']}")


async def h_lidar_point_density(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.info import _point_density_impl

    path = _lidar_path(p)
    cell_size = float(p.get("cell_size") or 1.0)
    job.emit("sys", f"Calculando densidad de puntos en {path}")
    rep = await asyncio.to_thread(_point_density_impl, path, cell_size)
    if "error" in rep:
        raise SystemExit(rep["error"])
    d = rep["density_points_per_m2"]
    job.emit(
        "ok",
        f"Densidad (pts/m²): min={d['min']} max={d['max']} media={d['mean']} std={d['std']} "
        f"({rep['occupied_cells']} celdas ocupadas, celda={cell_size}m)",
    )


async def h_lidar_generate_dem(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.core.deps import _RASTERIO_AVAILABLE, _RASTERIO_ERROR
    from atlasgeo_ai.builtin_mcps.lidar.raster.dem import _generate_dem_impl
    from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl

    if not _RASTERIO_AVAILABLE:
        raise SystemExit("No se puede generar el DEM (GeoTIFF). " + _RASTERIO_ERROR)
    input_path = _lidar_path(p)
    surface = (p.get("surface") or "dtm").strip().lower()
    resolution = float(p.get("resolution") or 1.0)
    output_path = (p.get("output_path") or "").strip()
    if not output_path:
        output_path = (lidar_stage.stage_path(input_path, f"_{surface}", ".tif") if _lidar_stage_on(p)
                       else str(Path(input_path).with_suffix("")) + f"_{surface}.tif")
    job.emit("sys", f"Generando {surface.upper()} (resolución {resolution}m) desde {input_path}")
    classes = _lidar_int_list(p.get("classes"))
    if not classes and surface == "dtm":
        classes = [2]                      # WebUI: un DTM es SOLO suelo (sin caer en «todos los puntos» si no hay clasificación)
    job.emit("sys", "Clases usadas: " + (", ".join(map(str, classes)) if classes else "todas") + f" · nube: {Path(input_path).name}")
    if classes:                                       # fallar en segundos (no tras leer 7 GB) si la nube no trae esas clases
        from atlasgeo_ai.builtin_mcps.lidar.points.info import _has_class_sample

        job.emit("sys", "Comprobando que la nube tenga suelo clasificado…")
        if await asyncio.to_thread(_has_class_sample, input_path, classes) is False:
            raise SystemExit(f"'{Path(input_path).name}' no tiene puntos de la(s) clase(s) {', '.join(map(str, classes))} "
                             "(¿es la nube original sin clasificar?). Abre el RESULTADO clasificado y genera el producto desde ahí, "
                             "o clasifica primero (paso 3).")
    clean = str(p.get("clean") if p.get("clean") is not None else "1").strip().lower() not in ("0", "false", "no", "off")
    if surface == "dtm" and clean:
        job.emit("sys", "Se corrigen las huellas de edificios/objetos del MDT: interpola desde el terreno vecino y solo en terreno llano y solo lo anómalo (desactívalo con «Alisar huellas» si no lo quieres)")
    try:
        clean_slope = float(p.get("clean_slope") or 8.0)
    except ValueError:
        clean_slope = 8.0
    fill = str(p.get("fill_gaps") if p.get("fill_gaps") is not None else "1").strip().lower() not in ("0", "false", "no", "off")
    if surface == "dtm" and fill:
        job.emit("sys", "Los huecos sin suelo se rellenan con una superficie suave (no con planos del TIN) y lo que queda fuera "
                        "de la cobertura del vuelo queda sin dato (desactívalo con «Rellenar huecos» si no lo quieres)")
    if _lidar_flag(p.get("tiled")):
        tile_m = float(p.get("tile_size") or 500)
        job.emit("sys", f"Modo POR TESELAS ({tile_m:g} m): usa menos RAM, pero pueden aparecer diferencias mínimas en los bordes de las teselas")
        rep = await asyncio.to_thread(_generate_dem_tiled_impl, input_path, output_path, resolution, surface, classes, tile_m,
                                      _lidar_progress(job), clean, clean_slope, fill)
        for w in rep.get("tiles_skipped") or []:
            job.emit("warn", f"Tesela omitida ({w})")
    else:
        rep = await asyncio.to_thread(lambda: _generate_dem_impl(input_path, output_path, resolution, surface, classes, clean_objects=clean,
                                                                  clean_max_slope=clean_slope, fill_gaps=fill))
    if "error" in rep:
        raise SystemExit(rep["error"])
    method = {"tin-pdal": "malla TIN (PDAL)", "tin-pdal-tiles": "malla TIN (PDAL) por teselas",
              "mean-tiles": "promedio por celda por teselas"}.get(rep.get("method"), "promedio por celda")
    tr = rep.get("object_traces")
    if tr and tr.get("objects"):
        job.emit("out", f"Huellas corregidas: {tr['objects']} objeto(s) · {tr.get('changed_pct', tr['filled_pct'])} % del MDT modificado (el resto no se toca)"
                        + (f" · {tr['skipped_hills']} hueco(s) en cerro/pie de cerro sin tocar" if tr.get("skipped_hills") else "")
                        + (f" · {tr['skipped_large']} hueco(s) enormes sin tocar" if tr.get("skipped_large") else ""))
    gaps = rep.get("gaps") or {}
    if gaps.get("holes"):
        job.emit("out", f"Huecos sin suelo rellenados en suave: {gaps['holes']} ({gaps['filled_pct']} % del MDT, el mayor "
                        f"{gaps['largest_m2']:,} m²)" + (f" · fuera de cobertura, sin dato: {gaps['outside_pct']} %"
                                                          if gaps.get("outside_pct") else ""))
    spacing = rep.get("ground_spacing_m")
    if spacing:
        job.emit("out", f"Separación media de los puntos de suelo: {spacing:.2f} m")
        if resolution < spacing:
            job.emit("warn", f"La resolución {resolution:g} m es más fina que la separación de los puntos de suelo ({spacing:.2f} m): "
                             f"entre punto y punto solo hay triángulos y se verán facetas. Usa al menos {_round_up(spacing):g} m.")
    job.emit(
        "ok",
        f"{rep['surface'].upper()} generado ({method}) -> {rep['output_path']} "
        f"(forma {rep['shape']}, elevación {rep['elevation_min']}..{rep['elevation_max']})",
    )
    await _rescan_after(job, rep["output_path"])
    if rep.get("crs_warning"):
        job.emit("warn", rep["crs_warning"])


async def h_lidar_auto_dtm(job: "Job", p: dict[str, Any]) -> None:
    """MDT automático sin puntos de control: calibra el filtro de suelo en una ventana pequeña (validación cruzada) y,
    si no es `calibrate_only`, genera el MDT de TODA la nube por teselas con malla TIN limpia + informe de calidad.
    Emite líneas `[autodtm] {json}` que la WebUI usa para mostrar y reutilizar la calibración."""
    from atlasgeo_ai.builtin_mcps.lidar.classify import calibration
    from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled

    input_path = _lidar_path(p)
    resolution = float(p.get("resolution") or 1.0)
    progress = _lidar_progress(job)
    bbox = None
    raw_bbox = str(p.get("bbox") or "").replace(";", ",")
    if raw_bbox.strip():
        try:
            bbox = [float(v) for v in raw_bbox.split(",") if v.strip()]
        except ValueError:
            raise SystemExit("bbox inválido: usa minx,miny,maxx,maxy") from None
        if len(bbox) != 4 or not (bbox[2] > bbox[0] and bbox[3] > bbox[1]):
            raise SystemExit("bbox inválido: usa minx,miny,maxx,maxy")
    params = None
    if str(p.get("params") or "").strip():
        try:
            params = json.loads(p["params"]) if isinstance(p["params"], str) else dict(p["params"])
        except ValueError:
            raise SystemExit("'params' inválido (JSON)") from None
    calibrate_only = _lidar_flag(p.get("calibrate_only"))
    try:
        if calibrate_only:
            if bbox is None:
                raise SystemExit("Dibuja una zona pequeña (≈200×200 m) sobre terreno representativo para calibrar")
            job.emit("sys", f"Calibrando en la zona {[round(v) for v in bbox]} (sin puntos de control: validación cruzada)")
            rep = await asyncio.to_thread(calibration.calibrate, input_path, bbox, progress, resolution)
            if "error" in rep:
                raise SystemExit(rep["error"])
            b = rep["best_metrics"]
            job.emit("ok", f"Mejor: {rep['best']['name']} · RMSE {b.get('rmse')} m · P95 {b.get('p95')} m · cobertura {b.get('cover_pct')}% · {rep['seconds']} s")
            job.emit("out", "[autodtm] " + json.dumps({"calibration": rep}, default=float))
            return
        output_path = (p.get("output_path") or "").strip() or (
            lidar_stage.stage_path(input_path, "_mdt_auto", ".tif") if _lidar_stage_on(p)
            else str(Path(input_path).with_suffix("")) + "_mdt_auto.tif")
        job.emit("sys", f"MDT automático de {Path(input_path).name} (resolución {resolution} m)"
                        + (" con la calibración elegida" if params else " · se calibra primero en una ventana automática"))
        rep = await asyncio.to_thread(calibration.run_auto_dtm, input_path, output_path, resolution, params, bbox,
                                      float(p.get("smooth") or 0.7), int(float(p.get("fill_cells") or 3)), progress, True,
                                      str(p.get("consensus") or "1").strip().lower() not in ("0", "false", "no", "off"))
    except Cancelled:
        raise JobCancelled() from None
    if "error" in rep:
        if job.cancelled:
            raise JobCancelled()
        raise SystemExit(rep["error"])
    qc = rep["qc"]
    job.emit("ok", f"MDT -> {rep['output_path']} · elevación {rep['elevation_min']}..{rep['elevation_max']} m · {rep['seconds']} s")
    job.emit("out", f"Calidad (validación cruzada): RMSE {qc['rmse_m']} m · P95 {qc['p95_m']} m · picos eliminados {qc['spikes_removed']:,} · "
                    f"huecos rellenados {qc['filled_pct']}% · suavizado {qc['smooth_sigma_cells']} celdas")
    cons = qc.get("consensus")
    if cons:
        job.emit("out", f"Consenso entre métodos (SMRF y CSF): coinciden {cons['agree_pct']}% de las celdas · discrepan {cons['disagree_pct']}% "
                        f"(fuerte {cons['disagree_big_pct']}%) · mapa: {cons['map']}")
    if qc["tiles_to_review"]:
        job.emit("warn", f"Revisar teselas {qc['tiles_to_review']}: error muy superior a la mediana (poco suelo o vegetación densa)")
    job.emit("out", "[autodtm] " + json.dumps({"qc": qc, "params": rep["params"], "output_path": rep["output_path"]}, default=float))
    await _rescan_after(job, rep["output_path"])


async def h_lidar_chm(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _canopy_height_impl

    input_path = _lidar_path(p)
    resolution = float(p.get("resolution") or 1.0)
    threshold = float(p.get("vegetation_threshold") or 2.0)
    output_path = (p.get("output_path") or "").strip()
    if not output_path:
        output_path = (lidar_stage.stage_path(input_path, "_chm", ".tif") if _lidar_stage_on(p)
                       else str(Path(input_path).with_suffix("")) + "_chm.tif")
    # Si «Procesar» ya generó el MDT y el DSM de esta nube, el CHM es su diferencia (no se vuelve a leer la nube)
    from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _chm_from_rasters_impl

    def _sib(suffix: str) -> str:
        return (lidar_stage.stage_path(input_path, suffix, ".tif") if _lidar_stage_on(p)
                else str(Path(input_path).with_suffix("")) + suffix + ".tif")

    dsm_p = _sib("_dsm")
    mdt_p = next((c for c in (_sib("_dtm"), _sib("_mdt")) if Path(c).is_file()), _sib("_dtm"))   # MDT del botón o del flujo por zonas
    rep = None
    if Path(mdt_p).is_file() and Path(dsm_p).is_file():
        job.emit("sys", "Generando CHM = DSM − MDT con los rasters ya generados (paso Productos)")
        rep = await asyncio.to_thread(_chm_from_rasters_impl, dsm_p, mdt_p, output_path, 120.0, threshold)
        if "error" in rep:
            job.emit("warn", f"{rep['error']} Se calcula desde la nube.")
            rep = None
    if rep is None and _lidar_flag(p.get("tiled")):
        from atlasgeo_ai.builtin_mcps.lidar.raster.tiles import _generate_dem_tiled_impl

        tile_m = float(p.get("tile_size") or 500)
        job.emit("sys", f"CHM por TESELAS ({tile_m:g} m): se generan primero el DSM y el MDT por teselas (pueden aparecer diferencias mínimas en los bordes)")
        progress = _lidar_progress(job)
        for surf, outp in (("dsm", dsm_p), ("dtm", mdt_p)):
            r = await asyncio.to_thread(_generate_dem_tiled_impl, input_path, outp, resolution, surf, None, tile_m, progress,
                                       str(p.get("clean") if p.get("clean") is not None else "1").strip().lower() not in ("0", "false", "no", "off"),
                                       float(p.get("clean_slope") or 8.0))
            if "error" in r:
                raise SystemExit(r["error"])
        rep = await asyncio.to_thread(_chm_from_rasters_impl, dsm_p, mdt_p, output_path, 120.0, threshold)
        if "error" in rep:
            raise SystemExit(rep["error"])
    if rep is None:
        job.emit("sys", f"Generando CHM (resolución {resolution}m) desde {input_path}"
                        + " (sin MDT/DSM previos: genera antes el MDT y el DSM para reutilizarlos)")
        rep = await asyncio.to_thread(_canopy_height_impl, input_path, output_path, resolution, 120.0, threshold)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"CHM -> {rep['output_path']} · altura máx {rep['height_max']} m · media {rep['height_mean']} m")
    job.emit("out", f"  cobertura vegetal (>= {rep['vegetation_threshold_m']} m): {rep['vegetation_cover_pct']}%")
    await _rescan_after(job, rep["output_path"])


async def h_lidar_clip_points(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.builtin_mcps.lidar.points.edit import _clip_points_impl

    input_path = _lidar_path(p)
    try:
        bbox = [float(v) for v in str(p.get("bbox") or "").replace(";", ",").split(",") if v.strip()]
    except ValueError:
        raise SystemExit("bbox inválido: usa minx,miny,maxx,maxy (números)") from None
    output_path = (p.get("output_path") or "").strip() or _lidar_output_path(input_path, "_clip")
    job.emit("sys", f"Recortando {input_path} con bbox {bbox}")
    rep = await asyncio.to_thread(_clip_points_impl, input_path, output_path, bbox)
    if "error" in rep:
        raise SystemExit(rep["error"])
    job.emit("ok", f"Conservados {rep['kept_points']}/{rep['total_points']} puntos ({rep['kept_pct']}%) -> {rep['output_path']}")
    await _rescan_after(job, rep["output_path"])
