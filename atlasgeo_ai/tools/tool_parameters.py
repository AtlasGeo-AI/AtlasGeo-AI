# ==============================================================================
# SCRIPT_ID: tools_tool_parameters
# DESCRIPTION: Estandar de parametros de una tool de la caja AtlasGeo-AI: cada programa los declara de UNA forma fija
#   que AtlasGeo lee del codigo SIN ejecutarlo (QGIS: QgsProcessingParameterX en initAlgorithm; ArcGIS Pro:
#   arcpy.Parameter en getParameterInfo; Metashape y RustGIS: la lista `parameters`). Con eso propone los datos de
#   prueba al importar una tool; una tool cuyos parametros no se pueden leer no sigue el estandar y no se guarda.
# INPUTS: {"code": "str codigo de la tool", "name": "str nombre de la tool", "server": "str programa"}
# OUTPUTS: {"list[dict]": "parametros de entrada {name, kind, label, description, required, data, default?}"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
from typing import Any

# Como se declara cada parametro en cada programa (lo que se muestra cuando una tool no sigue el estandar).
STANDARD = {
    "qgis": "en initAlgorithm, self.addParameter(QgsProcessingParameterX('INPUT', 'Descripcion')) con el nombre como "
            "texto o como constante de la clase (INPUT = 'INPUT')",
    "arcgispro": "en getParameterInfo, arcpy.Parameter(name='in_features', displayName='...', datatype='...', "
                 "parameterType='Required', direction='Input') con name como texto",
    "metashape": "parameters = [{'name': 'umbral', 'type': 'float', 'description': '...'}] escrita como lista literal",
    "rustgis": "parameters = [{'name': 'capa', 'kind': 'layer', 'label': '...'}] escrita como lista literal",
}
# Tipos de parametro que son un DATO (capa, tabla o archivo): se eligen de un archivo o de una base registrada.
_DATA_KINDS = {"layer", "vectorLayer", "polygonLayer", "pointLayer", "file", "path"}
_QGIS_DATA = ("FeatureSource", "VectorLayer", "RasterLayer", "MapLayer", "MeshLayer", "PointCloudLayer", "File")
_QGIS_OUTPUT = ("Sink", "Destination")              # salidas: en la prueba se escriben en una capa temporal
_ARCGIS_DATA = ("GPFeatureLayer", "DEFeatureClass", "GPRasterLayer", "DERasterDataset", "DEFile", "GPLayer", "DETable",
                "GPTableView", "DEShapeFile", "DEWorkspace", "DEFolder", "GPLasDatasetLayer", "DELasDataset")


class Unreadable(ValueError):
    """Un parametro declarado de una forma que no se puede leer sin ejecutar el codigo."""


def _param(name: str, kind: str, label: str = "", description: str = "", required: bool = True,
           data: bool = False, **default: Any) -> dict[str, Any]:
    return {"name": name, "kind": kind, "label": label or name, "description": description, "required": required,
            "data": data, **default}


def _value(node: ast.AST | None, constants: dict[str, Any]) -> Any:
    """Valor de un argumento sin ejecutar: literal o constante de la clase (`self.INPUT` -> "INPUT")."""
    if node is None:
        return None
    if isinstance(node, ast.Attribute) and node.attr in constants:
        return constants[node.attr]
    try:
        return ast.literal_eval(node)
    except ValueError:
        return None


def _literal(node: ast.Assign) -> list[dict[str, Any]]:
    """Metashape y RustGIS: `parameters = [{name, kind|type, ...}]`."""
    try:
        declared = ast.literal_eval(node.value)
    except ValueError as exc:
        raise Unreadable("la lista `parameters` no es literal") from exc
    if not isinstance(declared, list) or not all(isinstance(p, dict) and p.get("name") for p in declared):
        raise Unreadable("cada elemento de `parameters` es un dict con `name`")
    return [_param(p["name"], str(p.get("kind") or p.get("type") or ""), p.get("label", ""), p.get("description", ""),
                   "default" not in p and p.get("required", True), data=str(p.get("kind") or p.get("type")) in _DATA_KINDS,
                   **({"default": p["default"]} if "default" in p else {}))
            for p in declared]


