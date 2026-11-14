"""run_envi_task: valida los parametros contra el .task, protege los originales y ejecuta la tarea nativa."""

from __future__ import annotations

import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results
from atlasgeo_ai.builtin_mcps.envi.idl.codegen import PATH_TYPES, RASTER_LIKE, URI_TYPES, norm_type
from atlasgeo_ai.builtin_mcps.envi.ops import code, display
from atlasgeo_ai.builtin_mcps.envi.session import manager

log = get_logger("envi-mcp", server_name="envi")


def _direction(p: dict[str, Any]) -> str:
    return str(p.get("direction", "INPUT")).upper()


def _items(val: Any) -> list[Any]:
    return list(val) if isinstance(val, (list, tuple)) else [val]


def _norm_path(v: Any) -> str | None:
    try:
        return os.path.normcase(str(Path(str(v)).resolve()))
    except (OSError, ValueError):
        return None


def run_task_impl(task_name: str, params: dict[str, Any] | None, output_dir: str | None, overwrite: bool,
                  timeout: float, show: bool = True) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    task = catalog.catalog(str(exe)).get(task_name.strip().lower())
    if task is None:
        return {"error": f"Tarea '{task_name}' no encontrada. Usa search_envi_tasks."}
    given = {str(k).lower(): v for k, v in (params or {}).items()}
    defs = {str(p["name"]).lower(): p for p in task["parameters"]}

    unknown = sorted(set(given) - set(defs))
    if unknown:
        return {"error": f"Parametros desconocidos: {unknown}. Valida con get_envi_task_details('{task['name']}')."}
    missing = [p["name"] for p in task["parameters"]
               if p.get("required") and _direction(p) == "INPUT" and str(p["name"]).lower() not in given and "default" not in p]
    if missing:
        return {"error": f"Faltan parametros requeridos: {missing}."}

    # Entradas: existen los archivos; salidas: no sobrescribir originales (Regla 3.2).
    first_input_dir: Path | None = None
    for key, val in given.items():
        if norm_type(defs[key]["type"]) in RASTER_LIKE:
            for v in _items(val):
                if not Path(str(v)).exists():
                    return {"error": f"No existe la entrada '{key}': {v}"}
                first_input_dir = first_input_dir or Path(str(v)).resolve().parent

    out_root = Path(output_dir) if output_dir else (
        first_input_dir / "envi_outputs" if first_input_dir else Path(tempfile.gettempdir()) / "atlasgeo_envi")
    # Salidas opcionales (p. ej. SetRasterMetadata reescribe la cabecera del mismo archivo): ENVI rechaza que se fije
    # su URI ("can not be manually set"), asi que solo se autoasigna la de las salidas obligatorias.
    optional_uris = {str(p.get("uri_param", "")).lower() for p in task["parameters"]
                     if _direction(p) == "OUTPUT" and not p.get("required", False)}
    uri_params = [p for p in task["parameters"]
                  if norm_type(p["type"]) in URI_TYPES and _direction(p) == "INPUT"
                  and re.search(r"(OUTPUT|OUT_)", str(p["name"]).upper()) and not p.get("hidden")
                  and (str(p["name"]).lower() not in optional_uris or str(p["name"]).lower() in given)]
    uri_keys = {str(p["name"]).lower() for p in uri_params}
    for p in uri_params:
        key = str(p["name"]).lower()
        if key not in given:
            base = f"{task['name']}_{p['name'].lower().replace('output_', '').replace('_uri', '')}"
            cand, n = out_root / f"{base}.dat", 1
            while cand.exists() and manager.persistent():  # la sesion mantiene abiertas las salidas previas
                n += 1
                cand = out_root / f"{base}_{n}.dat"
            given[key] = str(cand)
        target = Path(str(given[key]))
        if target.exists() and not overwrite:
            return {"error": f"La salida ya existe: {target}. Usa overwrite=true o cambia la ruta."}
        target.parent.mkdir(parents=True, exist_ok=True)

    # Regla 3.2: una salida nunca puede apuntar a un archivo de entrada (ni siquiera con overwrite=true).
    inputs = {n for key, val in given.items()
              if norm_type(defs[key]["type"]) in PATH_TYPES and key not in uri_keys
              for n in (_norm_path(v) for v in _items(val)) if n}
    for p in uri_params:
        tgt = _norm_path(given[str(p["name"]).lower()])
        if tgt and tgt in inputs:
            return {"error": f"La salida '{p['name']}' apunta a un archivo de entrada ({given[str(p['name']).lower()]}): "
                             "elige otra ruta (no se sobrescriben los originales)."}

    try:
        body = [f"  t = ENVITask({codegen.q(task['name'])})"]
        for key, val in given.items():
            expr = codegen.idl_input(defs[key]["type"], val)
            if expr is None:
                return {"error": f"El tipo '{defs[key]['type']}' del parametro '{defs[key]['name']}' no se puede pasar "
                                 "desde aqui; usa run_idl_code."}
            body.append(f"  t.{defs[key]['name']} = {expr}")
    except ValueError as exc:
        return {"error": f"Parametro no valido: {exc}"}
    body.append("  t.Execute")
    for p in task["parameters"]:
        if _direction(p) == "OUTPUT":
            body += codegen.idl_output_lines(p["name"], p["type"])
    code.CODE_CALLS["n"] = 0   # se uso una tarea nativa: el contador de "programando" vuelve a cero
    log.info(f"[envi] run_envi_task {task['name']} params={list(given)}")
    res = manager.run_body(exe, f"req_{uuid.uuid4().hex[:10]}", body, timeout)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = results.parse_lines(res["lines"])
    if error or not done:
        log.error(f"[envi] {task['name']} fallo: {error}")
        return {"status": "error", "task_name": task["name"], "error": error or "ENVI termino sin completar la tarea.",
                "elapsed_s": res["elapsed_s"]}
    result = {"status": "ok", "task_name": task["name"], "outputs": outputs, "elapsed_s": res["elapsed_s"]}
    if show and manager.persistent():
        display.show_into(result, results.output_rasters(outputs))
    return result
