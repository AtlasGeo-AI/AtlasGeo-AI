"""Logica de gee_timeseries."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, imagery
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _check_dates, _check_orbit, _clamp_limit, _scale_or
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth
from atlasgeo_ai.tools.gee_recipes import INDICES

DEFAULT_INDEX = "ndvi"
DEFAULT_RES_M = 30.0
SCALE_FACTOR = 10  # sin `scale`: 10 veces la resolucion nativa (la media del area no necesita el pixel fino)


def _per_date(pairs: Any) -> list[dict[str, Any]]:
    """Una fila por fecha: varios tiles/escenas del mismo dia se promedian (`scenes` = cuantas)."""
    acc: dict[str, list[float]] = {}
    for d, v in pairs:
        acc.setdefault(d, []).append(v)
    return [
        {"date": d, "value": round(sum(v) / len(v), 4), "scenes": len(v)}
        for d, v in sorted(acc.items())
    ]


def _variable(card: dict[str, Any], index: str, band: str) -> tuple[str, list[str], bool, str | None]:
    """(variable, bandas originales que necesita, es_indice, error). Sin indice ni banda: NDVI si la coleccion es optica."""
    index, band = (index or "").strip().lower(), (band or "").strip()
    if not index and not band:
        if not card.get("optical"):
            return "", [], False, f"Indica `band` (una de {dataset.band_names(card)}) o `index` para la serie."
        index = DEFAULT_INDEX
    if index:
        err = dataset.index_error(card, index)
        return index, [card["roles"][r] for r in INDICES.get(index, ())] if not err else [], True, err
    names = dataset.band_names(card)
    if names and band not in names:
        return "", [], False, f"La banda '{band}' no existe en {card['id']}. Bandas: {names}."
    return band, [band], False, None


def _timeseries_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    collection: str,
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
    orbit_pass, err = _check_orbit(orbit_pass)
    if err:
        return {"error": err}
    limit = _clamp_limit(limit, 500, 5000)
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    card, err = dataset.resolve_card(ee, collection)
    if err:
        return {"error": err}
    err = dataset.check_orbit(card, orbit_pass)
    if err:
        return {"error": err}
    target, needed, is_index, err = _variable(card, index, band)
    if err:
        return {"error": err}
    scale = _scale_or(scale, float(card.get("res_m") or DEFAULT_RES_M) * SCALE_FACTOR)
    try:
        geom = imagery._geom(ee, r["geometry"])
        col = dataset.collection(
            ee, card, geom, date_start, date_end, max_cloud_cover, orbit_pass, require_bands=needed
        )

        def per_image(im: Any) -> Any:
            img = ee.Image(im)
            if mask_clouds:
                img = dataset.mask_clouds(ee, img, card)
            img = (
                dataset.index_image(ee, dataset.add_roles(ee, img, card), target)
                if is_index
                else dataset.to_reflectance(ee, img, card)
            )
            stat = img.select(target).reduceRegion(
                reducer=ee.Reducer.mean(), geometry=geom, scale=scale, maxPixels=1e9, bestEffort=True
            )
            return ee.Feature(None, {"date": ee.Image(im).date().format("YYYY-MM-dd"), "value": stat.get(target)})

        feats = (
            ee.FeatureCollection(col.map(per_image))
            .filter(ee.Filter.notNull(["value"]))
            .limit(limit)
            .getInfo()["features"]
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_timeseries fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    rows = _per_date((f["properties"]["date"], float(f["properties"]["value"])) for f in feats)
    vals = [x["value"] for x in rows]
    method = dataset.cloud_method(card)[0] if mask_clouds else None
    out: dict[str, Any] = {
        "collection": card["id"],
        "cloud_method": method,
        "variable": target,
        "scale_m": scale,
        "count": len(rows),
        "series": rows,
        "mean": round(sum(vals) / len(vals), 4) if vals else None,
        "min": min(vals) if vals else None,
        "max": max(vals) if vals else None,
    }
    if mask_clouds and method is None and card.get("optical"):
        out["warning"] = dataset.no_mask_warning(card)
    return out