def _qgis(cls: ast.ClassDef, constants: dict[str, Any]) -> list[dict[str, Any]]:
    """QGIS: `QgsProcessingParameterX(nombre, descripcion, ..., optional=..., defaultValue=...)`."""
    found = []
    for node in ast.walk(cls):
        func = node.func if isinstance(node, ast.Call) else None
        kind = getattr(func, "attr", None) or getattr(func, "id", None) or ""
        if not kind.startswith("QgsProcessingParameter") or kind.endswith(_QGIS_OUTPUT):
            continue
        kind = kind.removeprefix("QgsProcessingParameter")
        kw = {k.arg: k.value for k in node.keywords}
        name = _value(node.args[0] if node.args else kw.get("name"), constants)
        if not isinstance(name, str):
            raise Unreadable(f"un QgsProcessingParameter{kind} tiene un nombre que no es texto ni constante")
        label = _value(node.args[1] if len(node.args) > 1 else kw.get("description"), constants)
        default = _value(kw.get("defaultValue"), constants)
        optional = bool(_value(kw.get("optional"), constants)) or default is not None
        found.append(_param(name, kind, label or "", required=not optional, data=kind.endswith(_QGIS_DATA),
                            **({"default": default} if default is not None else {})))
    return found


def _arcgis(cls: ast.ClassDef) -> list[dict[str, Any]]:
    """ArcGIS Pro: `arcpy.Parameter(name=..., displayName=..., parameterType=..., direction=..., datatype=...)`."""
    found = []
    for node in ast.walk(cls):
        func = node.func if isinstance(node, ast.Call) else None
        if (getattr(func, "attr", None) or getattr(func, "id", None)) != "Parameter":
            continue
        kw = {k.arg: _value(k.value, {}) for k in node.keywords}
        if not isinstance(kw.get("name"), str):
            raise Unreadable("un arcpy.Parameter tiene `name` que no es texto")
        if kw.get("direction") == "Output" or kw.get("parameterType") == "Derived":
            continue
        datatype = kw.get("datatype")
        datatype = datatype[0] if isinstance(datatype, list) and datatype else datatype
        found.append(_param(kw["name"], str(datatype or ""), kw.get("displayName") or "",
                            required=kw.get("parameterType", "Required") == "Required",
                            data=str(datatype) in _ARCGIS_DATA))
    return found


def _tool_class(tree: ast.Module, name: str) -> ast.ClassDef | None:
    """La clase de la tool: la que se llama como ella, la que hereda de QgsProcessingAlgorithm o la unica."""
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    by_name = next((c for c in classes if c.name == name), None)
    by_base = next((c for c in classes if any("QgsProcessingAlgorithm" in ast.unparse(b) for b in c.bases)), None)
    return by_name or by_base or (classes[0] if len(classes) == 1 else None)


def read(code: str, name: str) -> list[dict[str, Any]]:
    """Parametros de entrada de la tool, leidos del codigo sin ejecutarlo (las salidas no se piden: en la prueba van
    a una capa temporal). Lanza Unreadable si no siguen el estandar."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise Unreadable(f"el codigo no es Python valido (linea {exc.lineno})") from exc
    cls = _tool_class(tree, name)
    if cls is None:
        raise Unreadable(f"no hay una clase llamada {name}")
    for node in cls.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "parameters" for t in node.targets):
            return _literal(node)
    constants = {t.id: n.value.value for n in cls.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                 for t in n.targets if isinstance(t, ast.Name)}
    return _qgis(cls, constants) or _arcgis(cls)


def name_problem(code: str, name: str, server: str) -> str | None:
    """El nombre de la tool es el del archivo: en QGIS lo devuelve name(); en los demas programas, la clase se llama
    igual. Por que no coincide (None si coincide o si no se puede saber sin ejecutar)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    if server != "qgis":
        if any(c.name == name for c in classes):
            return None
        found = ", ".join(c.name for c in classes) or "ninguna"
        return (f"La clase de la tool debe llamarse como el archivo ({name}); el archivo define: {found}. Renombra "
                "la clase o el archivo para que coincidan.")
    cls = _tool_class(tree, name)
    method = next((n for n in (cls.body if cls else []) if isinstance(n, ast.FunctionDef) and n.name == "name"), None)
    returned = next((_value(n.value, {}) for n in ast.walk(method) if isinstance(n, ast.Return)), None) if method else None
    if not isinstance(returned, str) or returned == name:
        return None
    return (f"name() devuelve '{returned}' y el archivo se llama '{name}.py': en QGIS deben coincidir. Para una tool "
            f"nueva, cambia name() a '{name}'; para reemplazar la que ya existe, renombra el archivo a "
            f"'{returned}.py' y marca reemplazar.")


def standard_problem(code: str, name: str, server: str) -> str | None:
    """Por que los parametros de la tool no siguen el estandar de su programa (None si lo siguen)."""
    try:
        read(code, name)
    except Unreadable as exc:
        return (f"AtlasGeo no puede leer los parametros de la tool ({exc}). Declaralos con la forma estandar de "
                f"{server}: {STANDARD.get(server, 'la de su plantilla')}.")
    return None
