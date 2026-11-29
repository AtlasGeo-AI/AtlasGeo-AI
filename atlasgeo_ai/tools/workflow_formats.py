# ==============================================================================
# SCRIPT_ID: workflow_formats
# DESCRIPTION: Lectura de los formatos NATIVOS de workflow de cada programa, sin abrirlo: Batch Process de
#   Metashape (.xml), modelo de QGIS (.model3), caja de herramientas de ArcGIS Pro (.atbx; la .tbx antigua es
#   binaria: se ejecuta pero no se leen sus pasos), modelo de ENVI Modeler (.model) y la receta propia de AtlasGeo
#   (.atlas.json, ver tools/recipes.py). Devuelve los pasos en orden de ejecucion, las entradas que pide y las
#   salidas, y valida lo que se puede comprobar antes de ejecutar.
# INPUTS: {"path": "str ruta del workflow", "parametros": "dict valores de entrada"}
# OUTPUTS: {"dict": "software, pasos, entradas, salidas, problemas"}
# DEPENDENCIES: [xml.etree, zipfile, json]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Iterator

from atlasgeo_ai.tools import recipes

WORKFLOW_EXTS = {".xml": "metashape", ".model3": "qgis", ".atbx": "arcgis", ".tbx": "arcgis", ".model": "envi",
                 ".json": "atlas"}
SOFTWARE = tuple(sorted(set(WORKFLOW_EXTS.values())))
# Patrones del explorador de archivos para elegir un workflow (*.xml;*.model3;...;*.atlas.json).
FILE_PATTERNS = ";".join(f"*{recipes.SUFFIX if software == 'atlas' else ext}" for ext, software in WORKFLOW_EXTS.items())
_SNIFF_BYTES = 4096
_OLE_MAGIC = b"\xd0\xcf\x11\xe0"            # .tbx antigua de ArcGIS (archivo compuesto OLE)
_QGIS_OPTIONAL_FLAG = 8                      # QgsProcessingParameterDefinition.FlagOptional
# Nodos de ENVI Modeler que el adaptador sabe ejecutar (el resto, p. ej. iteradores, quedan para ENVI).
ENVI_NODES = {"task", "inputparameters", "outputparameters", "view", "datamanager", "comment"}


class FormatError(ValueError):
    """El archivo no tiene el formato esperado (el mensaje va al usuario)."""


def software_of(path: str | Path) -> str | None:
    """Software del workflow segun extension y CONTENIDO (un .xml o .model cualquiera no es un workflow)."""
    path = Path(path)
    soft = WORKFLOW_EXTS.get(path.suffix.lower())
    if soft is None:
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read(_SNIFF_BYTES)
    except OSError:
        return None
    head = raw.decode("utf-8", "ignore")
    if soft == "metashape":
        return soft if "<batchjobs" in head else None
    if soft == "qgis":
        return soft if "<Option" in head else None
    if soft == "envi":
        return soft if "envimodel" in head else None
    if soft == "atlas":
        return soft if recipes.is_recipe(raw) else None
    if path.suffix.lower() == ".tbx":
        return soft if raw.startswith(_OLE_MAGIC) else None
    try:
        with zipfile.ZipFile(path) as z:
            return soft if "toolbox.content" in z.namelist() else None
    except (zipfile.BadZipFile, OSError):
        return None


def topo_order(deps: dict[str, set[str]]) -> list[str]:
    """Orden de ejecucion (dependencias primero, luego el orden del archivo). Lanza FormatError si hay ciclos."""
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        if state.get(node) == 2:
            return
        if state.get(node) == 1:
            raise FormatError(f"el workflow tiene una dependencia circular en '{node}'")
        state[node] = 1
        for dep in sorted(deps.get(node, ()), key=list(deps).index):
            visit(dep)
        state[node] = 2
        order.append(node)

    for node in deps:
        visit(node)
    return order


# ---- Metashape ------------------------------------------------------------------------------------------------
def _ms_param(el: ET.Element) -> Any:
    """Parametro del .xml: texto, o dict si tiene hijos (p. ej. <projection><crs>...</crs>...</projection>)."""
    children = list(el)
    if children:
        return {c.tag: _ms_param(c) for c in children}
    return (el.text or "").strip()


def metashape(path: Path) -> dict[str, Any]:
    """Pasos de un Batch Process: [{paso, target, params}] en orden + version de Metashape que lo guardo."""
    root = ET.parse(path).getroot()
    steps = [{"paso": job.get("name", ""), "target": job.get("target", "all"),
              "params": {child.tag: _ms_param(child) for child in job}}
             for job in root.findall("job")]
    return {"version_software": root.get("version"), "guarda_proyecto": root.get("save_project") == "true",
            "pasos": steps}


