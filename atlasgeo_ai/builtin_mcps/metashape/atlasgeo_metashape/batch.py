"""Batch Process de Metashape (`.xml` guardado desde Workflow > Batch Process): validar y ejecutar fase por fase.

Lo importa el servidor (validacion estatica, sin Metashape) y el runtime (ejecucion con `Metashape.Tasks`). Los pasos
compuestos del GUI se traducen a tareas de la API (p. ej. AlignPhotos = MatchPhotos + AlignCameras) y los parametros
del `.xml` se aplican TAL CUAL (convertidos al tipo de cada parametro de la tarea); los que una tarea no conoce se
informan (no se inventan).
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, Iterable, List, Set, Tuple

# Deriva maxima de la focal autocalibrada respecto del EXIF antes de dar el bloque por degenerado (una camara real
# se autocalibra a pocos % del EXIF; un vuelo nadir sin GCP puede llevarla a una fraccion y aplastar el DEM).
DERIVA_FOCAL_MAX_PCT = 25.0

# paso del GUI -> (necesita, produce). "superficie" = dem o malla; "raster" = dem u ortomosaico.
RULES: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "AddPhotos": ((), ("fotos",)),
    "AlignPhotos": (("fotos",), ("alineado",)),
    "MatchPhotos": (("fotos",), ("emparejado",)),
    "AlignCameras": (("fotos",), ("alineado",)),
    "OptimizeCameras": (("alineado",), ()),
    "CalibrateReflectance": (("fotos",), ()),
    "DetectMarkers": (("fotos",), ()),
    "ImportReference": ((), ()),
    "BuildDepthMaps": (("alineado",), ("profundidad",)),
    "BuildPointCloud": (("alineado",), ("profundidad", "nube")),
    "BuildDenseCloud": (("alineado",), ("profundidad", "nube")),
    "ClassifyGroundPoints": (("nube",), ()),
    "FilterPointCloud": (("nube",), ()),
    "BuildModel": (("alineado",), ("profundidad", "malla")),
    "BuildUV": (("malla",), ("uv",)),
    "BuildTexture": (("malla",), ("uv", "textura")),
    "BuildTiledModel": (("alineado",), ("teselas",)),
    "BuildDem": (("nube",), ("dem",)),
    "BuildOrthomosaic": (("superficie",), ("orto",)),
    "BuildContours": (("dem",), ()),
    "BuildPanorama": (("alineado",), ()),
    "ExportRaster": (("raster",), ()),
    "ExportPointCloud": (("nube",), ()),
    "ExportModel": (("malla",), ()),
    "ExportTiledModel": (("teselas",), ()),
    "ExportReport": (("alineado",), ()),
    "ExportReference": ((), ()),
    "SaveProject": ((), ()),
}
WARNINGS = {
    "BuildPanorama": "BuildPanorama es para fotos esfericas o tomadas desde un punto (estacion): en un vuelo de mapeo "
                     "no aporta y suele fallar.",
}
_NEED_TEXT = {"superficie": "un DEM o una malla (BuildDem o BuildModel antes)",
              "raster": "un DEM u ortomosaico", "fotos": "fotos (AddPhotos)", "alineado": "camaras alineadas",
              "nube": "una nube densa (BuildPointCloud antes)", "malla": "una malla (BuildModel antes)",
              "dem": "un DEM (BuildDem antes)", "teselas": "un modelo en teselas"}


def _has(state: Set[str], need: str) -> bool:
    if need == "superficie":
        return bool({"dem", "malla"} & state)
    if need == "raster":
        return bool({"dem", "orto"} & state)
    if need == "alineado" and "emparejado" in state:
        return False
    return need in state


def validate(pasos: List[Dict[str, Any]], estado: Iterable[str] = ("fotos",)) -> Dict[str, Any]:
    """Recorre los pasos simulando lo que existe en el proyecto. `estado` = productos que ya tiene el proyecto."""
    state = set(estado)
    out: List[Dict[str, Any]] = []
    for i, step in enumerate(pasos):
        name = step.get("paso", "")
        msgs: List[str] = []
        level = "ok"
        rule = RULES.get(name)
        if rule is None:
            level, rule = "aviso", ((), ())
            msgs.append(f"{name}: paso sin reglas en AtlasGeo; se ejecutara como Metashape.Tasks.{name} si existe.")
        for need in rule[0]:
            if not _has(state, need):
                level = "error"
                msgs.append(f"necesita {_NEED_TEXT.get(need, need)} y ningun paso anterior lo genera.")
        if name in WARNINGS:
            level = "aviso" if level == "ok" else level
            msgs.append(WARNINGS[name])
        state |= set(rule[1])
        if name == "AlignCameras":
            state.discard("emparejado")
        out.append({"n": i + 1, "paso": name, "estado": level, "mensajes": msgs})
    errors = [s for s in out if s["estado"] == "error"]
    return {"valido": not errors, "errores": len(errors), "avisos": sum(1 for s in out if s["estado"] == "aviso"),
            "pasos": out}


def project_state(chunk_info: Dict[str, Any]) -> Set[str]:
    """Productos ya presentes en un chunk (resumen de project_info) como estado inicial de la validacion."""
    prods = chunk_info.get("products") or {}
    state: Set[str] = set()
    if chunk_info.get("cameras"):
        state.add("fotos")
    if chunk_info.get("aligned"):
        state.add("alineado")
    for key, token in (("point_cloud", "nube"), ("model", "malla"), ("tiled_model", "teselas"),
                       ("elevation", "dem"), ("orthomosaic", "orto")):
        if prods.get(key):
            state.add(token)
    return state


# ---- ejecucion (dentro de Metashape) ---------------------------------------------------------------------------
def _value(raw: Any) -> Any:
    """Valor del .xml (texto) a bool/int/float; el resto queda como texto (rutas, nombres)."""
    if not isinstance(raw, str):
        return raw
    low = raw.strip().lower()
    if low in ("true", "false"):
        return low == "true"
    for cast in (int, float):
        try:
            return cast(raw)
        except ValueError:
            continue
    return raw


def _projection(M: Any, spec: Dict[str, Any]) -> Any:
    """<projection> del .xml (crs en WKT, surface 0 = plana / 1 = cilindrica, radius) -> OrthoProjection.
    (`task.decode` con este dict anidado cierra Metashape: se arma a mano.)"""
    proj = M.OrthoProjection()
    if spec.get("crs"):
        proj.crs = M.CoordinateSystem(str(spec["crs"]))
    if _value(spec.get("surface", 0)) == 1 and hasattr(M.OrthoProjection, "Cylindrical"):
        proj.type = M.OrthoProjection.Cylindrical
        if spec.get("radius") is not None:
            proj.radius = float(_value(spec["radius"]))
    return proj


def _convert(M: Any, current: Any, raw: Any, key: str) -> Any:
    """Valor del .xml al TIPO del valor actual de la tarea. `task.decode` ignora los enums dados como numero
    (surface_data=4 quedaba en ModelData sin avisar): por eso se convierte y se asigna con setattr."""
    if key == "projection" and isinstance(raw, dict):
        return _projection(M, raw)
    value = _value(raw)
    if isinstance(current, bool):
        return bool(value)
    if isinstance(current, (int, float)) and not isinstance(value, str):
        return type(current)(value)
    if type(current).__module__ == "Metashape" and isinstance(value, int):   # enum de Metashape por numero
        return type(current)(value)
    return value


def _make_task(M: Any, name: str, params: Dict[str, Any]) -> Tuple[Any, Set[str]]:
    """Tarea de la API configurada con los parametros que conoce; devuelve tambien cuales uso."""
    if not hasattr(M.Tasks, name):
        raise RuntimeError(f"Metashape.Tasks no tiene '{name}' en esta version.")
    task = getattr(M.Tasks, name)()
    used: Set[str] = set()
    for key, raw in params.items():
        if not hasattr(task, key) or key.startswith("_"):
            continue
        if isinstance(getattr(task, key), (list, tuple)) and not isinstance(raw, list):
            continue        # listas (cameras, classes...): el .xml las da como texto; se informan como no usadas
        try:
            setattr(task, key, _convert(M, getattr(task, key), raw, key))
            used.add(key)
        except (TypeError, ValueError, AttributeError) as exc:
            raise RuntimeError(f"{name}: no se pudo aplicar el parametro {key}={raw!r} ({exc}).") from exc
    return task, used


def _chunk_projection(M: Any, chunk: Any) -> Any:
    if chunk.crs is None:
        return None
    if hasattr(M, "OrthoProjection"):
        proj = M.OrthoProjection()
        proj.crs = chunk.crs
        return proj
    return chunk.crs


def expand(M: Any, chunk: Any, name: str, params: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """Paso del GUI -> tareas de la API, con lo que el GUI hace implicitamente (mapas de profundidad, UV...)."""
    p = dict(params)
    if name == "AlignPhotos":
        return [("MatchPhotos", p), ("AlignCameras", p)]
    if name in ("BuildPointCloud", "BuildDenseCloud"):
        reuse = _value(p.get("reuse_depth", "false")) is True and getattr(chunk, "depth_maps", None) is not None
        api = "BuildPointCloud" if hasattr(M.Tasks, "BuildPointCloud") else "BuildDenseCloud"
        return ([] if reuse else [("BuildDepthMaps", p)]) + [(api, p)]
    if name == "BuildModel":
        reuse = _value(p.get("reuse_depth", "false")) is True and getattr(chunk, "depth_maps", None) is not None
        return ([] if reuse or getattr(chunk, "depth_maps", None) is not None else [("BuildDepthMaps", p)]) + \
            [("BuildModel", p)]
    if name == "BuildTexture":
        return [("BuildUV", p), ("BuildTexture", p)]
    if name == "BuildOrthomosaic" and "surface_data" not in p:
        # Como el GUI: sobre el DEM si existe, si no sobre la malla.
        p["surface_data"] = M.ElevationData if getattr(chunk, "elevation", None) is not None else M.ModelData
    return [(name, p)]


def _apply(M: Any, ctx: Any, chunks: List[Any], name: str, params: Dict[str, Any], cb: Callable) -> List[str]:
    """Aplica el paso a cada chunk (o una vez al documento si la tarea es de documento). Devuelve los parametros
    del .xml que NINGUNA tarea del paso uso (se informan, no se inventan)."""
    used: Set[str] = set()
    doc_done: Set[str] = set()
    for chunk in chunks:
        for api_name, api_params in expand(M, chunk, name, params):
            task, known = _make_task(M, api_name, api_params)
            used |= known
            if api_name in ("BuildDem", "BuildOrthomosaic") and "projection" not in params:
                proj = _chunk_projection(M, chunk)
                if proj is not None:
                    task.projection = proj
            if "DocumentTarget" in str(getattr(task, "target", "")):
                if api_name not in doc_done:
                    task.apply(ctx.doc, progress=cb)
                    doc_done.add(api_name)
                continue
            task.apply(chunk, progress=cb)
    return sorted(set(params) - used)


def _targets(ctx: Any, target: str) -> List[Any]:
    chunks = [c for c in ctx.doc.chunks if getattr(c, "enabled", True)]
    if target in ("", "all"):
        return chunks
    if target == "selected":
        return [c for c in chunks if getattr(c, "selected", False)] or [ctx.chunk()]
    return [ctx.chunk()]


def focal_drift(sensors: Iterable[Any]) -> List[Dict[str, Any]]:
    """Focal ajustada vs la del EXIF (focal mm / pixel mm) por sensor. Sin EXIF o sin calibrar no se informa."""
    out = []
    for s in sensors:
        focal, pixel = getattr(s, "focal_length", None), getattr(s, "pixel_width", None)
        f = getattr(getattr(s, "calibration", None), "f", None)
        if not (focal and pixel and f):
            continue
        exif = float(focal) / float(pixel)
        out.append({"sensor": s.label, "f_exif_px": round(exif, 1), "f_px": round(float(f), 1),
                    "deriva_pct": round(100.0 * (float(f) - exif) / exif, 1),
                    "fija": bool(getattr(s, "fixed_calibration", False))})
    return out


def focal_collapse(sensors: Iterable[Any]) -> List[Dict[str, Any]]:
    """Sensores autocalibrados cuya focal se alejo del EXIF mas de DERIVA_FOCAL_MAX_PCT (bloque degenerado)."""
    return [d for d in focal_drift(sensors) if not d["fija"] and abs(d["deriva_pct"]) > DERIVA_FOCAL_MAX_PCT]


def _collapse_error(chunk: Any, malos: List[Dict[str, Any]]) -> str:
    d = malos[0]
    return (f"AlignPhotos ({chunk.label}): la autocalibracion llevo la focal de {d['f_exif_px']} px (EXIF) a "
            f"{d['f_px']} px ({d['deriva_pct']:+.0f} %): el bloque es degenerado (tipico de vuelos solo nadir sin "
            "GCP) y el DEM saldria aplastado aunque el RMSE de camaras sea 0. No se guardo este paso. Retoma con "
            "calibracion_fija=true (fija la calibracion del EXIF) o agrega GCP/fotos oblicuas.")


def _prepare_align(M: Any, chunks: List[Any], params: Dict[str, Any]) -> Dict[str, Any]:
    """calibracion_fija: fija la calibracion del EXIF antes de alinear y, si ya estaba alineado, realinea."""
    from .ops_stages import fix_calibration

    realinear = False
    for chunk in chunks:
        realinear |= any(getattr(c, "transform", None) is not None for c in chunk.cameras)
        fix_calibration(M, chunk)
    return {**params, "reset_alignment": True} if realinear else params


def run(ctx: Any, pasos: List[Dict[str, Any]], desde: int = 1, guarda: bool = True,
        calibracion_fija: bool = False) -> List[Dict[str, Any]]:
    """Ejecuta los pasos desde `desde` (1 = el primero). Guarda el proyecto tras cada paso para poder retomar.
    Si un paso falla, deja `paso_fallido` (1-based) en el progreso y relanza el error. Tras AlignPhotos se
    comprueba que la autocalibracion no haya hecho derivar la focal (bloque degenerado): si paso, el paso falla."""
    M = ctx.M
    total = len(pasos)
    estado = [{"n": i + 1, "paso": s["paso"], "estado": "pendiente" if i + 1 >= desde else "omitido"}
              for i, s in enumerate(pasos)]
    ctx.update(force=True, pasos=estado)
    for i in range(max(0, desde - 1), total):
        step = pasos[i]
        name = step["paso"]
        lo, hi = 100.0 * i / total, 100.0 * (i + 1) / total
        ctx.stage(f"{i + 1}/{total} {name}", lo)
        estado[i]["estado"] = "en_curso"
        estado[i]["inicio"] = time.time()
        ctx.update(force=True, pasos=estado)
        try:
            chunks = _targets(ctx, step.get("target", "all"))
            params = step.get("params") or {}
            if name == "AlignPhotos" and calibracion_fija:
                params = _prepare_align(M, chunks, params)
            ignored = _apply(M, ctx, chunks, name, params, ctx.callback(name, lo, hi))
            if name == "AlignPhotos":
                for chunk in chunks:
                    malos = focal_collapse(chunk.sensors)
                    if malos:
                        estado[i]["calibracion"] = malos
                        raise RuntimeError(_collapse_error(chunk, malos))
        except BaseException:
            estado[i]["estado"] = "error"
            ctx.data["paso_fallido"] = i + 1
            ctx.update(force=True, pasos=estado)
            raise
        estado[i].update(estado="hecho", segundos=round(time.time() - estado[i]["inicio"], 1))
        if ignored:
            estado[i]["parametros_ignorados"] = ignored
        if guarda:
            ctx.save()
        ctx.update(force=True, pasos=estado)
    return estado


def write_summary(path: str, data: Dict[str, Any]) -> None:
    """reporte_atlasgeo.json + .md junto al proyecto (resumen legible para el usuario y el LLM)."""
    base = os.path.splitext(path)[0]
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, default=str)
    q = data.get("calidad") or {}
    lines = [f"# Reporte AtlasGeo · {data.get('workflow')}", "",
             f"- Proyecto: `{data.get('proyecto')}`", f"- Inicio: {data.get('inicio')} · fin: {data.get('fin')}",
             f"- Duracion: {data.get('duracion_min')} min", "", "## Pasos", ""]
    for s in data.get("pasos", []):
        extra = f" · {s.get('segundos')} s" if s.get("segundos") is not None else ""
        lines.append(f"{s['n']}. {s['paso']}: {s['estado']}{extra}")
    lines += ["", "## Calidad", "",
              f"- Camaras alineadas: {q.get('aligned')}/{q.get('cameras')} ({q.get('aligned_pct')} %)",
              f"- Error de reproyeccion medio (px): {(q.get('reprojection_error_px') or {}).get('mean')}",
              f"- RMSE puntos de control (m): {(q.get('control_points') or {}).get('rmse_total_m')}",
              f"- RMSE puntos de chequeo (m): {(q.get('check_points') or {}).get('rmse_total_m')}",
              f"- Resolucion DEM / ortomosaico (m): {q.get('dem_resolution_m')} / {q.get('orthomosaic_resolution_m')}"]
    if data.get("reporte_metashape"):
        lines += ["", f"Reporte de Metashape: `{data['reporte_metashape']}`"]
    with open(base + ".md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def summary_paths(project: str) -> Dict[str, str]:
    stem = os.path.splitext(project)[0]
    return {"json": stem + "_reporte_atlasgeo.json", "md": stem + "_reporte_atlasgeo.md",
            "pdf": stem + "_reporte_metashape.pdf"}
