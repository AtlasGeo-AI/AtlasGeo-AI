"""Logica de gee_preview: teselas de mapa y estadisticas de una imagen de GEE sin descargarla."""

from __future__ import annotations

import math
import re
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, regions, sources
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.op_run_code import SCALE_PARAM, _run_code_impl
from atlasgeo_ai.builtin_mcps.gee.engine.sources import DEFAULT_VARIABLE
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth, gee_previews

STATS_TARGET_PX = 1_000_000          # sin `scale`, las estadisticas se calculan con ~1 millon de pixeles del AOI
STATS_MIN_SCALE_M = 10.0
STRETCH_PERCENTILES = (2, 98)         # estiramiento por defecto de la visualizacion
RGB_ROLES = ("red", "green", "blue")
_GREEN = ["#d73027", "#fc8d59", "#fee08b", "#d9ef8b", "#91cf60", "#1a9850"]
_WATER = ["#8c510a", "#d8b365", "#f6e8c3", "#c7eae5", "#5ab4ac", "#01665e"]
PALETTES = {"ndvi": _GREEN, "savi": _GREEN, "evi": _GREEN, "nbr": _GREEN, "ndwi": _WATER, "mndwi": _WATER,
            "ndmi": _WATER}
_HEX = re.compile(r"[0-9a-fA-F]{3}|[0-9a-fA-F]{6}")


def _script_vis(vis: dict[str, Any] | None) -> dict[str, Any] | None:
    """Simbologia del Map.addLayer del script en la forma de gee_preview: bandas y paleta como listas y colores
    hexadecimales con '#' (el Code Editor los acepta sin '#'; la leyenda del visor los necesita con '#')."""
    if not vis:
        return None
    out = dict(vis)
    for key in ("bands", "palette"):
        if isinstance(out.get(key), str):
            out[key] = [v.strip() for v in out[key].split(",") if v.strip()]
    if out.get("palette"):
        out["palette"] = [f"#{c}" if _HEX.fullmatch(str(c)) else str(c) for c in out["palette"]]
    return out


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


def _preview_name(source: str, script_id: str, variable: str, bands: list[str]) -> str:
    """Nombre de la capa en el visor: primero lo que se pinta (distingue las capas de un mismo script) y su origen."""
    base = (script_id or source).replace(":", "/").rstrip("/").rsplit("/", 1)[-1] or "vista previa"
    key = variable.split(".", 1)[1] if "." in variable else "/".join(bands)
    return f"{key} · {base}"


def _show_in_viewer(workspace: str, out: dict[str, Any], name: str, origin: str, image: Any = None) -> None:
    """La vista previa aparece sola en el visor de la WebUI del workspace (no bloquea la respuesta si falla). Con
    `image`, guarda su grafo para que el inspector del visor consulte el valor de un pixel."""
    try:
        graph = _graph(image)
        if gee_previews.add(workspace, {**out, "name": name, "source": origin}, graph):
            out["visor"] = f"Se ve en el visor de la WebUI (Teledeteccion > Earth Engine) del workspace {workspace}."
    except OSError as exc:
        log.warning(f"[gee] no se pudo registrar la vista previa para el visor: {exc}")


def _graph(image: Any) -> str:
    """Imagen serializada (el grafo de Earth Engine, no pixeles); vacio si no se puede."""
    if image is None:
        return ""
    try:
        import ee

        return ee.serializer.toJSON(image)
    except Exception as exc:  # noqa: BLE001 - sin grafo solo falta el inspector
        log.warning(f"[gee] no se pudo serializar la vista previa para el inspector: {exc}")
        return ""


