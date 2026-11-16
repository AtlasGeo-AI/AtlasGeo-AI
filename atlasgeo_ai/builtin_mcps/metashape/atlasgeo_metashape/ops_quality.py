"""Puntos de control (GCP) y metricas de calidad del bloque.

Marcadores con referencia activada = puntos de CONTROL (entran al ajuste); desactivada = puntos de CHEQUEO
(independientes: miden la exactitud real). El error se calcula en el CRS del chunk como en el panel Reference.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional

from .calibration import focal_collapse, focal_drift
from .context import Context, OpError
from .dispatch import op
from .helpers import call_api, user_options
from .ops_project import projection_count


@op("import_markers", writes=True)
def import_markers(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Importa GCP desde CSV/TXT (columnas por defecto: etiqueta,x,y,z = 'nxyz')."""
    M = ctx.M
    ch = ctx.chunk()
    path = p.get("path") or ""
    if not os.path.isfile(path):
        raise OpError(f"No existe el archivo de puntos {path}.")
    kwargs: Dict[str, Any] = {
        "path": path, "format": M.ReferenceFormatCSV, "columns": p.get("columns", "nxyz"),
        "delimiter": p.get("delimiter", ","), "skip_rows": int(p.get("skip_rows", 0)),
        "items": M.ReferenceItemsMarkers, "create_markers": True,
    }
    if p.get("crs_epsg"):
        kwargs["crs"] = M.CoordinateSystem(f"EPSG::{int(p['crs_epsg'])}")
    call_api(ch.importReference, kwargs, user_options(ctx, p), ctx.callback("Importar GCP", 0, 100))
    if p.get("accuracy_m") is not None:
        acc = float(p["accuracy_m"])
        ch.marker_location_accuracy = M.Vector([acc, acc, float(p.get("accuracy_z_m", acc))])
    check = set(p.get("check_points") or [])
    for marker in ch.markers:
        if marker.label in check:
            marker.reference.enabled = False
    missing = sorted(check - {m.label for m in ch.markers})
    markers = [{"label": m.label, "role": "control" if m.reference.enabled else "check",
                "projections": projection_count(m)} for m in ch.markers]
    out: Dict[str, Any] = {"chunk": ch.label, "markers": markers}
    if missing:
        out["warning"] = f"No se encontraron como marcadores: {missing}"
    sin_ubicar = [m["label"] for m in markers if not m["projections"]]
    if sin_ubicar:
        out["sin_ubicar"] = sin_ubicar
        out["next_step"] = (
            "DETENTE y pide al usuario que ubique estos puntos en las fotos: en su ventana de Metashape, en 4-6 fotos "
            "por punto, arrastrando la bandera al centro de la diana (queda verde). Es manual porque de ahi sale la "
            "precision. Solo si son dianas codificadas de Agisoft se ubican solas con detect_markers (sus nombres "
            "deben coincidir con los del CSV). Cuando el usuario confirme, optimiza (stage='optimize') y revisa el "
            "RMSE de chequeo con metashape_quality.")
    return out


