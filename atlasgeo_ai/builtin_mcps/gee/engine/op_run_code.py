"""Logica de gee_run_code."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, exporter, regions
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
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
    capture: tuple[str, ...] = (),
    export: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ejecuta codigo GEE. `capture`: variables del script (Python) que se devuelven como objetos en
    `res['captured']` (para gee_preview); no se serializan. `export`: si trae `destination`, al terminar se exporta
    lo que el script dejo en EXPORT (Python o JavaScript) con esos datos (engine/exporter.py), sin calcular dos veces."""
    reused_id = ""
    edit_id = ""
    factory = False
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
        if gee_recipes.is_factory(edit_id):
            return {"error": f"'{edit_id}' es una receta de fabrica y no se edita: usala con `params` o guarda tu "
                             "version con otro script_id."}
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
        factory = bool(saved.get("factory"))
    if not str(code or "").strip():
        return {"error": "code vacio."}
    lang = (lang or "").strip().lower() or gee_recipes.script_lang()
    lang = {"python": "py", "javascript": "js", "both": "py", "ambos": "py"}.get(lang, lang)
    if lang not in ("py", "js"):
        return {"error": "lang debe ser py o js."}
    pref = gee_recipes.script_lang()
    # El LLM escribe en el lenguaje que eligio el usuario (no se traduce); las recetas de fabrica no las escribe el LLM.
    if pref in ("py", "js") and lang != pref and not factory:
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

    aoi = dataset.geometry(ee, r["geometry"]) if r else None
    ctx = exporter.ExportContext(ee, out_dir, ws_name, gee_auth.project_id(), aoi, (r or {}).get("bbox"))
    wants_export = bool(export and str(export.get("destination") or "").strip())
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
            cards=dataset.run_code_cards(ee, code, params),
            index_exprs=dataset.index_expressions(),
            export_config=exporter.js_config(gee_auth.project_id(), ws_name, (r or {}).get("bbox")),
            capture_export=wants_export,
        )
        result_obj = _from_js_export(ee, res.pop("export_object", None))
    else:
        exports: list[dict[str, Any]] = []

        def atlas_export(obj: Any, name: str, destination: str = "auto", format: str = "", scale: Any = None,
                         crs: str = "", region: Any = None, drive_folder: str = "", bucket: str = "",
                         asset_id: str = "", overwrite: bool = False) -> dict[str, Any]:
            out = exporter.export(ctx, obj, name, destination, format, scale, crs, region, drive_folder, bucket,
                                  asset_id, overwrite)
            exports.append(out)
            return out

        def download_image(image: Any, filename: str, scale: float = 30.0, region: Any = None,
                           crs: str = "") -> dict[str, Any]:
            """Compatibilidad con scripts guardados: GeoTIFF al workspace (equivale a gee.export local tif)."""
            return atlas_export(image, filename, "local", "tif", scale, crs, region, overwrite=True)

        def download_table(fc: Any, filename: str, fmt: str = "GeoJSON") -> dict[str, Any]:
            """Compatibilidad con scripts guardados: vector al workspace (equivale a gee.export local)."""
            return atlas_export(fc, filename, "local", fmt, overwrite=True)

        ns: dict[str, Any] = {
            "AOI": aoi,
            "OUTPUT_DIR": str(out_dir),
            "WORKSPACE": ws_name,
            "PARAMS": dict(params or {}),
            "download_image": download_image,
            "download_table": download_table,
            "gee": dataset.helpers(ee, aoi, export=atlas_export),
        }
        wanted = tuple(dict.fromkeys(capture + ((EXPORT_VARIABLE,) if wants_export else ())))
        res = gee_runner.run_python(ee, code, timeout=timeout, namespace=ns, capture=wanted)
        captured = res.get("captured") or {}
        result_obj = captured.get(EXPORT_VARIABLE)
        if EXPORT_VARIABLE not in capture:
            captured.pop(EXPORT_VARIABLE, None)
            if not captured:
                res.pop("captured", None)
        if ns["gee"].warnings:
            res["warnings"] = list(ns["gee"].warnings)
        if exports:
            res["exports"] = exports
    if wants_export and not res.get("error"):
        _export_result(ctx, res, result_obj, export, reused_id or edit_id)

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


EXPORT_VARIABLE = "EXPORT"
DEFAULT_EXPORT_NAME = "resultado_gee"
PACKED_DICT = "dict"


def _from_js_export(ee: Any, packed: dict[str, Any] | None) -> Any:
    """EXPORT del JavaScript: llega serializado (el grafo de Earth Engine, no pixeles) y se reconstruye aqui.
    Un diccionario {nombre: resultado} vuelve como dict de objetos."""
    if not packed:
        return None
    if packed.get("kind") == PACKED_DICT:
        return {key: _from_js_export(ee, item) for key, item in (packed.get("items") or {}).items()}
    if not packed.get("json"):
        return None
    obj = ee.deserializer.fromJSON(packed["json"])
    return ee.Image(obj) if packed.get("kind") == "image" else ee.FeatureCollection(obj)


def _export_one(ctx: Any, obj: Any, export: dict[str, Any], name: str, fmt: str, asset_id: str) -> dict[str, Any]:
    """Exporta un resultado; el fallo vuelve como {'error': ...} para no perder los que si salieron."""
    try:
        return exporter.export(ctx, obj, name, export["destination"], fmt, export.get("scale"), export.get("crs", ""),
                               None, export.get("drive_folder", ""), export.get("bucket", ""), asset_id,
                               bool(export.get("overwrite")))
    except exporter.ExportError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"error": gee_auth._explain(str(exc))}


def _export_result(ctx: Any, res: dict[str, Any], obj: Any, export: dict[str, Any], script_name: str) -> None:
    """Exporta lo que el script dejo en EXPORT con los datos de la seccion Exportar. EXPORT puede ser un resultado o
    un diccionario {nombre: resultado}: cada entrada sale como su propio archivo, con su nombre. Un fallo marca el paso."""
    if obj is None or (isinstance(obj, dict) and not obj):
        res["error"] = (f"Pediste exportar el resultado, pero el script no dejo nada en la variable {EXPORT_VARIABLE}: "
                        f"asigna ahi la imagen o la tabla final ({EXPORT_VARIABLE} = ...) o un diccionario "
                        f"{{nombre: resultado}} para varios archivos.")
        return
    base = str(export.get("name") or "").strip()
    if not isinstance(obj, dict):
        out = _export_one(ctx, obj, export, base or script_name or DEFAULT_EXPORT_NAME, export.get("format", ""),
                          export.get("asset_id", ""))
        if out.get("error"):
            res["error"] = f"El script corrio bien pero no se pudo exportar: {out['error']}"
        else:
            res["export"] = out
        return
    files: dict[str, Any] = {}
    asset_base = str(export.get("asset_id") or "").strip()
    for key, item in obj.items():
        key = str(key)
        try:
            fmt = exporter.fitting_format(ctx, item, export.get("format", ""))
        except exporter.ExportError as exc:
            files[key] = {"error": str(exc)}
            continue
        files[key] = _export_one(ctx, item, export, f"{base}_{key}" if base else key, fmt,
                                 f"{asset_base}_{key}" if asset_base else "")
    res["export"] = {"files": files, "count": len(files)}
    failed = [k for k, v in files.items() if v.get("error")]
    if failed:
        res["error"] = (f"El script corrio bien pero no se pudo exportar {', '.join(failed)}: "
                        + "; ".join(f"{k}: {files[k]['error']}" for k in failed))
