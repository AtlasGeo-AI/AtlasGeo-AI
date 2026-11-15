"""Multiespectral (MicaSense, DJI P4M/M3M, Parrot Sequoia...): reflectancia, bandas e indices.

En las formulas de Metashape las bandas se llaman B1, B2... en el orden de `bands` de los sensores del chunk
(`band_names` devuelve ese orden). Ej. NDVI con NIR=B5 y Red=B3: "(B5-B3)/(B5+B3)".
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List

from .context import Context, OpError
from .dispatch import op
from .ops_stages import call_api, export_target, user_options


def band_names(ch: Any) -> List[str]:
    names: List[str] = []
    for sensor in ch.sensors:
        for band in getattr(sensor, "bands", None) or []:
            if band not in names:
                names.append(band)
    return names


def calibrate(ctx: Context, ch: Any, p: Dict[str, Any], cb: Callable) -> Dict[str, Any]:
    """Ubica paneles de calibracion (QR) y calibra la reflectancia (panel y/o sensor de sol)."""
    use_panels = bool(p.get("use_panels", True))
    use_sun = bool(p.get("use_sun_sensor", False))
    if not (use_panels or use_sun):
        raise OpError("Activa use_panels y/o use_sun_sensor.")
    if use_panels and p.get("locate_panels", True):
        call_api(ch.locateReflectancePanels, {}, {}, cb)
    call_api(ch.calibrateReflectance, {"use_reflectance_panels": use_panels, "use_sun_sensor": use_sun},
          user_options(ctx, p), cb)
    if p.get("normalize_to_float", True):
        for sensor in ch.sensors:
            if hasattr(sensor, "normalize_to_float"):
                sensor.normalize_to_float = True
    return {"calibrated": True, "use_panels": use_panels, "use_sun_sensor": use_sun, "bands": band_names(ch)}


@op("calibrate_reflectance", writes=True)
def calibrate_reflectance(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    ch = ctx.chunk()
    ctx.stage("Calibrar reflectancia", 0.0)
    return {"chunk": ch.label, **calibrate(ctx, ch, p, ctx.callback("Calibrar reflectancia", 0, 100))}


@op("export_index", writes=True)
def export_index(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Exporta el ortomosaico transformado por una formula de bandas (indice) a GeoTIFF de un valor por pixel.

    La transformacion del chunk se restaura al terminar (en tu ventana no cambia lo que estabas viendo)."""
    M = ctx.M
    ch = ctx.chunk()
    if getattr(ch, "orthomosaic", None) is None:
        raise OpError(f"El chunk '{ch.label}' no tiene ortomosaico.")
    formulas = p.get("formula")
    formulas = [formulas] if isinstance(formulas, str) else list(formulas or [])
    if not formulas:
        raise OpError("Falta formula (p. ej. '(B5-B3)/(B5+B3)').")
    path = export_target(p)
    rt = ch.raster_transform
    previous = (list(rt.formula), rt.enabled)
    try:
        rt.formula = formulas
        rt.calibrateRange()
        rt.enabled = True
        call_api(ch.exportRaster, {"path": path, "source_data": M.OrthomosaicData,
                                "raster_transform": M.RasterTransformValue, "save_alpha": False},
              user_options(ctx, p), ctx.callback("Exportar indice", 0, 100))
    finally:
        rt.formula, rt.enabled = previous
    return {"path": path, "formula": formulas, "bands": band_names(ch)}


@op("export_bands", writes=True)
def export_bands(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Exporta el ortomosaico con todas sus bandas (reflectancia si se calibro y normalizo a float)."""
    M = ctx.M
    ch = ctx.chunk()
    if getattr(ch, "orthomosaic", None) is None:
        raise OpError(f"El chunk '{ch.label}' no tiene ortomosaico.")
    path = export_target(p)
    call_api(ch.exportRaster, {"path": path, "source_data": M.OrthomosaicData,
                            "raster_transform": M.RasterTransformNone, "save_alpha": bool(p.get("save_alpha"))},
          user_options(ctx, p), ctx.callback("Exportar bandas", 0, 100))
    return {"path": path, "bands": band_names(ch), "size_mb": round(os.path.getsize(path) / 2**20, 1)
            if os.path.isfile(path) else None}
