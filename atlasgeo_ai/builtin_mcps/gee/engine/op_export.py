"""Logica de gee_export: exporta una imagen o tabla del catalogo de GEE o un asset propio, por su id."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, exporter, regions, sources
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth

def _export_impl(
    source: str,
    name: str,
    destination: str,
    fmt: str,
    scale: float,
    crs: str,
    bbox: list[float] | None,
    region: str,
    region_filter: str,
    drive_folder: str,
    bucket: str,
    asset_id: str,
    overwrite: bool,
    workspace: str,
) -> dict[str, Any]:
    """Exporta una imagen o tabla del catalogo de GEE o un asset propio (`source`). Lo que procesa un script se
    exporta desde gee_run_code (seccion Exportar)."""
    source = (source or "").strip()
    if not source:
        return {"error": "Indica `source`: el id de una imagen o tabla del catalogo de GEE o de un asset tuyo. "
                         "Para exportar lo que procesa un script usa gee_run_code con export_destination."}
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    r = None
    if (region and str(region).strip()) or bbox:
        r, err = _resolve_region(bbox, region, region_filter)
        if err:
            return {"error": err}
    target = regions._workspace_target(region, workspace)
    if target is None:
        return {"error": "Hace falta un workspace activo para guardar resultados (workspace_select o workspace_create)."}
    obj, err = sources.source_object(ee, source)
    if err:
        return {"error": err}
    ctx = exporter.ExportContext(ee, target[1] / "outputs" / "gee", target[0], gee_auth.project_id(),
                                 dataset.geometry(ee, r["geometry"]) if r else None, (r or {}).get("bbox"))
    try:
        out = exporter.export(ctx, obj, name or source.split("/")[-1], destination, fmt, scale, crs, None,
                              drive_folder, bucket, asset_id, overwrite)
    except exporter.ExportError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_export fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    if out.get("destination") == "local":
        out["next_step"] = "Comprueba el resultado con gee_validate_output (pasa region=<AOI> para verificar el recorte)."
    elif out.get("destination") == "drive":
        out["next_step"] = "Cuando gee_task_status diga COMPLETED, bajalo con gee_download_export(task_id)."
    return out