def _render(ee: Any, image: Any, r: dict[str, Any], bands: list[str] | None, vis: dict[str, Any] | None,
            product_scale: float) -> tuple[dict[str, Any] | None, Any, str | None]:
    """(vista previa, imagen recortada al area, error) de una imagen sobre el area `r`: teselas de Google,
    estadisticas y simbologia (la de `vis`; lo que falte, estiramiento por percentiles y paleta del indice)."""
    geom = dataset.geometry(ee, r["geometry"])
    stats_scale = _stats_scale(product_scale, r.get("area_km2"))
    try:
        img = image.clip(geom)
        chosen, err = _vis_bands(list(img.bandNames().getInfo() or []), (vis or {}).get("bands") or bands)
        if err:
            return None, None, err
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
                return None, None, "La imagen no tiene datos dentro del AOI (revisa el area, las fechas o la mascara)."
            style.setdefault("min", min(lows))
            style.setdefault("max", max(highs))
        if len(chosen) == 1 and chosen[0] in PALETTES:
            style.setdefault("palette", PALETTES[chosen[0]])
        tile_url = img.getMapId(style)["tile_fetcher"].url_format
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_preview fallo: {exc}")
        return None, None, gee_auth._explain(str(exc))
    first = chosen[0]
    stats = {k[len(first) + 1:]: round(float(v), 4) for k, v in raw.items() if k.startswith(f"{first}_") and v is not None}
    x0, y0, x1, y1 = r["bbox"]
    return {
        "status": "ok",
        "tile_url": tile_url,
        "vis": style,
        "variable": first,
        "stats": stats,
        "bounds": [[y0, x0], [y1, x1]],
        "region": {"name": r["name"], "area_km2": r["area_km2"]},
        "scale_m": stats_scale,
        **({"native_scale_m": product_scale} if product_scale > 0 else {}),
        "note": "Las teselas son temporales (Google las caduca en horas). Nada se descargo: aprobado el resultado, "
                "bajalo con gee_export.",
    }, img, None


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
    if vis is None:
        vis = _script_vis((run or {}).pop("vis", None))     # igual que el Map.addLayer del script en el Code Editor
    if not isinstance(obj, ee.Image):
        return {"error": "gee_preview pinta imagenes; para un vector usa gee_export y gee_validate_output."}
    out, clipped, err = _render(ee, obj, r, bands, vis, float(scale or (params or {}).get(SCALE_PARAM) or 0))
    if err:
        return {"error": err}
    if run and run.get("warnings"):
        out["warnings"] = run["warnings"]
    if target:
        _show_in_viewer(target[0], out, _preview_name(source, script_id, variable, out["vis"]["bands"]),
                        script_id or source, clipped)
    return out


def _preview_code_impl(code: str, lang: str, params: dict[str, Any] | None, region: str, region_filter: str,
                       workspace: str, name: str = "", timeout: float = 600.0) -> dict[str, Any]:
    """Corre una vez el codigo del editor de la WebUI sobre el area del workspace y deja en su visor una vista previa
    por cada imagen de EXPORT, con la simbologia de su Map.addLayer. Nada se descarga ni se guarda en local."""
    r, err = _resolve_region(None, region, region_filter)
    if err:
        return {"error": err}
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    run = _run_code_impl(code, lang, None, region, region_filter, timeout, workspace, "", params,
                         capture=(DEFAULT_VARIABLE,))
    if run.get("error"):
        return {"error": f"El script fallo: {run['error']}", "stdout": run.get("stdout", "")}
    result = (run.get("captured") or {}).get(DEFAULT_VARIABLE)
    if result is None:
        return {"error": f"El script no dejo {DEFAULT_VARIABLE}: asigna ahi lo que quieres ver o descargar "
                         f"(var {DEFAULT_VARIABLE} = {{ndvi: ndvi, rgb: rgb}}).", "stdout": run.get("stdout", "")}
    items = result if isinstance(result, dict) else {"": result}
    export_vis = run.get("export_vis") or {}
    product_scale = float((params or {}).get(SCALE_PARAM) or 0)
    origin = name or "editor"
    layers: list[dict[str, Any]] = []
    for key, obj in items.items():
        label = f"{key or DEFAULT_VARIABLE} · {origin.rsplit('/', 1)[-1]}"
        if not isinstance(obj, ee.Image):
            layers.append({"name": label, "skipped": "es un vector: se ve al descargarlo"})
            continue
        out, clipped, err = _render(ee, obj, r, None, _script_vis(export_vis.get(key)), product_scale)
        if err:
            layers.append({"name": label, "error": err})
            continue
        _show_in_viewer(workspace, out, label, origin, clipped)
        layers.append({"name": label, "vis": out["vis"], "stats": out["stats"], "shown": "visor" in out})
    return {"status": "ok", "stdout": run.get("stdout", ""), "layers": layers}
