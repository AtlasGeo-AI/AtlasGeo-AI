"""Etapas del pipeline fotogrametrico (una a una con `run_stage`, o todas con `pipeline`).

Cada etapa acepta `options`: argumentos extra para la llamada de Metashape (p. ej. {"keypoint_limit": 60000},
{"filter_mode": "AggressiveFiltering"}); los enums van por nombre. Compatible con la API 1.x (buildDenseCloud)
y 2.x (buildPointCloud) por deteccion.
"""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, List, Tuple

from .calibration import fix_calibration
from .context import Context, OpError
from .crs import is_projected, plan_crs, set_chunk_crs, wkt
from .dispatch import op
from .helpers import call_api, export_target, user_options
from .ops_multispectral import calibrate
from .ops_project import projection_count

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".dng")
MATCH_DOWNSCALE = {"low": 4, "medium": 2, "high": 1, "ultra": 1}
DEPTH_DOWNSCALE = {"low": 8, "medium": 4, "high": 2, "ultra": 1}
MIN_ALIGNED = 3
EXPORTS = ("dem", "orthomosaic", "point_cloud", "model", "tiled_model", "report", "reference")
_BAND_SUFFIX = re.compile(r"_\d+$")


def _pick(M: Any, *names: str) -> Any:
    for n in names:
        if hasattr(M, n):
            return getattr(M, n)
    raise OpError(f"Esta version de Metashape no expone ninguno de {names}.")


def _quality(p: Dict[str, Any]) -> str:
    q = p.get("quality", "medium")
    if q not in MATCH_DOWNSCALE:
        raise OpError(f"quality debe ser una de {list(MATCH_DOWNSCALE)}.")
    return q


def list_images(photos_dir: str) -> List[str]:
    if not os.path.isdir(photos_dir):
        raise OpError(f"No existe la carpeta de fotos {photos_dir}.")
    return sorted(os.path.join(photos_dir, f) for f in os.listdir(photos_dir)
                  if f.lower().endswith(IMAGE_EXTS) and os.path.isfile(os.path.join(photos_dir, f)))


def multispectral_groups(photos: List[str]) -> Tuple[List[str], List[int]]:
    """Agrupa las bandas de cada captura (IMG_0001_1.tif ... IMG_0001_5.tif) para MultiplaneLayout."""
    groups: Dict[str, List[str]] = {}
    for path in photos:
        key = _BAND_SUFFIX.sub("", os.path.splitext(os.path.basename(path))[0])
        groups.setdefault(key, []).append(path)
    sizes = {len(v) for v in groups.values()}
    if len(sizes) != 1 or sizes == {1}:
        raise OpError("No se reconocen capturas multibanda (nombres tipo IMG_0001_1.tif ... IMG_0001_5.tif con el "
                      f"mismo numero de bandas): tamanos de grupo {sorted(sizes)}.")
    files: List[str] = []
    for key in sorted(groups):
        files += sorted(groups[key])
    return files, [len(groups[k]) for k in sorted(groups)]


def _aligned(ch: Any) -> int:
    return sum(1 for c in ch.cameras if c.transform is not None)


