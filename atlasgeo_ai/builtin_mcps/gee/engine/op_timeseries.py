"""Logica de gee_timeseries."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, imagery
from atlasgeo_ai.builtin_mcps.gee.engine.imagery import _bands_for, _default_index, _index_image, _prepare
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _check_dates, _check_orbit, _clamp_limit, _preset, _scale_or
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth, gee_recipes


def _per_date(pairs: Any) -> list[dict[str, Any]]:
    """Una fila por fecha: varios tiles/escenas del mismo dia se promedian (`scenes` = cuantas)."""
    acc: dict[str, list[float]] = {}
    for d, v in pairs:
        acc.setdefault(d, []).append(v)
    return [
        {"date": d, "value": round(sum(v) / len(v), 4), "scenes": len(v)}
        for d, v in sorted(acc.items())
    ]


def _timeseries_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    sensor: str,
    index: str,
    band: str,
    max_cloud_cover: float | None,
    mask_clouds: bool,
    scale: float,
    limit: int,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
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
    limit = _clamp_limit(limit, 500, 5000)
    index = _default_index(p, index, [band] if band else None)
    if index:
        out_bands, err = _bands_for(p, index, None)
    else:
        out_bands, err = _bands_for(p, "", [band] if band else None)
        out_bands = out_bands[:1] if out_bands else out_bands
    if err:
        return {"error": err}
    if not out_bands:
        return {"error": "Indica `band` (o `index`) para la serie de tiempo."}
    target = out_bands[0]
    scale = _scale_or(scale, float(p["res"]) * 10)
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    try:
        geom = imagery._geom(ee, r["geometry"])
        col = imagery._collection(
            ee, p, geom, date_start, date_end, max_cloud_cover, orbit_pass
        )

        def per_image(im: Any) -> Any:
            img = _prepare(ee, p, ee.Image(im), mask_clouds)
            if index:
                img = _index_image(ee, img, index)
            stat = img.select(target).reduceRegion(
                reducer=ee.Reducer.mean(),
                geometry=geom,
                scale=scale,
                maxPixels=1e9,
                bestEffort=True,
            )
            return ee.Feature(
                None,
                {
                    "date": ee.Image(im).date().format("YYYY-MM-dd"),
                    "value": stat.get(target),
                },
            )

        feats = (
            ee.FeatureCollection(col.map(per_image))
            .filter(ee.Filter.notNull(["value"]))
            .limit(limit)
            .getInfo()["features"]
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_timeseries fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    rows = _per_date(
        (f["properties"]["date"], float(f["properties"]["value"])) for f in feats
    )
    vals = [x["value"] for x in rows]
    return {
        "sensor": sensor,
        "variable": target,
        "scale_m": scale,
        "count": len(rows),
        "series": rows,
        "mean": round(sum(vals) / len(vals), 4) if vals else None,
        "min": min(vals) if vals else None,
        "max": max(vals) if vals else None,
    }
