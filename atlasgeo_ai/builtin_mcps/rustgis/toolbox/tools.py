# ==============================================================================
# SCRIPT_ID: rustgis_toolbox_tools
# DESCRIPTION: Forma de una tool de AtlasGeo-AI para RustGIS: un .py con UNA clase llamada como el archivo, con
#   label, description, parameters (lista de {name, kind, label?, description?, default?, choices?, extensions?})
#   y execute(self, ctx, params). `kind` es un tipo de parametro de RustGIS (capa, campo, numero, texto...). Carga
#   las tools, describe su ficha y resuelve los valores de una ejecucion.
# INPUTS: {"path": "Path del .py de la tool", "values": "dict parametros recibidos"}
# OUTPUTS: {"tool": "clase", "card": "dict ficha", "params": "dict valores finales"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import importlib.util
import inspect
import sys
from pathlib import Path
from typing import Any

REQUIRED_MEMBERS = ("parameters", "execute")
# Tipos de parametro de RustGIS -> tipo Python del valor que recibe la tool. Las capas llegan por su NOMBRE (sus
# entidades estan en ctx.layers) y un archivo por su ruta.
LAYER_KINDS = ("layer", "vectorLayer", "polygonLayer", "pointLayer")
KINDS: dict[str, type] = {**{k: str for k in LAYER_KINDS}, "field": str, "numericField": str, "number": float,
                          "text": str, "choice": str, "bool": bool, "file": str}
TRUE_WORDS = ("true", "1", "si", "sí", "yes")
FALSE_WORDS = ("false", "0", "no", "")


def load_tool(path: Path) -> tuple[type | None, str | None]:
    """(clase, None) si el archivo define una tool valida; (None, motivo) si no."""
    keep_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True        # sin __pycache__ dentro de la carpeta del plugin
    try:
        spec = importlib.util.spec_from_file_location("atlasgeoai_rustgis_tool_" + path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - un archivo roto se informa, no rompe el resto
        return None, f"no se pudo importar: {type(exc).__name__}: {exc}"
    finally:
        sys.dont_write_bytecode = keep_bytecode
    tool = getattr(module, path.stem, None)
    if not inspect.isclass(tool):
        return None, f"debe definir una clase llamada como el archivo: {path.stem}"
    missing = [m for m in REQUIRED_MEMBERS if not hasattr(tool, m)]
    if missing:
        return None, f"a la clase {path.stem} le falta: {', '.join(missing)}"
    return tool, parameters_problem(tool)


def parameters_problem(tool: type) -> str | None:
    """Motivo por el que los parametros declarados no valen (tipo desconocido, choice sin opciones...)."""
    names = [p.get("name") for p in tool.parameters]
    if len(set(names)) != len(names) or not all(isinstance(n, str) and n for n in names):
        return "cada parametro necesita un `name` unico"
    for p in tool.parameters:
        kind = p.get("kind")
        if kind not in KINDS:
            return f"tipo de parametro no valido en {p['name']}: {kind!r} (usa {sorted(KINDS)})"
        if kind == "choice" and not p.get("choices"):
            return f"el parametro {p['name']} es choice: indica sus opciones en `choices`"
    return None


def load_tools(folder: Path) -> tuple[list[type], dict[str, str]]:
    """Tools validas de la carpeta y los archivos con error: ([clases], {archivo: motivo})."""
    tools, errors = [], {}
    for path in sorted(Path(folder).glob("*.py")) if Path(folder).is_dir() else []:
        if path.name == "main.py":                     # el lanzador del plugin, no una tool
            continue
        tool, error = load_tool(path)
        if error:
            errors[path.name] = error
        else:
            tools.append(tool)
    return tools, errors


def label(tool: type) -> str:
    return getattr(tool, "label", "") or tool.__name__


def describe(tool: type) -> dict[str, Any]:
    """Ficha de la tool: lo que AtlasGeo guarda para listarla y buscarla."""
    return {"name": tool.__name__, "display_name": label(tool), "group": getattr(tool, "group", "") or "",
            "description": getattr(tool, "description", "") or label(tool),
            "parameters": [{"name": p["name"], "type": p["kind"], "description": p.get("description", ""),
                            "optional": "default" in p or not p.get("required", True)} for p in tool.parameters]}


def resolve_params(tool: type, values: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Valores finales (con los por defecto y convertidos a su tipo) o el motivo por el que no valen."""
    declared = {p["name"]: p for p in tool.parameters}
    unknown = sorted(set(values) - set(declared))
    missing = [n for n, p in declared.items()
               if values.get(n) in (None, "") and "default" not in p and p.get("required", True)]
    if unknown or missing:
        return {}, (f"parametros incompletos o desconocidos: faltan {missing}, sobran {unknown}; "
                    f"acepta {describe(tool)['parameters']}")
    final = {}
    for name, spec in declared.items():
        value = values.get(name)
        if value in (None, ""):
            value = spec.get("default")
        try:
            final[name] = _cast(value, spec["kind"])
        except (TypeError, ValueError):
            return {}, f"el parametro {name} debe ser {spec['kind']}: {value!r}"
        if spec["kind"] == "choice" and final[name] is not None and final[name] not in spec["choices"]:
            return {}, f"el parametro {name} debe ser una de {spec['choices']}: {value!r}"
    return final, None


def _cast(value: Any, kind: str) -> Any:
    """Valor convertido a su tipo; los booleanos escritos como texto se leen como palabra."""
    target = KINDS[kind]
    if value is None or isinstance(value, target):
        return value
    if target is bool:
        word = str(value).strip().lower()
        if word not in TRUE_WORDS + FALSE_WORDS:
            raise ValueError(word)
        return word in TRUE_WORDS
    return target(value)
