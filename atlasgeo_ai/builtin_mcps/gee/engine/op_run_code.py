"""Logica de gee_run_code."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, imagery, regions, transfer
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.builtin_mcps.gee.engine.settings import _TABLE_FORMATS
from atlasgeo_ai.builtin_mcps.gee.engine.transfer import _geojson_to_gpkg_bytes, _saved, _write_atomic
from atlasgeo_ai.tools import gee_auth, gee_recipes, gee_runner


def _run_code_impl(
    code: str,
    lang: str,
    bbox: list[float] | None,
    region: str,
    region_filter: str,
    timeout: float,
    workspace: str,
    script_id: str = "",
    params: dict[str, Any] | None = None,
    edit: bool = False,
    save: bool = True,
) -> dict[str, Any]:
    reused_id = ""
    edit_id = ""
    if params is not None and not isinstance(params, dict):
        return {"error": "params debe ser un objeto {nombre: valor}."}
    if str(script_id or "").strip() and str(code or "").strip():
        try:
            gee_recipes.load_saved_code(str(script_id).strip())
            exists = True
        except ValueError:
            exists = False
        if exists and not edit:
            return {"error": "pasa `code` o `script_id`, no los dos. Para cambiar fechas, nubes, umbrales, etc. "
                             "reutiliza el script con `params` (el codigo lee PARAMS). Solo si el PROCESO tiene un "
                             "error, repite con edit=true para sobrescribirlo."}
        edit_id = str(script_id).strip()       # edit=true: corrige ese script (o lo crea con ese nombre)
        if not str(lang or "").strip():
            try:
                lang = gee_recipes.load_saved_code(edit_id)["lang"]    # conserva el lenguaje del script editado
            except ValueError:
                pass
    elif str(script_id or "").strip():
        try:
            saved = gee_recipes.load_saved_code(script_id, lang)
        except ValueError as exc:
            return {"error": str(exc)}
        code, lang, reused_id = saved["code"], saved["lang"], saved["name"]
    if not str(code or "").strip():
        return {"error": "code vacio."}
    lang = (lang or "").strip().lower() or gee_recipes.script_lang()
    lang = {"python": "py", "javascript": "js", "both": "py", "ambos": "py"}.get(lang, lang)
    if lang not in ("py", "js"):
        return {"error": "lang debe ser py o js."}
    pref = gee_recipes.script_lang()
    if pref in ("py", "js") and lang != pref:           # no se traduce: el LLM debe escribirlo en el lenguaje elegido
        names = {"py": "Python", "js": "JavaScript"}
        return {"error": f"El usuario eligio {names[pref]} en la WebUI (Google Earth Engine > Codigo) y es obligatorio "
                         f"respetarlo: escribe el codigo en {names[pref]} (lang='{pref}' o sin lang). No lo cambies a {names[lang]}.",
                "required_lang": pref}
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
        return {
            "error": "Hace falta un workspace activo para guardar resultados (workspace_select o workspace_create)."
        }
    ws_name, ws_root = target
    out_dir = ws_root / "outputs" / "gee"
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout = gee_runner.clamp_timeout(timeout)
    # Se guarda ANTES de ejecutar: el editor de la WebUI lo muestra al momento, no al terminar el calculo.
    if not save and not (edit_id or reused_id):
        saved_script = {}                       # exploracion: se ejecuta sin dejar un archivo mas
    elif edit_id:
        saved_script = gee_recipes.update_run_code(edit_id, code, lang)
    elif reused_id:
        saved_script = gee_recipes.touch_saved(reused_id, lang)
    else:
        saved_script = gee_recipes.save_run_code(code, lang, workspace=ws_name)

    def _inside(name: str) -> str:
        p = (out_dir / Path(str(name)).name).resolve()  # solo el nombre: nunca fuera de outputs/gee
        return str(p)

    if lang == "js":
        try:
            token = ee_session._access_token(ee)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"No se pudo obtener el token de Google: {gee_auth._explain(str(exc))}"}
        res = gee_runner.run_js(
            code,
            access_token=token,
            project=str(gee_auth.status().get("project") or ""),
            timeout=timeout,
            aoi_geojson=(r or {}).get("geometry"),
            output_dir=str(out_dir),
            params=params or {},
        )
    else:

        def download_image(image: Any, filename: str, scale: float = 30.0, region: Any = None, crs: str = "") -> dict[str, Any]:
            geom = region if region is not None else (imagery._geom(ee, r["geometry"]) if r else None)
            if geom is None:
                raise ValueError("download_image necesita una region (AOI) o region=ee.Geometry")
            params: dict[str, Any] = {"scale": float(scale), "region": geom, "format": "GEO_TIFF", "filePerBand": False}
            if crs:
                params["crs"] = crs
            return transfer._download(image.getDownloadURL(params), _inside(filename if str(filename).lower().endswith((".tif", ".tiff")) else f"{filename}.tif"))

        def download_table(fc: Any, filename: str, fmt: str = "GeoJSON") -> dict[str, Any]:
            f = str(fmt).lower()
            if f not in _TABLE_FORMATS:        # falla ANTES de descargar, no despues de todo el calculo
                raise ValueError(f"fmt '{fmt}' no soportado. Validos: {', '.join(sorted(_TABLE_FORMATS))} (GPKG se convierte localmente).")
            ext = {"geojson": ".geojson", "csv": ".csv", "kml": ".kml", "shp": ".zip", "gpkg": ".gpkg"}[f]
            name = filename if "." in Path(str(filename)).name else f"{filename}{ext}"
            path = _inside(name)
            data = transfer._fetch(fc.getDownloadURL(filetype="geojson" if f == "gpkg" else f))
            if f == "gpkg":
                data = _geojson_to_gpkg_bytes(data, Path(name).stem)
            return _saved(_write_atomic(path, data), path)

        ns: dict[str, Any] = {
            "AOI": imagery._geom(ee, r["geometry"]) if r else None,
            "OUTPUT_DIR": str(out_dir),
            "WORKSPACE": ws_name,
            "PARAMS": dict(params or {}),
            "download_image": download_image,
            "download_table": download_table,
        }
        res = gee_runner.run_python(ee, code, timeout=timeout, namespace=ns)

    res["lang"] = lang
    if r and r.get("area_km2") is not None:
        res["aoi_area_km2"] = r["area_km2"]
    if saved_script:
        res["saved_script"] = saved_script
        res["note_script"] = (
            f"Tu codigo quedo guardado como '{saved_script['name']}.{saved_script['lang']}' en el editor de "
            "AtlasGeo (WebUI > Google Earth Engine). No esta en el Code Editor de Google: para eso, gee_push_script."
        )
    res["output_dir"] = str(out_dir)
    produced = sorted(p.name for p in out_dir.iterdir() if p.is_file())[:50]
    res["files_in_output_dir"] = produced
    if len(produced) > 2:
        res["hint_solo_resultados"] = (
            "Hay varios archivos en outputs/gee: GEE no tiene temporales, asi que descarga SOLO el resultado final "
            "(un .tif y/o un vector). Si alguno es intermedio, borralo con delete_file."
        )
    if res.get("task_ids"):
        res["note"] = (
            "Las exportaciones siguen en Google tras este turno: su estado se ve en la WebUI "
            "(Google Earth Engine > Exportaciones) o con gee_task_status."
        )
    return res
