"""Tools de AtlasGeo-AI para Metashape (corre DENTRO de Metashape, Python 3.9; no importa atlasgeo_ai).

Una tool es un ``.py`` en ``<perfil AtlasGeo>/tools/metashape/`` con UNA clase llamada como el archivo, con
``label``, ``description``, ``parameters`` (lista de {name, type, description, default?}) y
``execute(self, ctx, params)``; ``ctx`` da ``Metashape``, ``doc``, ``chunk`` y ``progress(pct)``. Metashape no tiene
caja de herramientas: las tools aparecen en el menu AtlasGeo-AI > Tools y AtlasGeo las ejecuta con la operacion
``run_atlas_tool``. Un archivo roto se salta (``load_tools`` devuelve su motivo).
"""

from __future__ import annotations

import importlib.util
import inspect
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

TOOLS_SUBDIR = ("tools", "metashape")
REQUIRED_MEMBERS = ("parameters", "execute")
TYPES = {"str": str, "path": str, "int": int, "float": float, "bool": bool}


def tools_folder() -> Path:
    """Misma regla que atlasgeo_ai.paths.tools_dir('metashape'): ATLASGEO_HOME o ~/.atlasgeo."""
    home = os.environ.get("ATLASGEO_HOME", "").strip()
    return (Path(home).expanduser() if home else Path.home() / ".atlasgeo").joinpath(*TOOLS_SUBDIR)


def load_tool(path: Path) -> Tuple[Optional[type], Optional[str]]:
    """(clase, None) si el archivo define una tool valida; (None, motivo) si no."""
    keep_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True        # sin __pycache__ dentro de la carpeta de tools del usuario
    try:
        spec = importlib.util.spec_from_file_location("atlasgeoai_tool_" + path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - un archivo roto se informa, no rompe el resto
        return None, "no se pudo importar: {}: {}".format(type(exc).__name__, exc)
    finally:
        sys.dont_write_bytecode = keep_bytecode
    tool = getattr(module, path.stem, None)
    if not inspect.isclass(tool):
        return None, "debe definir una clase llamada como el archivo: {}".format(path.stem)
    missing = [m for m in REQUIRED_MEMBERS if not hasattr(tool, m)]
    if missing:
        return None, "a la clase {} le falta: {}".format(path.stem, ", ".join(missing))
    bad = [p.get("name") for p in tool.parameters if p.get("type", "str") not in TYPES]
    if bad:
        return None, "tipo de parametro no valido en {} (usa {})".format(bad, sorted(TYPES))
    return tool, None


def load_tools(folder: Path) -> Tuple[List[type], Dict[str, str]]:
    """Tools validas de la carpeta y los archivos con error: ([clases], {archivo: motivo})."""
    tools, errors = [], {}
    for path in sorted(Path(folder).glob("*.py")) if Path(folder).is_dir() else []:
        tool, error = load_tool(path)
        if error:
            errors[path.name] = error
        else:
            tools.append(tool)
    return tools, errors


def writes(tool: type) -> bool:
    """La tool modifica el proyecto (por defecto si): solo entonces se guarda al terminar."""
    return bool(getattr(tool, "writes", True))


def describe(tool: type) -> Dict[str, Any]:
    """Ficha de la tool: lo que AtlasGeo guarda para listarla y buscarla."""
    return {"name": tool.__name__, "display_name": getattr(tool, "label", tool.__name__),
            "group": getattr(tool, "group", "") or "",
            "description": getattr(tool, "description", "") or getattr(tool, "label", tool.__name__),
            "parameters": [{"name": p["name"], "type": p.get("type", "str"), "description": p.get("description", ""),
                            "optional": "default" in p} for p in tool.parameters]}


def menu_group(tool: type) -> str:
    """Submenu de la tool dentro de AtlasGeo-AI > Tools ("" si no tiene grupo; AtlasGeo lo valido al guardarla)."""
    return str(getattr(tool, "group", "") or "").strip()


def resolve_params(tool: type, values: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[str]]:
    """Valores finales (con los por defecto y convertidos a su tipo) o el motivo por el que no valen."""
    declared = {p["name"]: p for p in tool.parameters}
    unknown = sorted(set(values) - set(declared))
    missing = [n for n, p in declared.items() if n not in values and "default" not in p]
    if unknown or missing:
        return {}, "parametros incompletos o desconocidos: faltan {}, sobran {}; acepta {}".format(
            missing, unknown, describe(tool)["parameters"])
    final = {}
    for name, spec in declared.items():
        value = values.get(name, spec.get("default"))
        try:
            final[name] = _cast(value, spec.get("type", "str"))
        except (TypeError, ValueError):
            return {}, "el parametro {} debe ser {}: {!r}".format(name, spec.get("type", "str"), value)
    return final, None


TRUE_WORDS = ("true", "1", "si", "sí", "yes")
FALSE_WORDS = ("false", "0", "no", "")


def _cast(value: Any, kind: str) -> Any:
    """Valor convertido a su tipo; los booleanos escritos como texto (dialogo del menu) se leen como palabra."""
    target = TYPES[kind]
    if value is None or isinstance(value, target):
        return value
    if target is bool:
        word = str(value).strip().lower()
        if word not in TRUE_WORDS + FALSE_WORDS:
            raise ValueError(word)
        return word in TRUE_WORDS
    return target(value)


class ToolContext(object):
    """Lo que recibe ``execute``: el modulo Metashape, el documento, el chunk y el progreso (0-100)."""

    def __init__(self, Metashape: Any, doc: Any, chunk: Any, progress: Callable[[float], None]) -> None:
        self.Metashape = Metashape
        self.doc = doc
        self.chunk = chunk
        self.progress = progress


def execute(tool: type, ctx: ToolContext, values: Dict[str, Any]) -> Any:
    """Ejecuta la tool con sus parametros ya resueltos (lanza ValueError si no valen)."""
    params, problem = resolve_params(tool, values)
    if problem:
        raise ValueError(problem)
    return tool().execute(ctx, params)
