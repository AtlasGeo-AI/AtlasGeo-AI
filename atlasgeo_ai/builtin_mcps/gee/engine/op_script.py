"""Logica de gee_script."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import imagery
from atlasgeo_ai.builtin_mcps.gee.engine.imagery import _bands_for, _codes, _default_index, _spec, _with_scenes
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _check_dates, _check_orbit, _check_scene_ids, _preset
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.builtin_mcps.gee.engine.settings import REDUCERS
from atlasgeo_ai.tools import gee_recipes


def _script_impl(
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
    lang: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
) -> dict[str, Any]:
    """Genera el codigo equivalente sin tocar Google (no requiere sesion)."""
    err = _check_dates(date_start, date_end)
    if err:
        return {"error": err}
    scene_ids, err = _check_scene_ids(scene_ids)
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
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    lang = (lang or "").strip().lower()
    if lang and lang not in ("py", "js", "both", "python", "javascript", "ambos"):
        return {"error": "lang debe ser py, js o both."}
    if gee_recipes.script_lang() in ("py", "js"):      # la eleccion del usuario en la WebUI manda sobre el LLM
        lang = gee_recipes.script_lang()
    index = _default_index(p, index, bands)
    _, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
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
    _with_scenes(spec, scene_ids, best_scene)
    recipe = imagery._save_recipe(spec, r, lang)
    name = recipe["name"] if recipe else ""
    try:
        codes = _codes(spec, r, name, lang)
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_script no pudo generar el codigo: {exc}")
        return {"error": str(exc)}
    return {
        **codes,
        "recipe": name,
        "files": recipe,
        "lang": "both" if lang == "both" else (lang or gee_recipes.script_lang()),
    }