@op("detect_markers", writes=True)
def detect_markers(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    M = ctx.M
    ch = ctx.chunk()
    target = p.get("target_type", "CircularTarget12bit")
    if not hasattr(M, target):
        raise OpError(f"target_type '{target}' no existe en esta version de Metashape.")
    before = len(list(ch.markers))
    call_api(ch.detectMarkers, {"target_type": getattr(M, target), "tolerance": int(p.get("tolerance", 50))},
             user_options(ctx, p), ctx.callback("Detectar marcadores", 0, 100))
    return {"chunk": ch.label, "detected": len(list(ch.markers)) - before, "markers": len(list(ch.markers))}


# ---- metricas -----------------------------------------------------------------------------------------------
def _rmse(values: List[float]) -> Optional[float]:
    return round(math.sqrt(sum(v * v for v in values) / len(values)), 4) if values else None


def _stats(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {"count": 0}
    vals = sorted(values)
    return {"count": len(vals), "mean": round(sum(vals) / len(vals), 4), "max": round(vals[-1], 4),
            "p95": round(vals[min(len(vals) - 1, int(0.95 * len(vals)))], 4)}


def _tie_filter(ctx: Context, ch: Any, criterion: str) -> Dict[str, Any]:
    """Estadisticas del gradual selection (error de reproyeccion, incertidumbre, # de imagenes...)."""
    try:
        f = ctx.M.TiePoints.Filter()
        f.init(ch, criterion=getattr(ctx.M.TiePoints.Filter, criterion))
        return _stats([float(v) for v in f.values])
    except Exception as exc:  # noqa: BLE001 - API 1.x (PointCloud.Filter) o sin puntos de enlace
        return {"error": str(exc)[:200]}


def _xyz_error(ch: Any, item: Any) -> Optional[List[float]]:
    """Diferencia estimado - referencia en el CRS del chunk (m), o None si falta algo."""
    ref = item.reference.location
    pos = getattr(item, "position", None)
    if pos is None and getattr(item, "center", None) is not None:
        pos = item.center
    if ref is None or pos is None or ch.transform.matrix is None or ch.crs is None:
        return None
    est = ch.crs.project(ch.transform.matrix.mulp(pos))
    return [float(est[i] - ref[i]) for i in range(3)]


def _accuracy(errors: List[List[float]]) -> Dict[str, Any]:
    if not errors:
        return {"count": 0}
    xy = [math.hypot(e[0], e[1]) for e in errors]
    return {"count": len(errors), "rmse_x_m": _rmse([e[0] for e in errors]), "rmse_y_m": _rmse([e[1] for e in errors]),
            "rmse_z_m": _rmse([e[2] for e in errors]), "rmse_xy_m": _rmse(xy),
            "rmse_total_m": _rmse([math.sqrt(e[0] ** 2 + e[1] ** 2 + e[2] ** 2) for e in errors])}


@op("quality")
def quality(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    ch = ctx.chunk()
    cams = list(ch.cameras)
    aligned = sum(1 for c in cams if c.transform is not None)
    control, check, per_marker = [], [], []
    for marker in ch.markers:
        err = _xyz_error(ch, marker)
        if err is None:
            continue
        role = "control" if marker.reference.enabled else "check"
        (control if role == "control" else check).append(err)
        per_marker.append({"label": marker.label, "role": role, "error_xyz_m": [round(v, 4) for v in err],
                           "projections": projection_count(marker)})
    cam_err = [e for e in (_xyz_error(ch, c) for c in cams if c.transform is not None) if e is not None]
    out: Dict[str, Any] = {
        "chunk": ch.label, "cameras": len(cams), "aligned": aligned,
        "aligned_pct": round(100.0 * aligned / len(cams), 1) if cams else None,
        "tie_points": len(ch.tie_points.points) if getattr(ch, "tie_points", None) is not None else 0,
        "reprojection_error_px": _tie_filter(ctx, ch, "ReprojectionError"),
        "reconstruction_uncertainty": _tie_filter(ctx, ch, "ReconstructionUncertainty"),
        "image_count_per_point": _tie_filter(ctx, ch, "ImageCount"),
        "control_points": _accuracy(control), "check_points": _accuracy(check), "markers": per_marker,
        "camera_positions": _accuracy(cam_err),
    }
    for key, attr in (("dem_resolution_m", "elevation"), ("orthomosaic_resolution_m", "orthomosaic")):
        prod = getattr(ch, attr, None)
        out[key] = round(float(prod.resolution), 4) if prod is not None and getattr(prod, "resolution", None) else None
    out["calibracion"] = focal_drift(ch.sensors)
    malos = focal_collapse(ch.sensors)
    if malos:
        d = malos[0]
        out["aviso"] = (f"La focal autocalibrada ({d['f_px']} px) se alejo {d['deriva_pct']:+.0f} % de la del EXIF "
                        f"({d['f_exif_px']} px): bloque degenerado, el DEM sale aplastado aunque el error de camaras "
                        "sea 0. Realinea con calibracion_fija=true o agrega GCP.")
    if not check:
        out["note"] = ("Sin puntos de chequeo: la exactitud real no esta medida (el RMSE de control es optimista). "
                       "Marca algunos GCP como chequeo (check_points en import_markers).")
    return out
