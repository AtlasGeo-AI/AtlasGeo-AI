"""envi_run_model: ejecuta un modelo de ENVI Modeler (.model) TAL CUAL. Cada nodo `task` es una ENVITask; las
aristas pasan la salida de una tarea a la entrada de la siguiente y las del nodo de entradas toman los valores del
usuario. Las salidas de las tareas finales se guardan en `output_dir`; las intermedias quedan en temporales de ENVI.
Los nodos de vista se muestran al terminar; iteradores y agregadores no se ejecutan aqui (se rechazan)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results
from atlasgeo_ai.builtin_mcps.envi.idl.codegen import RASTER_LIKE, norm_type
from atlasgeo_ai.builtin_mcps.envi.ops import code, display
from atlasgeo_ai.builtin_mcps.envi.ops.tasks import OUTPUTS_SUBDIR, _direction, _key, _output_uri_params, _Rejected
from atlasgeo_ai.builtin_mcps.envi.session import manager
from atlasgeo_ai.tools import workflow_formats as formats

log = get_logger("envi-mcp", server_name="envi")


def _input_nodes(nodes: dict[str, dict[str, Any]]) -> set[str]:
    return {name for name, n in nodes.items() if n.get("type") == "inputparameters"}


def _first_input_dir(params: dict[str, Any]) -> Path | None:
    for value in params.values():
        for v in value if isinstance(value, (list, tuple)) else [value]:
            if isinstance(v, str) and Path(v).is_file():
                return Path(v).resolve().parent
    return None


def model_body(model: dict[str, Any], params: dict[str, Any], cat: dict[str, dict[str, Any]], out_root: Path,
               stem: str, overwrite: bool) -> tuple[list[str], list[str]]:
    """Sentencias IDL del modelo y rutas de las salidas finales. Lanza _Rejected si algo no se puede ejecutar."""
    nodes = {n.get("name"): n for n in model.get("nodes") or [] if isinstance(n, dict)}
    unsupported = sorted({str(n.get("type")) for n in nodes.values() if n.get("type") not in formats.ENVI_NODES})
    if unsupported:
        raise _Rejected(f"El modelo usa nodos {unsupported} que AtlasGeo no ejecuta: correlo en ENVI Modeler.")
    edges = [e for e in model.get("edges") or [] if isinstance(e, dict)]
    tasks = [name for name, n in nodes.items() if n.get("type") == "task"]
    if not tasks:
        raise _Rejected("El modelo no tiene tareas.")
    deps = {t: {e.get("from_node") for e in edges if e.get("to_node") == t and e.get("from_node") in tasks}
            for t in tasks}
    try:
        order = formats.topo_order(deps)
    except formats.FormatError as exc:
        raise _Rejected(str(exc)) from exc
    inputs = _input_nodes(nodes)
    given = {str(k).lower(): v for k, v in (params or {}).items()}
    feeds = {e.get("from_node") for e in edges if e.get("to_node") in tasks}
    var = {t: f"t{i + 1}" for i, t in enumerate(order)}
    body: list[str] = []
    outputs: list[str] = []
    used: set[str] = set()
    for t in order:
        name = (nodes[t].get("envitask") or {}).get("name") or ""
        task = cat.get(name.lower())
        if task is None:
            raise _Rejected(f"La tarea '{name}' del nodo {t} no existe en este ENVI.")
        defs = {_key(p): p for p in task["parameters"]}
        v = var[t]
        assigned: dict[str, Any] = {}
        body.append(f"{v} = ENVITask({codegen.q(task['name'])})")
        for pname, value in (nodes[t].get("static_input") or {}).items():
            p = defs.get(str(pname).lower())
            expr = codegen.idl_input(p["type"], value) if p else None
            if expr is None:
                raise _Rejected(f"Valor fijo '{pname}' del nodo {t} no se puede pasar desde aqui.")
            body.append(f"{v}.{p['name']} = {expr}")
            assigned[_key(p)] = value
        for e in (e for e in edges if e.get("to_node") == t):
            src = e.get("from_node")
            for fparam, tparam in zip(e.get("from_parameters") or [], e.get("to_parameters") or []):
                p = defs.get(str(tparam).lower())
                if p is None:
                    raise _Rejected(f"La tarea {task['name']} no tiene el parametro '{tparam}'.")
                if src in var:
                    body.append(f"{v}.{p['name']} = {var[src]}.{str(fparam).upper()}")
                    assigned[_key(p)] = True
                elif src in inputs:
                    key = str(fparam).lower()
                    if key not in given:
                        raise _Rejected(f"Falta la entrada '{fparam}' en params.")
                    if norm_type(p["type"]) in RASTER_LIKE:
                        for item in given[key] if isinstance(given[key], (list, tuple)) else [given[key]]:
                            if not Path(str(item)).exists():
                                raise _Rejected(f"No existe la entrada '{fparam}': {item}")
                    try:
                        expr = codegen.idl_input(p["type"], given[key])
                    except ValueError as exc:
                        raise _Rejected(f"Parametro no valido: {exc}") from exc
                    if expr is None:
                        raise _Rejected(f"El tipo '{p['type']}' de '{tparam}' no se puede pasar desde aqui.")
                    body.append(f"{v}.{p['name']} = {expr}")
                    assigned[_key(p)] = given[key]
                    used.add(key)
        if t not in feeds:                    # tarea final: sus salidas se guardan en output_dir
            for p in _output_uri_params(task, assigned):
                target = out_root / f"{stem}_{t}_{_key(p).replace('output_', '').replace('_uri', '')}.dat"
                if target.exists() and not overwrite:
                    raise _Rejected(f"La salida ya existe: {target}. Usa overwrite=true u otra output_dir.")
                body.append(f"{v}.{p['name']} = {codegen.path_lit(target)}")
                outputs.append(str(target))
        body.append(f"{v}.Execute")
        if t not in feeds:
            body.append(f"t = {v}")
            for p in task["parameters"]:
                if _direction(p) == "OUTPUT":
                    body += codegen.idl_output_lines(p["name"], p["type"])
    unknown = sorted(set(given) - used)
    if unknown:
        raise _Rejected(f"El modelo no tiene las entradas {unknown}.")
    return body, outputs


def run_model_impl(model: str, params: dict[str, Any] | None, *, output_dir: str | None = None,
                   overwrite: bool = False, timeout: float = 3600.0, show: bool = True) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    path = Path(model)
    if not path.is_file() or formats.software_of(path) != "envi":
        return {"error": f"No es un modelo de ENVI Modeler (.model): {model}"}
    try:
        data = formats.envi_model(path)
        first = _first_input_dir(params or {})
        out_root = Path(output_dir) if output_dir else (
            first / OUTPUTS_SUBDIR if first else Path(tempfile.gettempdir()) / "atlasgeo_envi")
        body, finals = model_body(data, params or {}, catalog.catalog(str(exe)), out_root, path.stem, overwrite)
    except (_Rejected, formats.FormatError) as exc:
        return {"error": str(exc)}
    out_root.mkdir(parents=True, exist_ok=True)
    code.reset_code_calls()
    log.info("envi_run_model %s (%d sentencias)", path.name, len(body))
    res = manager.run_body(exe, body, timeout)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = results.parse_lines(res["lines"])
    if error or not done:
        return {"status": "error", "model": path.name, "error": error or "ENVI termino sin completar el modelo.",
                "elapsed_s": res["elapsed_s"]}
    result = {"status": "ok", "model": path.name, "outputs": outputs, "salidas": finals, "elapsed_s": res["elapsed_s"]}
    if show and manager.persistent():
        display.show_into(result, results.output_rasters(outputs))
    return result
