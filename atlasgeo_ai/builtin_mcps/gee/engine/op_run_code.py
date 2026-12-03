"""Logica de gee_run_code: ejecuta codigo GEE sin guardarlo en local. Lo reutilizable son los scripts del
repositorio del Code Editor del usuario (se leen de ahi con su ruta, como en el editor de la WebUI)."""

from __future__ import annotations

import time
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, exporter, regions
from atlasgeo_ai.builtin_mcps.gee.engine.regions import _resolve_region
from atlasgeo_ai.tools import gee_auth, gee_brain, gee_lib, gee_recipes, gee_running, gee_runner, gee_scripts_repo


def _stored_code(ee: Any, script_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """Codigo ya guardado por su id: script de uno de tus repositorios del Code Editor (`<repo>/<carpeta>/<nombre>`)."""
    try:
        repo, rel = gee_scripts_repo.resolve_ref(ee, script_id)
        code = gee_scripts_repo.read_file(ee, repo, rel)
    except Exception as exc:  # noqa: BLE001 - referencia invalida o sin red: se explica
        return None, f"{exc} (gee_list_code_editor_scripts lista lo que hay)"
    if code is None:
        return None, (f"No existe {rel} en {repo} (gee_list_code_editor_scripts('{script_id.rsplit('/', 1)[0]}') "
                      "lista sus scripts).")
    return {"name": f"{repo.rsplit('/', 1)[1]}/{rel}", "lang": "js", "code": code}, None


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
    capture: tuple[str, ...] = (),
    export: dict[str, Any] | None = None,
    script_name: str = "",
    record: bool = False,
) -> dict[str, Any]:
    """Ejecuta codigo GEE sin guardarlo en local. `script_id` ejecuta un script del repositorio
    del Code Editor (sin reenviar el codigo); con `code` y edit=true, si corre bien, se sube corregido a esa ruta del
    repositorio. `capture`: variables que se devuelven como objetos en `res['captured']` (Python: cualquiera;
    JavaScript: solo EXPORT), sin serializar. `export`: si trae `destination`, al terminar se exporta lo que el script
    dejo en EXPORT (engine/exporter.py), sin calcular dos veces. Codigo nuevo: queda en un temporal mientras corre y, si
    es JavaScript y corre bien, se sube en segundo plano a `script_name` (<repo>/<carpeta>/<nombre>; sin el no se sube).
    `record`: es una corrida de gee_run_code (no una vista previa ni una exportacion): si el script estaba guardado,
    deja su linaje y, si falla, su error en el cerebro."""
    if params is not None and not isinstance(params, dict):
        return {"error": "params debe ser un objeto {nombre: valor}."}
    sid = str(script_id or "").strip()
    stored = False                       # el codigo ya estaba guardado: no lo escribio el LLM ahora
    edit_target = ""
    if sid and str(code or "").strip():
        if not edit:
            return {"error": "pasa `code` o `script_id`, no los dos. Para cambiar el area, fechas, nubes o umbrales "
                             "reutiliza el script con `params` y `region`. Solo si el PROCESO tiene un error, repite "
                             "con edit=true: si corre bien se sube corregido a tu Code Editor."}
        edit_target, sid, lang = sid, "", "js"
    ee, err = ee_session._get_ee()
    if err:
        return {"error": err}
    if sid:
        saved, err = _stored_code(ee, sid)
        if err:
            return {"error": err}
        code, lang, stored = saved["code"], saved["lang"], True
    if not str(code or "").strip():
        return {"error": "code vacio."}
    lang = (lang or "").strip().lower() or gee_recipes.script_lang()
    lang = {"python": "py", "javascript": "js", "both": "py", "ambos": "py"}.get(lang, lang)
    if lang not in ("py", "js"):
        return {"error": "lang debe ser py o js."}
    pref = gee_recipes.script_lang()
    # El LLM escribe en el lenguaje que eligio el usuario (no se traduce); el codigo guardado no lo escribe el LLM y
    # un script del Code Editor que se corrige sigue siendo JavaScript.
    if pref in ("py", "js") and lang != pref and not (stored or edit_target):
        names = {"py": "Python", "js": "JavaScript"}
        return {"error": f"El usuario eligio {names[pref]} en la WebUI (Google Earth Engine > Codigo) y es obligatorio "
                         f"respetarlo: escribe el codigo en {names[pref]} (lang='{pref}' o sin lang). No lo cambies a {names[lang]}.",
                "required_lang": pref}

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
    name = gee_running.temp_name(script_name or edit_target, ws_name)
    out_dir = ws_root / "outputs" / "gee"
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout = gee_runner.clamp_timeout(timeout)
    aoi = dataset.geometry(ee, r["geometry"]) if r else None
    ctx = exporter.ExportContext(ee, out_dir, ws_name, gee_auth.project_id(), aoi, (r or {}).get("bbox"))
    wants_export = bool(export and str(export.get("destination") or "").strip())
    if wants_export and not export.get("scale") and (params or {}).get(SCALE_PARAM):
        export = {**export, "scale": params[SCALE_PARAM]}     # la resolucion que eligio el usuario para sus productos
    wants_capture = EXPORT_VARIABLE in capture
    # Codigo nuevo: en un temporal (lo muestra el editor de la WebUI) hasta que empiece la siguiente corrida.
    started = time.monotonic()
    running = None if stored else gee_running.start(code, lang, name)
    try:
        if lang == "js":
            try:
                token = ee_session._access_token(ee)
            except Exception as exc:  # noqa: BLE001
                return {"error": f"No se pudo obtener el token de Google: {gee_auth._explain(str(exc))}"}
            modules, err = gee_lib.resolve(code, lambda repo, rel: gee_scripts_repo.read_file(ee, repo, rel))
            if err:
                return {"error": err}
            res = gee_runner.run_js(
                code,
                access_token=token,
                project=str(gee_auth.status().get("project") or ""),
                timeout=timeout,
                aoi_geojson=(r or {}).get("geometry"),
                output_dir=str(out_dir),
                params=params or {},
                modules=modules,
                capture_export=wants_export or wants_capture,
            )
            result_obj = _from_js_export(ee, res.pop("export_object", None))
            export_vis = res.pop("export_vis", None)
            if wants_capture and not res.get("error"):
                res["captured"] = {EXPORT_VARIABLE: result_obj}
                if export_vis:
                    res["export_vis"] = export_vis       # la vista previa se pinta como el Map.addLayer del script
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
            _export_result(ctx, res, result_obj, export, sid)
    finally:
        gee_running.finish(running)

    res["lang"] = lang
    if r and r.get("area_km2") is not None:
        res["aoi_area_km2"] = r["area_km2"]
    if res.get("eval_errors") and (edit_target or not stored):
        # Un print que Google no pudo evaluar es un error del script aunque el resto corriera: asi no se sube.
        res["pushed"] = {"status": "skipped", "reason": EVAL_ERRORS_NOT_SAVED}
    elif edit_target and not res.get("error"):
        problem = gee_running.helpers_problem(code)
        res["pushed"] = ({"status": "skipped", "reason": f"No se subio al Code Editor: {problem}."} if problem else
                         gee_running.upload(ee, edit_target, gee_running.portable(code, params), overwrite=True))
    elif not stored and not res.get("error"):
        if lang == "js":
            res["saved_script"] = gee_running.push_in_background(ee, script_name, code, params)
        else:
            res["note_script"] = PY_NOT_SAVED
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
    if record and stored:
        failure = res.get("error") or "; ".join(res.get("eval_errors") or []) or None
        run_params = {**(params or {}), "region": (r or {}).get("name") or region or bbox}
        duration = time.monotonic() - started
        gee_scripts_repo.remember(lambda: gee_brain.record_run(saved["name"], ok=failure is None, params=run_params,
                                                               error=failure, duration_s=duration))
    return res


EXPORT_VARIABLE = "EXPORT"
SCALE_PARAM = "scale"                    # PARAMS.scale: resolucion de los productos (m)
DEFAULT_EXPORT_NAME = "resultado_gee"
PY_NOT_SAVED = "Este codigo no se guardo: el Code Editor solo admite JavaScript."
EVAL_ERRORS_NOT_SAVED = ("No se subio al Code Editor: Google no pudo evaluar parte del script (eval_errors). "
                         "Corrigelo y vuelve a correrlo.")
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
