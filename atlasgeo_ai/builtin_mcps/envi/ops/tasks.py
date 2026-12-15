"""run_envi_task: valida los parametros contra el .task, protege los originales y ejecuta la tarea nativa."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results
from atlasgeo_ai.builtin_mcps.envi.idl.codegen import PATH_TYPES, RASTER_LIKE, URI_TYPES, norm_type
from atlasgeo_ai.builtin_mcps.envi.ops import code, display
from atlasgeo_ai.builtin_mcps.envi.session import manager

log = logging.getLogger(__name__)

OUTPUTS_SUBDIR = "envi_outputs"          # salidas por defecto: <carpeta de la primera entrada>/envi_outputs
WORKSPACE_OUTPUTS = ("outputs", "envi")  # ...o <workspace>/outputs/envi si la tarea no tiene entradas de archivo
_OUTPUT_NAME_RE = re.compile(r"(OUTPUT|OUT_)")   # solo para tareas sin `uri_param` en su .task


def default_out_root(first_input: Path | None) -> Path:
    """Carpeta de salida cuando no se indica `output_dir`: junto a la primera entrada o, si la tarea no tiene entradas
    de archivo, `outputs/envi` del workspace en foco (los productos nunca van a la carpeta temporal del sistema)."""
    if first_input is not None:
        return first_input / OUTPUTS_SUBDIR
    from atlasgeo_ai.workspaces.workspace import focus_workspace, workspace_root

    name = focus_workspace()
    if not name:
        raise _Rejected("La tarea no tiene entradas de archivo y no hay un workspace activo: indica output_dir o "
                        "elige un workspace (workspace_select).")
    try:
        return workspace_root(name).joinpath(*WORKSPACE_OUTPUTS)
    except KeyError as exc:
        raise _Rejected(f"El workspace '{name}' no esta registrado: indica output_dir.") from exc


class _Rejected(Exception):
    """Validacion fallida: el mensaje va tal cual al usuario y no se ejecuta nada."""


def _direction(p: dict[str, Any]) -> str:
    return str(p.get("direction", "INPUT")).upper()


def _key(p: dict[str, Any]) -> str:
    return str(p["name"]).lower()


def _items(val: Any) -> list[Any]:
    return list(val) if isinstance(val, (list, tuple)) else [val]


def _norm_path(v: Any) -> str | None:
    try:
        return os.path.normcase(str(Path(str(v)).resolve()))
    except (OSError, ValueError):
        return None


def _validate(task: dict[str, Any], given: dict[str, Any], defs: dict[str, dict[str, Any]]) -> None:
    unknown = sorted(set(given) - set(defs))
    if unknown:
        raise _Rejected(f"Parametros desconocidos: {unknown}. Valida con get_envi_task_details('{task['name']}').")
    missing = [p["name"] for p in task["parameters"]
               if p.get("required") and _direction(p) == "INPUT" and _key(p) not in given and "default" not in p]
    if missing:
        raise _Rejected(f"Faltan parametros requeridos: {missing}.")


def _input_folder(given: dict[str, Any], defs: dict[str, dict[str, Any]]) -> Path | None:
    """Comprueba que existan los rasters/vectores de entrada y devuelve la carpeta del primero."""
    first: Path | None = None
    for key, val in given.items():
        if norm_type(defs[key]["type"]) in RASTER_LIKE:
            for v in _items(val):
                if not Path(str(v)).exists():
                    raise _Rejected(f"No existe la entrada '{key}': {v}")
                first = first or Path(str(v)).resolve().parent
    return first


def _output_uri_params(task: dict[str, Any], given: dict[str, Any]) -> list[dict[str, Any]]:
    """Parametros *_URI que fijan donde se escribe una salida y que hay que rellenar/validar.

    El .task enlaza cada salida con su URI (`uri_param`). Solo se rellena la de las salidas obligatorias: en las
    opcionales (p. ej. SetRasterMetadata reescribe la cabecera del mismo archivo) ENVI rechaza que se fije
    ("can not be manually set"), salvo que el usuario la de."""
    params = task["parameters"]
    links = {str(p["uri_param"]).lower(): p for p in params if _direction(p) == "OUTPUT" and p.get("uri_param")}
    selected = []
    for p in params:
        if norm_type(p["type"]) not in URI_TYPES or _direction(p) != "INPUT" or p.get("hidden"):
            continue
        out = links.get(_key(p))
        if out is not None:
            if out.get("required", False) or _key(p) in given:
                selected.append(p)
        elif not links and _OUTPUT_NAME_RE.search(str(p["name"]).upper()):
            selected.append(p)
    return selected


def _assign_outputs(task: dict[str, Any], given: dict[str, Any], uri_params: list[dict[str, Any]],
                    out_root: Path, overwrite: bool) -> None:
    for p in uri_params:
        key = _key(p)
        if key not in given:
            base = f"{task['name']}_{key.replace('output_', '').replace('_uri', '')}"
            cand, n = out_root / f"{base}.dat", 1
            while cand.exists() and manager.persistent():  # la sesion mantiene abiertas las salidas previas
                n += 1
                cand = out_root / f"{base}_{n}.dat"
            given[key] = str(cand)
        target = Path(str(given[key]))
        if target.exists() and not overwrite:
            raise _Rejected(f"La salida ya existe: {target}. Usa overwrite=true o cambia la ruta.")
        target.parent.mkdir(parents=True, exist_ok=True)


def _protect_inputs(given: dict[str, Any], defs: dict[str, dict[str, Any]], uri_params: list[dict[str, Any]]) -> None:
    """Regla 3.2: una salida nunca puede apuntar a un archivo de entrada (ni siquiera con overwrite=true)."""
    out_keys = {_key(p) for p in uri_params}
    inputs = {n for key, val in given.items()
              if norm_type(defs[key]["type"]) in PATH_TYPES and key not in out_keys
              for n in (_norm_path(v) for v in _items(val)) if n}
    for p in uri_params:
        target = given[_key(p)]
        if _norm_path(target) in inputs:
            raise _Rejected(f"La salida '{p['name']}' apunta a un archivo de entrada ({target}): "
                            "elige otra ruta (no se sobrescriben los originales).")


def _task_body(task: dict[str, Any], given: dict[str, Any], defs: dict[str, dict[str, Any]]) -> list[str]:
    try:
        body = [f"t = ENVITask({codegen.q(task['name'])})"]
        for key, val in given.items():
            expr = codegen.idl_input(defs[key]["type"], val)
            if expr is None:
                raise _Rejected(f"El tipo '{defs[key]['type']}' del parametro '{defs[key]['name']}' no se puede pasar "
                                "desde aqui; usa run_idl_code.")
            body.append(f"t.{defs[key]['name']} = {expr}")
    except ValueError as exc:
        raise _Rejected(f"Parametro no valido: {exc}") from exc
    body.append("t.Execute")
    for p in task["parameters"]:
        if _direction(p) == "OUTPUT":
            body += codegen.idl_output_lines(p["name"], p["type"])
    return body


def run_task_impl(task_name: str, params: dict[str, Any] | None, *, output_dir: str | None = None,
                  overwrite: bool = False, timeout: float = 900.0, show: bool = True) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    task = catalog.catalog(str(exe)).get(task_name.strip().lower())
    if task is None:
        return {"error": f"Tarea '{task_name}' no encontrada. Usa search_envi_tasks."}
    given = {str(k).lower(): v for k, v in (params or {}).items()}
    defs = {_key(p): p for p in task["parameters"]}
    try:
        _validate(task, given, defs)
        first_input = _input_folder(given, defs)
        out_root = Path(output_dir) if output_dir else default_out_root(first_input)
        uri_params = _output_uri_params(task, given)
        _assign_outputs(task, given, uri_params, out_root, overwrite)
        _protect_inputs(given, defs, uri_params)
        body = _task_body(task, given, defs)
    except _Rejected as exc:
        return {"error": str(exc)}

    code.reset_code_calls()   # se uso una tarea nativa: el contador de "programando" vuelve a cero
    log.info("run_envi_task %s params=%s", task["name"], list(given))
    res = manager.run_body(exe, body, timeout)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = results.parse_lines(res["lines"])
    if error or not done:
        log.error("%s fallo: %s", task["name"], error)
        return {"status": "error", "task_name": task["name"], "error": error or "ENVI termino sin completar la tarea.",
                "elapsed_s": res["elapsed_s"]}
    result = {"status": "ok", "task_name": task["name"], "outputs": outputs, "elapsed_s": res["elapsed_s"]}
    if show and manager.persistent():
        display.show_into(result, results.output_rasters(outputs))
    return result
