"""Logica de gee_composite."""

from __future__ import annotations

import math
import os
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, imagery, regions, transfer
from atlasgeo_ai.builtin_mcps.gee.engine.imagery import (
    _bands_for,
    _composite_image,
    _pin_best_scene,
    _spec,
    _with_scenes,
)
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import (
    _check_dates,
    _check_orbit,
    _check_scene_ids,
    _preset,
    _safe_name,
    _scale_or,
    estimate_download,
)
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.builtin_mcps.gee.engine.settings import REDUCERS
from atlasgeo_ai.builtin_mcps.gee.engine.transfer import (
    _default_output,
    _finalize_tif,
    _finish_image,
    _resolve_crs,
)
from atlasgeo_ai.tools import gee_auth, gee_exports, gee_recipes


def _composite_impl(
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
    output_path: str,
    to_drive: bool,
    drive_folder: str,
    region: str = "",
    region_filter: str = "",
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
    workspace: str = "",
    crs: str = "",
    as_uint8: bool = False,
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
    index = (index or "").strip().lower()
    out_bands, err = _bands_for(p, index, bands)
    if err:
        return {"error": err}
    if reducer not in REDUCERS:
        return {"error": f"reducer debe ser uno de {REDUCERS}."}
    if as_uint8 and (index or p["kind"] != "optical"):
        return {
            "error": "as_uint8 solo aplica a imagenes de reflectancia (bands=[red,green,blue] de un sensor optico), "
            "no a indices ni a radar/asset."
        }
    session_ws = (workspace or "").strip()
    target = None
    if (
        not to_drive
    ):  # el GeoTIFF se guarda SIEMPRE en un workspace (nunca en el perfil)
        target = regions._workspace_target(region, workspace)
        if output_path:
            from atlasgeo_ai.gateway.pathguard import within_workspace

            if not within_workspace(output_path):
                return {
                    "error": "output_path debe estar dentro de un workspace registrado. "
                    "Omítelo y se guarda en <workspace>/outputs/gee/."
                }
        elif target is None:
            return {
                "error": "No hay workspace para guardar el resultado: elige uno (workspace_select) o indica "
                "`workspace`. Los resultados no se guardan fuera de un workspace."
            }
    crs_name, epsg, err = _resolve_crs(
        crs, r["bbox"], (target[0] if target else session_ws)
    )
    if err:
        return {"error": err}
    scale = _scale_or(scale, p["res"])
    est = estimate_download(r["bbox"], scale, len(out_bands) or 1, 1 if as_uint8 else 4)
    if not est["fits"] and not to_drive:
        return {
            "error": (
                f"El resultado pesaria ~{est['mb']} MB ({est['cols']}x{est['rows']} px): supera el limite de descarga "
                f"directa de GEE (48 MiB por peticion). Usa scale>={est['min_scale_m']} m, as_uint8=true (RGB en 8 "
                "bits, 4 veces menos), reduce la region, o `to_drive=true` para exportarlo a tu Google Drive sin "
                "limite de tamano."
            ),
            "estimate": est,
        }
    ee, err = ee_session._get_ee()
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
    try:
        geom = imagery._geom(ee, r["geometry"])
        coverage: dict[str, Any] = {}
        scene_ids, best_scene = _pin_best_scene(
            ee,
            p,
            geom,
            date_start,
            date_end,
            max_cloud_cover,
            orbit_pass,
            scene_ids,
            best_scene,
            r["geometry"],
            coverage,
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
        label = index or "-".join(out_bands) or "asset"
        tag = gee_recipes.scene_tag(scene_ids)
        fill = (
            p["kind"] != "custom"
        )  # un asset propio puede ser entero: no se le fuerza un valor flotante
        final, nodata = _finish_image(comp, fill, as_uint8)
        if to_drive:
            name = _safe_name(
                f"{sensor}_{label}_{tag or date_start[:10] + '_' + date_end[:10]}"
            )
            extra = {"formatOptions": {"noData": nodata}} if nodata is not None else {}
            task = ee.batch.Export.image.toDrive(
                image=final,
                description=name,
                folder=drive_folder or "AtlasGeo AI",
                region=geom,
                scale=scale,
                crs=crs_name,
                maxPixels=1e10,
                fileFormat="GeoTIFF",
                **extra,
            )
            task.start()
            gee_exports.record(
                task.id, name, drive_folder or "AtlasGeo AI", sensor=sensor
            )
            recipe = imagery._save_recipe(
                spec, r
            )  # solo tras iniciar la exportacion con exito
            return {
                "status": "exportando",
                "task_id": task.id,
                "scenes": n,
                "crs": crs_name,
                "coverage": coverage or None,
                "drive_folder": drive_folder or "AtlasGeo AI",
                "recipe": recipe and recipe["name"],
                "next_step": (
                    "La exportacion sigue corriendo en Google (puede tardar minutos). El usuario ve su estado en la "
                    "WebUI > Google Earth Engine > Exportaciones; consulta gee_task_status(task_id) solo si te lo "
                    "pide. Al terminar el archivo aparece en su Google Drive; si tambien lo quiere en local, gee_download_export(task_id)."
                ),
            }
        url = final.getDownloadURL(
            {"region": geom, "scale": scale, "crs": crs_name, "format": "GEO_TIFF"}
        )
        path = output_path or _default_output(
            sensor, label, date_start, date_end, target[1], tag
        )
        got = transfer._download(url, path)
        if nodata is not None:
            tifs = (
                [got["output_path"]]
                if got.get("output_path")
                else [os.path.join(got["output_dir"], f) for f in got.get("files", [])]
            )
            got["nodata"] = (
                nodata
                if tifs and all(_finalize_tif(t, nodata, epsg) for t in tifs)
                else None
            )
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_composite fallo: {exc}")
        msg = str(exc)
        if "must be less than or equal to" in msg and "request size" in msg.lower():
            return {
                "error": (
                    f"Google rechazo la peticion por tamano ({msg[:120]}). Usa scale>={math.ceil(scale * 1.5)} m, "
                    "as_uint8=true (RGB 8 bits), una region menor o `to_drive=true`."
                ),
                "estimate": est,
            }
        return {"error": gee_auth._explain(msg)}
    recipe = imagery._save_recipe(spec, r)  # solo tras descargar con exito
    return {
        "status": "ok",
        "sensor": sensor,
        "scenes_used": n,
        "reducer": reducer,
        "bands": out_bands,
        "scale_m": scale,
        "crs": crs_name,
        "dtype": "uint8" if as_uint8 else ("float32" if nodata is not None else None),
        "coverage": coverage or None,
        "cloud_masked": bool(mask_clouds and p.get("mask")),
        "region": {
            "name": r["name"],
            "area_km2": r["area_km2"],
            "simplified": r["simplified"],
        },
        "recipe": recipe and recipe["name"],
        "workspace": target[0] if target else None,
        **got,
        "next_step": "Cárgalo con load_layers (QGIS), load_layers_in_arcgis (ArcGIS Pro) o envi_display (ENVI) para revisarlo.",
    }
