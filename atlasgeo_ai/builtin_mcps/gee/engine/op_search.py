"""Logica de gee_search."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, imagery
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _check_dates, _check_orbit, _clamp_limit
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth

CLOUD_SCOPES = ("auto", "tile", "aoi")


def _search_impl(
    bbox: list[float],
    date_start: str,
    date_end: str,
    collection: str,
    max_cloud_cover: float | None,
    limit: int,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    cloud_scope: str = "auto",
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
    scope = (cloud_scope or "auto").strip().lower()
    if scope not in CLOUD_SCOPES:
        return {"error": "cloud_scope debe ser 'auto', 'tile' (nubes de toda la escena) o 'aoi' (nubes sobre tu area)."}
    limit = _clamp_limit(limit, 50, 200)
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    card, err = dataset.resolve_card(ee, collection)
    if err:
        return {"error": err}
    err = dataset.check_orbit(card, orbit_pass)
    if err:
        return {"error": err}
    auto = scope == "auto"
    if auto:
        scope = "tile"
    if scope == "aoi" and not card.get("cloud_mask"):
        return {"error": f"cloud_scope='aoi' necesita una banda de calidad de nubes y {card['id']} no la tiene."}
    cloud_prop = card.get("cloud_property")
    try:
        geom = imagery._geom(ee, r["geometry"])
        by_aoi = scope == "aoi"
        # 'aoi': el filtro por nubes de la escena entera se omite y se filtra por las nubes sobre el AOI.
        col = dataset.collection(ee, card, geom, date_start, date_end, None if by_aoi else max_cloud_cover, orbit_pass)
        if by_aoi:
            col = dataset.with_aoi_cloud(ee, card, col, geom, max_cloud_cover)
        n = int(col.size().getInfo())
        props = ["system:index", "system:time_start"] + ([cloud_prop] if cloud_prop else []) + (
            ["aoi_cloud"] if by_aoi else []
        )
        feats = (
            col.sort("system:time_start")
            .limit(limit)
            .toList(limit)
            .map(lambda im: ee.Image(im).toDictionary(props))
            .getInfo()
        )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_search fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    scenes = []
    for f in feats[:limit]:
        t = f.get("system:time_start")
        scenes.append(
            {
                "id": f.get("system:index"),
                "date": (
                    datetime.fromtimestamp(t / 1000, tz=timezone.utc).date().isoformat()
                    if isinstance(t, (int, float))
                    else None
                ),
                "cloud": f.get(cloud_prop) if cloud_prop else None,
                **({"aoi_cloud": round(float(f["aoi_cloud"]), 1)} if f.get("aoi_cloud") is not None else {}),
            }
        )
    if auto and n == 0 and max_cloud_cover is not None and card.get("cloud_mask"):
        # Las nubes del tile entero descartaron todo: se reintenta con las nubes sobre el AOI (lo que importa).
        out = _search_impl(
            bbox, date_start, date_end, collection, max_cloud_cover, limit, region, region_filter, orbit_pass, "aoi"
        )
        if "error" not in out:
            out["note"] = (
                f"Con nubes del tile < {max_cloud_cover}% no hay escenas; se filtro por las nubes SOBRE tu area "
                "(`aoi_cloud`). Al elegir una, pasa su id en scene_ids con max_cloud_cover=null."
            )
        return out
    return {
        "collection": card["id"],
        "cloud_scope": scope,
        "cloud_property": cloud_prop,
        "count": n,
        "shown": len(scenes),
        "scenes": scenes,
    }