# ---- etapas ------------------------------------------------------------------------------------------------
def st_add_photos(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    photos = list(p.get("photos") or []) or list_images(p.get("photos_dir") or "")
    if len(photos) < MIN_ALIGNED:
        raise OpError(f"Se necesitan al menos {MIN_ALIGNED} fotos con solape (hay {len(photos)}).")
    defaults: Dict[str, Any] = {"filenames": photos}
    if p.get("multispectral"):
        files, groups = multispectral_groups(photos)
        defaults = {"filenames": files, "filegroups": groups, "layout": ctx.M.MultiplaneLayout}
    previo = ch.crs if is_projected(ch.crs) else None
    call_api(ch.addPhotos, defaults, user_options(ctx, p), cb)
    out: Dict[str, Any] = {"photos": len(photos), "cameras": len(list(ch.cameras))}
    utm = p.get("crs_epsg") or p.get("crs_workspace")
    if previo is not None and not (p.get("crs_epsg") or p.get("geoide")):
        # Metashape reemplaza el CRS del chunk por el del EXIF: se restaura el que tenia (p. ej. uno compuesto
        # configurado a mano), que manda sobre la zona UTM del workspace.
        if not is_projected(ch.crs):
            set_chunk_crs(ctx.M, ch, previo)
            out["crs_restaurado"] = True
    elif utm:
        plan = plan_crs(wkt(ch.crs), int(utm), p.get("geoide"), p.get("altura_fotos") or "auto")
        origen = ctx.M.CoordinateSystem(plan["origen"]) if plan["origen"] else None
        set_chunk_crs(ctx.M, ch, ctx.M.CoordinateSystem(plan["destino"]), origen)
        if plan["aviso"]:
            out["aviso_altura"] = plan["aviso"]
    elif p.get("geoide"):
        raise OpError("Para aplicar un geoide hace falta la zona UTM: indica crs_epsg o registra la del workspace.")
    out["crs"] = getattr(ch.crs, "name", None) or str(ch.crs)
    if not is_projected(ch.crs):
        out["aviso_crs"] = ("El chunk quedo en un CRS geografico o local: el DEM y el ortomosaico saldrian en grados. "
                            "Indica crs_epsg (UTM de la zona) o registra la zona UTM del workspace.")
    return out


def st_align(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    q = _quality(p)
    opts = user_options(ctx, p)
    match_keys = ("keypoint_limit", "tiepoint_limit", "generic_preselection", "reference_preselection",
                  "guided_matching", "filter_mask", "reset_matches", "downscale")
    match_opts = {k: v for k, v in opts.items() if k in match_keys}
    align_opts = {k: v for k, v in opts.items() if k not in match_keys}
    fixed = fix_calibration(ctx.M, ch) if p.get("calibracion_fija") else []
    align_defaults = {"reset_alignment": True} if fixed and _aligned(ch) else {}   # realinear con la calibracion fija
    call_api(ch.matchPhotos, {"downscale": MATCH_DOWNSCALE[q], "generic_preselection": True,
                           "reference_preselection": True}, match_opts, cb)
    call_api(ch.alignCameras, align_defaults, align_opts, cb)
    aligned = _aligned(ch)
    total = len(list(ch.cameras))
    if aligned < MIN_ALIGNED:
        raise OpError(f"solo {aligned} cámaras alineadas de {total}: revisa el solape entre fotos")
    out = {"aligned": aligned, "cameras": total, "tie_points": len(ch.tie_points.points)
           if getattr(ch, "tie_points", None) is not None else None}
    if fixed:
        out["calibracion_fija"] = fixed
    return out


def st_optimize(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    call_api(ch.optimizeCameras, {}, user_options(ctx, p), cb)
    out: Dict[str, Any] = {"optimized": True}
    sin_ubicar = [m.label for m in ch.markers if m.reference.enabled and projection_count(m) == 0]
    if sin_ubicar:
        out["aviso"] = (f"GCP sin ubicar en ninguna foto: {sin_ubicar}. No entraron al ajuste: ubicalos en las fotos "
                        "y vuelve a optimizar.")
    return out


def st_depth_maps(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    call_api(ch.buildDepthMaps, {"downscale": DEPTH_DOWNSCALE[_quality(p)], "filter_mode": ctx.M.MildFiltering},
          user_options(ctx, p), cb)
    return {"depth_maps": True}


def cloud_source(M: Any) -> Any:
    return _pick(M, "PointCloudData", "DenseCloudData")


def _cloud(ch: Any) -> Any:
    return getattr(ch, "point_cloud", None) or getattr(ch, "dense_cloud", None)


def _half(cb: Callable, offset: float) -> Callable[[float], None]:
    """Callback que ocupa media etapa (0-50 o 50-100) para dos llamadas seguidas de Metashape."""
    def _cb(pct: float) -> None:
        cb(offset + float(pct) / 2)
    return _cb


def st_point_cloud(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    build_cb = cb
    if getattr(ch, "depth_maps", None) is None:   # mapas de profundidad = primera mitad del avance de la etapa
        st_depth_maps(ctx, ch, {"quality": p.get("quality", "medium")}, _half(cb, 0))
        build_cb = _half(cb, 50)
    build = getattr(ch, "buildPointCloud", None) or ch.buildDenseCloud
    call_api(build, {}, user_options(ctx, p), build_cb)
    cloud = _cloud(ch)
    return {"point_count": getattr(cloud, "point_count", None)}


def st_mesh(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    M = ctx.M
    source = M.DepthMapsData if getattr(ch, "depth_maps", None) is not None else cloud_source(M)
    call_api(ch.buildModel, {"source_data": source}, user_options(ctx, p), cb)
    return {"model": True}


def st_texture(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    if getattr(ch, "model", None) is None:
        raise OpError("No hay modelo 3D: ejecuta la etapa 'mesh' antes de 'texture'.")
    opts = user_options(ctx, p)
    call_api(ch.buildUV, {}, opts.pop("uv", {}) or {}, cb)
    call_api(ch.buildTexture, {}, opts, cb)
    return {"texture": True}


def st_tiled_model(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    call_api(ch.buildTiledModel, {}, user_options(ctx, p), cb)
    return {"tiled_model": True}


def chunk_projection(M: Any, ch: Any) -> Dict[str, Any]:
    """`projection` en el CRS del chunk. Sin ella Metashape construye DEM y ortomosaico en WGS84 geografico
    (grados) aunque el chunk este en UTM. API 2.x: OrthoProjection; 1.x: el CoordinateSystem directo."""
    if ch.crs is None:
        return {}
    if hasattr(M, "OrthoProjection"):
        proj = M.OrthoProjection()
        proj.crs = ch.crs
        return {"projection": proj}
    return {"projection": ch.crs}


def st_dem(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    M = ctx.M
    source = cloud_source(M) if _cloud(ch) is not None else M.TiePointsData
    call_api(ch.buildDem, {"source_data": source, **chunk_projection(M, ch)}, user_options(ctx, p), cb)
    return {"source": "point_cloud" if _cloud(ch) is not None else "tie_points"}


def st_orthomosaic(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    M = ctx.M
    if getattr(ch, "elevation", None) is not None:
        surface = M.ElevationData
    elif getattr(ch, "model", None) is not None:
        surface = M.ModelData
    else:
        raise OpError("No hay superficie para ortorrectificar: ejecuta 'dem' (o 'mesh') antes de 'orthomosaic'.")
    call_api(ch.buildOrthomosaic, {"surface_data": surface, **chunk_projection(M, ch)}, user_options(ctx, p), cb)
    return {"surface": "dem" if surface is M.ElevationData else "model"}


def st_classify_ground(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    cloud = _cloud(ch)
    if cloud is None:
        raise OpError("No hay nube densa: ejecuta 'point_cloud' antes de clasificar el suelo.")
    call_api(cloud.classifyGroundPoints, {}, user_options(ctx, p), cb)
    return {"classified": True}


def st_export(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    M = ctx.M
    product = p.get("product")
    if product not in EXPORTS:
        raise OpError(f"product debe ser uno de {list(EXPORTS)}.")
    needs = {"dem": "elevation", "orthomosaic": "orthomosaic", "model": "model", "tiled_model": "tiled_model"}
    if product in needs and getattr(ch, needs[product], None) is None:
        raise OpError(f"El chunk '{ch.label}' no tiene {product}: generalo antes de exportar.")
    if product == "point_cloud" and _cloud(ch) is None:
        raise OpError(f"El chunk '{ch.label}' no tiene nube densa: generala antes de exportar.")
    path = export_target(p)
    opts = user_options(ctx, p)
    if product in ("dem", "orthomosaic"):
        src = M.ElevationData if product == "dem" else M.OrthomosaicData
        call_api(ch.exportRaster, {"path": path, "source_data": src, **chunk_projection(M, ch)}, opts, cb)
    elif product == "point_cloud":
        exporter = getattr(ch, "exportPointCloud", None) or ch.exportPoints
        call_api(exporter, {"path": path, "source_data": cloud_source(M)}, opts, cb)
    elif product == "model":
        call_api(ch.exportModel, {"path": path}, opts, cb)
    elif product == "tiled_model":
        call_api(ch.exportTiledModel, {"path": path}, opts, cb)
    elif product == "report":
        call_api(ch.exportReport, {"path": path}, opts, cb)
    else:
        call_api(ch.exportReference, {"path": path, "format": M.ReferenceFormatCSV}, opts, cb)
    return {"product": product, "path": path}


STAGES: Dict[str, Callable] = {
    "add_photos": st_add_photos, "align": st_align, "optimize": st_optimize, "depth_maps": st_depth_maps,
    "point_cloud": st_point_cloud, "mesh": st_mesh, "texture": st_texture, "tiled_model": st_tiled_model,
    "dem": st_dem, "orthomosaic": st_orthomosaic, "classify_ground": st_classify_ground, "export": st_export,
}


@op("run_stage", writes=True)
def run_stage(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    stage = p.get("stage")
    if stage not in STAGES:
        raise OpError(f"stage debe ser una de {list(STAGES)}.")
    if not getattr(ctx.doc, "path", ""):
        raise OpError("Indica el proyecto (.psx): las etapas trabajan sobre un proyecto guardado.")
    ch = ctx.chunk()
    ctx.stage(stage, 0.0)
    info = STAGES[stage](ctx, ch, p, ctx.callback(stage, 0.0, 100.0))
    ctx.save()
    return {"stage": stage, "chunk": ch.label, **info}


# ---- pipeline completo -------------------------------------------------------------------------------------
PIPELINE_PRODUCTS = ("dem", "orthomosaic", "point_cloud", "report")
EXPORT_NAMES = {"dem": "{}_dem.tif", "orthomosaic": "{}_ortomosaico.tif", "point_cloud": "{}_nube.las",
                 "report": "{}_reporte.pdf"}


@op("pipeline", writes=True, opens=True)
def pipeline(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Fotos -> proyecto nuevo con DEM, ortomosaico, nube y reporte (multiespectral opcional)."""
    out = p["output_dir"]
    name = p.get("name", "proyecto")
    products = [x for x in (p.get("products") or PIPELINE_PRODUCTS) if x in PIPELINE_PRODUCTS]
    os.makedirs(out, exist_ok=True)
    project_path = os.path.join(out, f"{name}.psx")
    if ctx.live and getattr(ctx.doc, "modified", False):
        raise OpError("Tu proyecto abierto tiene cambios sin guardar: guardalo en Metashape y repite.")
    if ctx.live:
        ctx.doc.clear()
    ctx.doc.save(project_path)
    ch = ctx.doc.addChunk()
    q = {"quality": p.get("quality", "medium")}
    steps: List[Tuple[str, Callable, Dict[str, Any]]] = [
        ("Añadir fotos", st_add_photos, {"photos_dir": p["photos_dir"], "crs_epsg": p.get("crs_epsg"),
                                         "crs_workspace": p.get("crs_workspace"), "geoide": p.get("geoide"),
                                         "altura_fotos": p.get("altura_fotos"),
                                         "multispectral": p.get("multispectral")}),
    ]
    if p.get("multispectral"):
        steps.append(("Calibrar reflectancia", calibrate,
                      {"use_panels": True, "use_sun_sensor": bool(p.get("use_sun_sensor"))}))
    steps += [("Alinear cámaras", st_align, {**q, "calibracion_fija": bool(p.get("calibracion_fija"))}),
              ("Nube densa", st_point_cloud, q),
              ("DEM", st_dem, {}), ("Ortomosaico", st_orthomosaic, {})]
    n = len(steps) + 1
    for i, (label, fn, params) in enumerate(steps):
        lo, hi = 100.0 * i / n, 100.0 * (i + 1) / n
        ctx.stage(label, lo)
        fn(ctx, ch, params, ctx.callback(label, lo, hi))
        ctx.doc.save()
    ctx.stage("Exportar", 100.0 * (n - 1) / n, "exportando productos")
    produced = {"project": project_path}
    for prod in products:
        path = os.path.join(out, EXPORT_NAMES[prod].format(name))
        st_export(ctx, ch, {"product": prod, "path": path, "overwrite": bool(p.get("overwrite"))},
                  ctx.callback("Exportar", 90, 100))
        produced[prod] = path
    ctx.doc.save()
    ctx.finish(produced)
    return produced
