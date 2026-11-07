"""Logica de gee_preview."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, imagery
from atlasgeo_ai.builtin_mcps.gee.engine.imagery import _bands_for, _codes, _composite_image, _default_index, _pin_best_scene, _spec, _with_scenes
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _check_dates, _check_orbit, _check_scene_ids, _preset, _scale_or
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.builtin_mcps.gee.engine.settings import REDUCERS
from atlasgeo_ai.tools import gee_auth, gee_recipes


def _preview_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    index: str,
    bands: list[str] | None,
    reducer: str,
    max_cloud_cover: float | None,
    mask_clouds: bool,
    scale: float,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    r, err = _resolve_region(bbox, region, region_filter)
    if err:
        return {"error": err}
    sensor = gee_recipes.normalize_sensor(sensor)
    p, err = _preset(sensor)
    if err:
        return {"error": err}
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    scene_ids, err = _check_scene_ids(scene_ids)
    if err:
        return {"error": err}
    index = _default_index(p, index, bands)
    out_bands, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    scale = _scale_or(scale, p["res"])
    spec = _spec(
        sensor,
        date_start,
        date_end,
        index,
        bands,
        reducer,
        max_cloud_cover,
        mask_clouds,
        scale,
        region,
        region_filter,
        orbit_pass,
    )
    try:
        geom = imagery._geom(ee, r["geometry"])
        coverage: dict[str, Any] = {}
        scene_ids, best_scene = _pin_best_scene(
            ee, p, geom, date_start, date_end, max_cloud_cover, orbit_pass, scene_ids, best_scene,
            r["geometry"], coverage,
        )
        _with_scenes(spec, scene_ids, best_scene)
        comp, n = _composite_image(
            ee,
            p,
            geom,
            date_start,
            date_end,
            index,
            out_bands,
            reducer,
            max_cloud_cover,
            mask_clouds,
            orbit_pass,
            scene_ids,
            best_scene,
        )
        if n == 0:
            return {
                "error": "No hay escenas para ese area/periodo/nubosidad. Amplía fechas, sube max_cloud_cover o busca con gee_search (cloud_scope='aoi' mide las nubes sobre tu area, no las del tile).",
                "count": 0,
            }
        vis = gee_recipes.default_vis(sensor, index, out_bands)
        map_id = comp.getMapId({k: v for k, v in vis.items()})
        tile_url = map_id["tile_fetcher"].url_format
        target = (vis.get("bands") or out_bands or [None])[0]
        stats: dict[str, Any] = {}
        if target:
            reducer_all = ee.Reducer.mean().combine(
                ee.Reducer.minMax(), sharedInputs=True
            )
            raw = (
                comp.select(target)
                .reduceRegion(
                    reducer=reducer_all,
                    geometry=geom,
                    scale=scale,
                    maxPixels=1e9,
                    bestEffort=True,
                )
                .getInfo()
                or {}
            )
            stats = {
                k.split(f"{target}_")[-1]: round(float(v), 4)
                for k, v in raw.items()
                if v is not None
            }
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_preview fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    recipe = imagery._save_recipe(spec, r)
    try:
        codes = _codes(spec, r, recipe["name"] if recipe else "", None)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_preview no pudo generar el codigo: {exc}")
        return {"error": str(exc)}
    x0, y0, x1, y1 = r["bbox"]
    return {
        "status": "ok",
        "tile_url": tile_url,
        "vis": vis,
        "variable": target,
        "stats": stats,
        "scenes_used": n,
        "coverage": coverage or None,
        "bounds": [[y0, x0], [y1, x1]],
        "region_geojson": r["geometry"],
        "region": {
            "name": r["name"],
            "area_km2": r["area_km2"],
            "simplified": r["simplified"],
            "features": r["features"],
        },
        "scale_m": scale,
        "spec": spec,
        "recipe": recipe and recipe["name"],
        **codes,
        "note": "Las teselas son temporales (Google las caduca en horas). Nada se descargo: usa gee_composite para bajar el GeoTIFF.",
    }
