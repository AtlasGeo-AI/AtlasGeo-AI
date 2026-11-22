"""Logica de gee_preview: teselas de mapa y estadisticas de una imagen de GEE sin descargarla."""

from __future__ import annotations

import math
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, regions, sources
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth

STATS_TARGET_PX = 1_000_000          # sin `scale`, las estadisticas se calculan con ~1 millon de pixeles del AOI
STATS_MIN_SCALE_M = 10.0
STRETCH_PERCENTILES = (2, 98)         # estiramiento por defecto de la visualizacion
RGB_ROLES = ("red", "green", "blue")
_GREEN = ["#d73027", "#fc8d59", "#fee08b", "#d9ef8b", "#91cf60", "#1a9850"]
_WATER = ["#8c510a", "#d8b365", "#f6e8c3", "#c7eae5", "#5ab4ac", "#01665e"]
PALETTES = {"ndvi": _GREEN, "savi": _GREEN, "evi": _GREEN, "nbr": _GREEN, "ndwi": _WATER, "mndwi": _WATER,
            "ndmi": _WATER}


def _vis_bands(names: list[str], bands: list[str] | None) -> tuple[list[str], str | None]:
    """Bandas a pintar: las pedidas (1 o 3), un RGB si la imagen tiene las bandas de rol, o la primera."""
    if bands:
        missing = [b for b in bands if b not in names]
        if missing:
            return [], f"La imagen no tiene las bandas {missing}. Bandas: {names}."
        if len(bands) not in (1, 3):
            return [], "Pinta 1 banda (con paleta) o 3 (RGB)."
        return list(bands), None
    if all(r in names for r in RGB_ROLES):
        return list(RGB_ROLES), None
    return names[:1], None


def _stats_scale(scale: float, area_km2: float | None) -> float:
    if scale and scale > 0:
        return float(scale)
    area_m2 = float(area_km2 or 0) * 1e6
    return max(STATS_MIN_SCALE_M, math.sqrt(area_m2 / STATS_TARGET_PX)) if area_m2 else STATS_MIN_SCALE_M


def _preview_impl(
    source: str,
    script_id: str,
    variable: str,
    params: dict[str, Any] | None,
    bands: list[str] | None,
    vis: dict[str, Any] | None,
    scale: float,
    bbox: list[float] | None,
    region: str,
    region_filter: str,
    workspace: str,
    timeout: float = 600.0,
) -> dict[str, Any]:
    if vis is not None and not isinstance(vis, dict):
        return {"error": "vis debe ser un objeto {bands, min, max, palette}."}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    target = regions._workspace_target(region, workspace)
    obj, run, err = sources.resolve(ee, source, script_id, variable, params, bbox, region, region_filter, timeout,
                                    target[0] if target else workspace)
    if err:
        return {"error": err, **({"script_output": run} if run else {})}
    if not isinstance(obj, ee.Image):
        return {"error": "gee_preview pinta imagenes; para un vector usa gee_export y gee_validate_output."}
    geom = dataset.geometry(ee, r["geometry"])
    stats_scale = _stats_scale(scale, r.get("area_km2"))
    try:
        img = obj.clip(geom)
        chosen, err = _vis_bands(list(img.bandNames().getInfo() or []), (vis or {}).get("bands") or bands)
        if err:
            return {"error": err}
        lo, hi = STRETCH_PERCENTILES
        raw = img.select(chosen).reduceRegion(
            reducer=ee.Reducer.mean().combine(ee.Reducer.minMax(), sharedInputs=True)
            .combine(ee.Reducer.percentile([lo, hi]), sharedInputs=True),
            geometry=geom, scale=stats_scale, maxPixels=1e9, bestEffort=True,
        ).getInfo() or {}
        style = {"bands": chosen, **{k: v for k, v in (vis or {}).items() if k != "bands"}}
        if "min" not in style or "max" not in style:
            lows = [raw.get(f"{b}_p{lo}") for b in chosen]
            highs = [raw.get(f"{b}_p{hi}") for b in chosen]
            if any(v is None for v in lows + highs):
                return {"error": "La imagen no tiene datos dentro del AOI (revisa el area, las fechas o la mascara)."}
            style.setdefault("min", min(lows))
            style.setdefault("max", max(highs))
        if len(chosen) == 1 and chosen[0] in PALETTES:
            style.setdefault("palette", PALETTES[chosen[0]])
        tile_url = img.getMapId(style)["tile_fetcher"].url_format
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_preview fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    first = chosen[0]
    stats = {k[len(first) + 1:]: round(float(v), 4) for k, v in raw.items() if k.startswith(f"{first}_") and v is not None}
    x0, y0, x1, y1 = r["bbox"]
    out = {
        "status": "ok",
        "tile_url": tile_url,
        "vis": style,
        "variable": first,
        "stats": stats,
        "bounds": [[y0, x0], [y1, x1]],
        "region": {"name": r["name"], "area_km2": r["area_km2"]},
        "scale_m": stats_scale,
        "note": "Las teselas son temporales (Google las caduca en horas). Nada se descargo: aprobado el resultado, "
                "bajalo con gee_export.",
    }
    if run and run.get("warnings"):
        out["warnings"] = run["warnings"]
    return out