# ---- QGIS ------------------------------------------------------------------------------------------------------
def _qgis_option(el: ET.Element) -> Any:
    kind = el.get("type")
    if kind == "Map":
        return {c.get("name"): _qgis_option(c) for c in el.findall("Option")}
    if kind in ("List", "StringList"):
        return [_qgis_option(c) for c in el.findall("Option")]
    return el.get("value")


def _child_refs(value: Any) -> Iterator[str]:
    """`child_id` referenciados dentro de los parametros de un paso (salidas de otros pasos)."""
    if isinstance(value, dict):
        if isinstance(value.get("child_id"), str) and value["child_id"]:
            yield value["child_id"]
        for v in value.values():
            yield from _child_refs(v)
    elif isinstance(value, list):
        for v in value:
            yield from _child_refs(v)


def qgis(path: Path) -> dict[str, Any]:
    root = ET.parse(path).getroot()
    model = _qgis_option(root.find("Option") if root.tag != "Option" else root) or {}
    children = model.get("children") or {}
    deps: dict[str, set[str]] = {}
    for cid, child in children.items():
        refs = set(_child_refs(child.get("params"))) | set(_child_refs(child.get("dependencies")))
        refs |= {d for d in child.get("dependencies") or [] if isinstance(d, str)}
        deps[cid] = {r for r in refs if r in children and r != cid}
    pasos = [{"paso": children[c].get("alg_id") or "", "id": c, "descripcion": children[c].get("description") or "",
              "activo": str(children[c].get("active", "true")).lower() != "false"} for c in topo_order(deps)]
    entradas = []
    for name, d in (model.get("parameterDefinitions") or {}).items():
        d = d or {}
        try:
            optional = bool(int(d.get("flags") or 0) & _QGIS_OPTIONAL_FLAG)
        except (TypeError, ValueError):
            optional = False
        entradas.append({"nombre": d.get("name") or name, "tipo": d.get("parameter_type"),
                         "descripcion": d.get("description") or "", "opcional": optional})
    salidas = [{"nombre": out.get("name") or oname, "paso": cid}
               for cid, child in children.items() for oname, out in (child.get("outputs") or {}).items()
               if isinstance(out, dict)]
    return {"modelo": model.get("model_name"), "grupo": model.get("model_group"), "pasos": pasos,
            "entradas": entradas, "salidas": salidas}


# ---- ArcGIS Pro ------------------------------------------------------------------------------------------------
def _zip_json(z: zipfile.ZipFile, name: str) -> dict[str, Any]:
    try:
        data = json.loads(z.read(name).decode("utf-8-sig"))
    except KeyError:
        return {}
    except ValueError as exc:
        raise FormatError(f"{name} no es JSON valido: {exc}") from exc
    return data if isinstance(data, dict) else {}


def arcgis(path: Path) -> dict[str, Any]:
    """Herramientas de una caja .atbx: cada una es un paso ejecutable (modelos de ModelBuilder o scripts)."""
    if path.suffix.lower() == ".tbx":
        return {"pasos": [], "nota": "Caja .tbx antigua: AtlasGeo no lee sus pasos, pero ArcGIS Pro la ejecuta. "
                                     "Guardala como .atbx para ver sus herramientas y parametros."}
    with zipfile.ZipFile(path) as z:
        toolbox = _zip_json(z, "toolbox.content")
        pasos = []
        for toolset in (toolbox.get("toolsets") or {}).values():
            for entry in (toolset or {}).get("tools") or []:
                name, _, folder = str(entry).partition(":")
                folder = folder or f"{name}.tool"
                content = _zip_json(z, f"{folder}/tool.content")
                model = _zip_json(z, f"{folder}/tool.model")
                params = [{"nombre": pname, "direccion": p.get("direction", "in"),
                           "tipo": (p.get("datatype") or {}).get("type"), "opcional": p.get("type") == "optional",
                           "derivado": p.get("type") == "derived"}
                          for pname, p in (content.get("params") or {}).items() if isinstance(p, dict)]
                procesos = [p.get("system_tool") or p.get("title") or "" for p in model.get("processes") or []]
                pasos.append({"paso": name, "tipo": content.get("type"), "procesos": procesos, "params": params})
    return {"alias": toolbox.get("alias"), "pasos": pasos}


