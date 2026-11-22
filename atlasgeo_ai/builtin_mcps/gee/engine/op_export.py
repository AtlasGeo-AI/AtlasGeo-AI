"""Logica de gee_export: exporta un asset/imagen por su id o una variable de un script guardado de gee_run_code."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, exporter, imagery, regions
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.op_run_code import _run_code_impl
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth, gee_catalog, gee_recipes

DEFAULT_VARIABLE = "EXPORT"
_ASSET_KINDS = {"IMAGE": "image", "TABLE": "table", "FEATURE_COLLECTION": "table", "IMAGE_COLLECTION": "image_collection"}


def _source_object(ee: Any, source: str) -> tuple[Any, str | None]:
    """ee.Image / ee.FeatureCollection de un id del catalogo o de un asset propio."""
    card = gee_catalog.get_card(source)
    kind = card.get("type") if card else None
    if kind is None:
        try:
            kind = _ASSET_KINDS.get(str(ee.data.getAsset(source).get("type", "")).upper())
        except Exception:  # noqa: BLE001 - no existe o sin permiso
            return None, f"No encuentro '{source}' en el catalogo de GEE ni entre tus assets (gee_catalog / gee_list_assets)."
    if kind == "image":
        return ee.Image(source), None
    if kind == "table":
        return ee.FeatureCollection(source), None
    return None, (f"'{source}' es una coleccion ({kind}): reducela a una imagen en un script de gee_run_code "
                  f"(guarda el resultado en la variable {DEFAULT_VARIABLE}) y exporta con script_id.")


def _script_object(
    script_id: str, variable: str, params: dict[str, Any] | None, bbox: Any, region: str, region_filter: str,
    timeout: float, workspace: str,
) -> tuple[Any, dict[str, Any] | None, str | None]:
    """(objeto, salida del script, error): ejecuta el script guardado y toma su variable `variable`."""
    try:
        lang = gee_recipes.load_saved_code(script_id)["lang"]
    except ValueError as exc:
        return None, None, str(exc)
    if lang != "py":
        return None, None, ("gee_export toma variables de scripts en Python. En JavaScript exporta dentro del "
                            "script con gee.export(...) o Export.*.")
    run = _run_code_impl("", "py", bbox, region, region_filter, timeout, workspace, script_id, params,
                         capture=(variable,))
    if run.get("error"):
        return None, run, f"El script fallo: {run['error']}"
    obj = run.pop("captured", {}).get(variable)
    if obj is None:
        return None, run, f"El script '{script_id}' no dejo la variable {variable}: asigna ahi lo que quieres exportar."
    return obj, run, None


def _export_impl(
    source: str,
    script_id: str,
    variable: str,
    params: dict[str, Any] | None,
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
    timeout: float = 600.0,
) -> dict[str, Any]:
    source, script_id = (source or "").strip(), (script_id or "").strip()
    if bool(source) == bool(script_id):
        return {"error": "Indica `source` (id de una imagen o tabla de GEE / asset propio) o `script_id` (script "
                         "Python guardado de gee_run_code), uno de los dos."}
    if params is not None and not isinstance(params, dict):
        return {"error": "params debe ser un objeto {nombre: valor}."}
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
    run = None
    if script_id:
        obj, run, err = _script_object(script_id, variable or DEFAULT_VARIABLE, params, bbox, region, region_filter,
                                       timeout, target[0])
    else:
        obj, err = _source_object(ee, source)
    if err:
        return {"error": err, **({"script_output": run} if run else {})}
    ctx = exporter.ExportContext(ee, target[1] / "outputs" / "gee", target[0], gee_auth.project_id(),
                                 imagery._geom(ee, r["geometry"]) if r else None, (r or {}).get("bbox"))
    try:
        out = exporter.export(ctx, obj, name or (script_id or source.split("/")[-1]), destination, fmt, scale, crs,
                              None, drive_folder, bucket, asset_id, overwrite)
    except exporter.ExportError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        log.error(f"[gee] gee_export fallo: {exc}")
        return {"error": gee_auth._explain(str(exc))}
    if run and run.get("warnings"):
        out["warnings"] = run["warnings"]
    if out.get("destination") == "local":
        out["next_step"] = "Comprueba el resultado con gee_validate_output (pasa region=<AOI> para verificar el recorte)."
    elif out.get("destination") == "drive":
        out["next_step"] = "Cuando gee_task_status diga COMPLETED, bajalo con gee_download_export(task_id)."
    return out

