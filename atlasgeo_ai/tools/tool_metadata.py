# ==============================================================================
# SCRIPT_ID: tools_tool_metadata
# DESCRIPTION: Lo que dice una tool de la caja AtlasGeo-AI de si misma, leido del codigo SIN ejecutarlo: descripcion,
#   tags y version. Cada programa los declara en su lugar natural (QGIS: shortHelpString() y tags(); ArcGIS Pro: self.X
#   en __init__; Metashape y RustGIS: atributos de la clase) y AtlasGeo los lee igual en todos. Es lo que el cerebro
#   compara con la tarea: lo escribe quien crea la tool (el LLM o el usuario) y AtlasGeo nunca lo reescribe.
# INPUTS: {"code": "str codigo de la tool", "name": "str nombre de la tool"}
# OUTPUTS: {"dict": "{description: str, tags: list[str], version: str} (vacios si no se declaran)",
#           "operations": "list[str] algoritmos nativos que llama (tags deducidos, solo si faltan los del usuario)"}
# DEPENDENCIES: [tools.tool_parameters]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import re
from typing import Any

from atlasgeo_ai.tools.tool_parameters import tool_class

# Metodo de QGIS o atributo (de la clase o self.X en __init__) que declara cada dato.
_METHODS = {"description": "shortHelpString", "tags": "tags"}
_FIELDS = ("description", "tags", "version")
_TRANSLATE = ("tr", "translate")           # self.tr("texto") de QGIS: vale el texto
# Algoritmos nativos que llama la tool: processing.run("native:buffer") en QGIS, arcpy.analysis.Buffer en ArcGIS Pro.
_QGIS_ALGORITHM = re.compile(r"""processing\.run(?:AndLoadResults)?\(\s*["']([a-z0-9_]+:[a-z0-9_]+)["']""", re.IGNORECASE)
_ARCPY_TOOL = re.compile(r"\barcpy\.(analysis|management|conversion|cartography|sa|ia|na|da|ddd|edit|stats|"
                         r"geocoding|lr|spatial)\.([A-Za-z][A-Za-z0-9]+)\(")
# Utilidades que usan casi todas las tools (leer, copiar, crear un campo): no dicen lo que la tool hace.
_PLUMBING = {"getcount", "exists", "describe", "delete", "copyfeatures", "copyrows", "addfield", "makefeaturelayer",
             "maketableview", "searchcursor", "updatecursor", "insertcursor", "native:savefeatures", "native:fieldcalculator", "native:refactorfields"}
OPERATIONS_MAX = 8


def _literal(node: ast.AST | None) -> Any:
    """Valor de un nodo sin ejecutar: literal, self.tr('texto') o lista de ellos; None si se calcula en ejecucion."""
    if isinstance(node, ast.Call) and (getattr(node.func, "attr", None) or getattr(node.func, "id", None)) in _TRANSLATE:
        return _literal(node.args[-1]) if node.args else None
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [_literal(item) for item in node.elts]
        return items if all(isinstance(i, str) for i in items) else None
    try:
        return ast.literal_eval(node) if node is not None else None
    except ValueError:
        return None


def _returned(method: ast.FunctionDef) -> Any:
    return next((_literal(n.value) for n in ast.walk(method) if isinstance(n, ast.Return)), None)


def _assigned(cls: ast.ClassDef) -> dict[str, Any]:
    """Atributos de la clase (`tags = [...]`) y de la instancia en __init__ (`self.tags = [...]`)."""
    found: dict[str, Any] = {}
    init = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
    for node in [*cls.body, *(init.body if init else [])]:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            key = (getattr(target, "id", None) or (getattr(target, "attr", None)
                                                   if getattr(getattr(target, "value", None), "id", None) == "self" else None) or "").lower()
            if key in _FIELDS:
                found[key] = _literal(node.value)
    return found


def read(code: str, name: str) -> dict[str, Any]:
    """Descripcion, tags y version declarados en la tool; lo que no se declara (o no es literal) queda vacio."""
    out: dict[str, Any] = {"description": "", "tags": [], "version": ""}
    try:
        cls = tool_class(ast.parse(code), name)
    except SyntaxError:
        return out
    if cls is None:
        return out
    values = _assigned(cls)
    methods = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
    for field, method in _METHODS.items():
        if method in methods:
            values[field] = _returned(methods[method])
    if isinstance(values.get("description"), str):
        out["description"] = " ".join(values["description"].split())
    if isinstance(values.get("tags"), list):
        out["tags"] = list(dict.fromkeys(t.strip().lower() for t in values["tags"] if t.strip()))
    if isinstance(values.get("version"), (str, int, float)):
        out["version"] = str(values["version"]).strip()
    return out


def operations(code: str) -> list[str]:
    """Algoritmos nativos que llama la tool, en el orden en que aparecen (sin utilidades como GetCount o AddField):
    dicen lo que la tool HACE aunque su descripcion no lo diga."""
    found = [m.group(1).lower() for m in _QGIS_ALGORITHM.finditer(code or "")]
    found += [f"{m.group(1)}.{m.group(2)}".lower() for m in _ARCPY_TOOL.finditer(code or "")
              if m.group(2).lower() not in _PLUMBING]
    return [op for op in dict.fromkeys(found) if op not in _PLUMBING][:OPERATIONS_MAX]