# ---- ENVI ------------------------------------------------------------------------------------------------------
def envi_model(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise FormatError(f"el modelo de ENVI no es JSON valido: {exc}") from exc
    if not isinstance(data, dict):
        raise FormatError("el modelo de ENVI no tiene nodos")
    return data


def envi(path: Path) -> dict[str, Any]:
    model = envi_model(path)
    nodes = {n.get("name"): n for n in model.get("nodes") or [] if isinstance(n, dict)}
    tasks = [name for name, n in nodes.items() if n.get("type") == "task"]
    deps = {t: {e.get("from_node") for e in model.get("edges") or []
                if e.get("to_node") == t and e.get("from_node") in tasks} for t in tasks}
    pasos = [{"paso": (nodes[t].get("envitask") or {}).get("name") or "", "nodo": t,
              "descripcion": nodes[t].get("display_name") or ""} for t in topo_order(deps)]
    entradas = [{"nombre": p.get("name"), "tipo": p.get("type"), "descripcion": p.get("description") or "",
                 "opcional": not p.get("required", True)}
                for n in nodes.values() if n.get("type") == "inputparameters" for p in n.get("parameters") or []]
    unsupported = sorted({str(n.get("type")) for n in nodes.values() if n.get("type") not in ENVI_NODES})
    return {"pasos": pasos, "entradas": entradas, "nodos_no_soportados": unsupported}


READERS = {"metashape": metashape, "qgis": qgis, "arcgis": arcgis, "envi": envi, "atlas": recipes.read}


def read(path: str | Path, software: str) -> dict[str, Any]:
    """Pasos, entradas y salidas del workflow; con `error_lectura` si el archivo esta danado."""
    try:
        return READERS[software](Path(path))
    except (ET.ParseError, OSError, zipfile.BadZipFile, FormatError, recipes.RecipeError, KeyError) as exc:
        return {"pasos": [], "error_lectura": f"{type(exc).__name__}: {exc}"[:200]}


def validate(info: dict[str, Any], parametros: dict[str, Any] | None = None,
             herramienta: str | None = None) -> dict[str, Any]:
    """Lo comprobable antes de ejecutar un workflow de QGIS, ArcGIS Pro o ENVI (Metashape tiene su validacion de
    orden y dependencias contra el proyecto): que se pueda leer, que tenga pasos, las entradas obligatorias y, en
    ArcGIS, que herramienta de la caja ejecutar."""
    software = info.get("software")
    given = {str(k).lower() for k in (parametros or {})}
    problemas: list[str] = []
    avisos: list[str] = []
    if info.get("error_lectura"):
        problemas.append(f"No se pudo leer el archivo: {info['error_lectura']}")
    pasos = info.get("pasos") or []
    if software == "arcgis":
        names = [p["paso"] for p in pasos]
        if names and herramienta and herramienta not in names:
            problemas.append(f"La caja no tiene la herramienta '{herramienta}'; tiene: {names}.")
        elif len(names) > 1 and not herramienta:
            problemas.append(f"La caja tiene varias herramientas: indica herramienta, una de {names}.")
        tool = next((p for p in pasos if p["paso"] == (herramienta or (names[0] if len(names) == 1 else None))), None)
        required = [p["nombre"] for p in (tool or {}).get("params", [])
                    if p.get("direccion", "in") == "in" and not p.get("opcional") and not p.get("derivado")]
        if not pasos and not info.get("nota"):
            problemas.append("La caja no tiene herramientas.")
        if info.get("nota"):
            avisos.append(info["nota"])
    else:
        if not pasos:
            problemas.append("El workflow no tiene pasos.")
        required = [e["nombre"] for e in info.get("entradas") or [] if not e.get("opcional") and e.get("nombre")]
        inactive = [p["paso"] for p in pasos if p.get("activo") is False]
        if inactive:
            avisos.append(f"Pasos desactivados en el modelo (no se ejecutan): {inactive}.")
    for node in info.get("nodos_no_soportados") or []:
        problemas.append(f"El modelo usa nodos '{node}' que AtlasGeo no ejecuta: correlo en ENVI Modeler.")
    faltan = [r for r in required if str(r).lower() not in given]
    if faltan:
        problemas.append(f"Faltan entradas obligatorias en parametros: {faltan}.")
    return {"valido": not problemas, "problemas": problemas, "avisos": avisos,
            "pasos": [p["paso"] for p in pasos], "entradas_obligatorias": required}
