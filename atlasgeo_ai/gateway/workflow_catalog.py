# ==============================================================================
# SCRIPT_ID: gateway_workflow_catalog
# DESCRIPTION: Lo que el editor visual de workflows (WebUI, otro proceso) le pide al daemon del gateway:
#   - catalog: todas las herramientas conectadas (salvo las prohibidas en una receta) con su esquema completo y los
#     campos que devuelven cuando se conocen (tools/tool_outputs.py);
#   - algorithms: busca los algoritmos de UNA herramienta (QGIS, ENVI, GeoLibre de RustGIS o arcpy) en su programa
#     (solo lectura) para la lista desplegable del editor;
#   - describe: los parametros de un algoritmo de QGIS, una tarea de ENVI o una herramienta de GeoLibre (RustGIS),
#     consultados al programa conectado (solo lectura) y normalizados a un mismo formato para el formulario
#     (marcando las entradas de datos y los parametros de CRS);
#   - run_recipe: lanza una receta de AtlasGeo en un workspace (con esa sesion). La lanza el usuario, asi que no
#     aplica la compuerta de confirmacion tras un fallo, que es para el LLM.
# INPUTS: {"router": "Router del gateway"}
# OUTPUTS: {"dict": "catalogo / parametros normalizados / job lanzado"}
# DEPENDENCIES: [tools.tool_outputs, tools.recipes, gateway.local_tools, gateway.session]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from atlasgeo_ai.tools.recipe_data import CRS_ARGS
from atlasgeo_ai.tools.recipes import FORBIDDEN_TOOLS
from atlasgeo_ai.tools.tool_outputs import PROCESSING_TOOLS

# Herramientas que ejecutan un algoritmo/tarea/comando de su programa: argumento con su nombre (`id_arg`, en arcpy
# junto con `group_arg`) y argumento-objeto con sus parametros. El nombre se elige de una lista y debe ser texto fijo.
# `optional`: el nombre puede quedar vacio (gee_export/gee_preview tambien aceptan `source` en vez de una receta).
ALGORITHM_ARGS: dict[str, dict[str, Any]] = {
    "run_processing": {"id_arg": "algorithm", "object_arg": "parameter"},
    "run_envi_task": {"id_arg": "task_name", "object_arg": "params"},
    "rustgis_run_tool": {"id_arg": "tool", "object_arg": "params"},
    "rustgis_run_command": {"id_arg": "command", "object_arg": "params"},
    "run_arcpy_tool": {"id_arg": "tool_name", "group_arg": "toolbox", "object_arg": "params"},
    "gee_export": {"id_arg": "script_id", "object_arg": "params", "optional": True},
    "gee_preview": {"id_arg": "script_id", "object_arg": "params", "optional": True},
}
# Recetas GEE (de fabrica y del usuario): se listan y se describen con la misma tool del servidor GEE.
_GEE_RECIPE_TOOLS = ("gee_export", "gee_preview")
# tool de la receta -> (tool que describe los parametros de su algoritmo, argumento con el nombre)
DESCRIBERS = {
    "run_processing": ("get_algorithm_details", "alg_id"),
    "run_envi_task": ("get_envi_task_details", "task_name"),
    "rustgis_run_tool": ("rustgis_describe_tool", "tool"),
    "rustgis_run_command": ("rustgis_search_commands", "query"),
    **{tool: ("gee_list_recipes", "name") for tool in _GEE_RECIPE_TOOLS},
}
# tool de la receta -> (tool que busca sus algoritmos, argumento de la busqueda)
SEARCHERS = {
    "run_processing": ("search_geoprocessing_tools", "query"),
    "run_envi_task": ("search_envi_tasks", "query"),
    "rustgis_run_tool": ("rustgis_search_tools", "query"),
    "rustgis_run_command": ("rustgis_search_commands", "query"),
    "run_arcpy_tool": ("search_arcpy_tools", "query"),
    **{tool: ("gee_list_recipes", "query") for tool in _GEE_RECIPE_TOOLS},
}
# Listas de objetos cuyo esquema no dice sus campos (`list[dict]`): campos de cada elemento para el editor.
LIST_ITEMS: dict[str, dict[str, list[str]]] = {
    "load_layers": {"items": ["path", "name"]},
    "export_layers_to_gpkg": {"items": ["path", "name"]},
    "db_save_layers": {"layers": ["path", "name"]},
}
# Tipos de parametro que son una capa o archivo de entrada.
_QGIS_INPUTS = {"source", "raster", "vector", "multilayer", "mesh", "pointcloud", "layer", "vectortile", "annotation"}
# Salidas de QGIS (rutas a escribir): en el formulario van como texto.
_QGIS_OUTPUTS = {"sink", "vectordestination", "rasterdestination", "filedestination", "folderdestination",
                 "pointclouddestination", "vectortiledestination"}


def catalog(router: Any) -> dict[str, Any]:
    schemas = getattr(router, "_schemas", {})
    routes = getattr(router, "routes", {})
    servers: dict[str, list[dict[str, Any]]] = {}
    # TODAS las tools del gateway, salvo las que una receta no admite (codigo libre, borrado, cambio de workspace).
    for name in sorted(routes):
        if name in FORBIDDEN_TOOLS:
            continue
        meta = PROCESSING_TOOLS.get(name) or {"fields": [], "job": False}
        tool = schemas.get(name)
        server = routes[name]
        servers.setdefault(server, []).append({
            "name": name,
            "description": " ".join(((tool.description if tool is not None else "") or "").split())[:600],
            "schema": (tool.inputSchema if tool is not None else None) or {"type": "object", "properties": {}},
            "fields": meta["fields"],
            "job": meta["job"],
            **({"dynamic": dynamic_of(name)} if name in ALGORITHM_ARGS else {}),
            **({"crs_arg": CRS_ARGS[name][0]} if name in CRS_ARGS else {}),
            **({"list_items": LIST_ITEMS[name]} if name in LIST_ITEMS else {}),
        })
    return {"servers": [{"server": s, "tools": servers[s]} for s in sorted(servers)],
            "total": sum(len(v) for v in servers.values())}


def dynamic_of(name: str) -> dict[str, Any]:
    spec = {k: v for k, v in ALGORITHM_ARGS[name].items() if k != "optional"}
    return {**spec, "describe": name in DESCRIBERS, "search": name in SEARCHERS}


def algorithm_problems(recipe: dict[str, Any]) -> list[str]:
    """El algoritmo, tarea o comando de un paso debe ser texto fijo: una referencia `${...}` le pasaria el resultado
    de otro paso (un objeto) y el programa lo rechazaria al ejecutar."""
    problems: list[str] = []
    for n, step in enumerate(recipe.get("steps") or [], 1):
        spec = ALGORITHM_ARGS.get(step.get("tool")) if isinstance(step, dict) else None
        if not spec:
            continue
        args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
        for key in (spec["id_arg"], spec.get("group_arg")):
            value = args.get(key) if key else None
            if key and spec.get("optional") and value in (None, ""):
                continue
            if key and (not isinstance(value, str) or not value.strip() or "${" in value):
                problems.append(f"paso {n} ({step.get('id')}): '{key}' debe ser el nombre fijo del algoritmo o "
                                "comando (eligelo de la lista), no un valor vacio ni el resultado de otro paso.")
    return problems


def _type_from(text: str) -> str:
    t = (text or "").lower()
    if any(k in t for k in ("bool",)):
        return "boolean"
    if any(k in t for k in ("double", "float", "number", "real")):
        return "number"
    if any(k in t for k in ("int", "long", "byte", "uint")):
        return "integer"
    return "string"


def _split_top(text: str) -> list[str]:
    """Separa por comas de primer nivel (fuera de comillas, corchetes, llaves y parentesis)."""
    parts, depth, quoted, escaped, start = [], 0, False, False, 0
    for i, ch in enumerate(text):
        if quoted:
            escaped = ch == "\\" and not escaped
            if ch == '"' and not escaped:
                quoted = False
            continue
        if ch == '"':
            quoted = True
        elif ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _command_params(command_id: str, signature: str) -> list[dict[str, Any]]:
    """Firma de un comando de RustGIS (`{"path": string, "name"?: text, "mode"?: "a"|"b"}`) -> parametros."""
    body = str(signature or "").strip()
    if body.startswith("{") and body.endswith("}"):
        body = body[1:-1]
    writes = any(k in command_id.lower() for k in ("export", "save"))
    params = []
    for entry in _split_top(body):
        m = re.match(r'"([^"]+)"(\?)?\s*(?::\s*(.*))?$', entry, re.S)
        if not m:
            continue
        name, optional, kind = m.group(1), bool(m.group(2)), (m.group(3) or "").strip()
        core, note = re.match(r'(.*?)\s*(\(.*\))?$', kind, re.S).groups()
        quoted = re.findall(r'"([^"]*)"', core) if re.fullmatch(r'(\s*"[^"]*"\s*\|?)+', core) else []
        choices = quoted if len(quoted) > 1 else []
        lowered = kind.lower()
        plain = lowered in ("string", "text", "bool", "number", "")
        item: dict[str, Any] = {"name": name, "required": not optional,
                                "description": (note or "").strip("()") if choices else ("" if plain else kind.strip('"')),
                                "type": "boolean" if lowered.startswith(("bool", '"bool')) else "string"}
        if choices:
            item["choices"] = choices
        is_path = name in ("path", "paths", "folder", "file") or "*." in kind
        is_layer = "name|id" in lowered or (name in ("layer", "table", "input") and not kind)
        item["output"] = writes and is_path
        item["input"] = not item["output"] and (is_path or is_layer)
        params.append(item)
    return params


def normalize_details(tool: str, payload: dict[str, Any], ident: str = "") -> list[dict[str, Any]]:
    """Parametros de un algoritmo/tarea/herramienta en un formato comun:
    {name, type (string|number|integer|boolean), required, default, description, choices, output}."""
    out: list[dict[str, Any]] = []
    if tool == "run_processing":
        for p in payload.get("parameters") or []:
            kind = str(p.get("type") or "")
            # QGIS no dice cuales son opcionales: sin valor por defecto se trata como obligatorio.
            item = {"name": p.get("name"), "type": "string" if kind.lower() in _QGIS_OUTPUTS else _type_from(kind),
                    "required": p.get("default_value") is None,
                    "description": f"{p.get('description') or ''} ({kind})".strip(),
                    "output": kind.lower() in _QGIS_OUTPUTS, "input": kind.lower() in _QGIS_INPUTS,
                    "crs": kind.lower() == "crs"}
            if p.get("default_value") is not None:
                item["default"] = p["default_value"]
            out.append(item)
    elif tool == "run_envi_task":
        for p in payload.get("parameters") or []:
            ptype = str(p.get("type") or "")
            is_input = str(p.get("direction", "INPUT")).upper() == "INPUT"
            item = {"name": p.get("name"), "type": _type_from(ptype),
                    "required": bool(p.get("required")) and is_input,
                    "description": f"{p.get('description') or ''} ({p.get('type')}, {p.get('direction', 'INPUT')})",
                    "output": not is_input,
                    "input": is_input and any(k in ptype.lower() for k in ("raster", "vector", "roi", "pointcloud", "uri")),
                    "crs": "coordsys" in ptype.lower() or "spatialref" in ptype.lower()}
            if "default" in p:
                item["default"] = p["default"]
            if isinstance(p.get("choice_list"), list):
                item["choices"] = p["choice_list"]
            out.append(item)
    elif tool == "rustgis_run_command":
        command = next((c for c in payload.get("commands") or [] if c.get("id") == ident), None)
        out = _command_params(ident, (command or {}).get("params") or "")
    elif tool in _GEE_RECIPE_TOOLS:
        for p in payload.get("params") or []:
            kind = str(p.get("type") or "string")
            item = {"name": p.get("name"), "type": kind if kind in ("string", "number", "integer", "boolean") else "string",
                    "required": bool(p.get("required")), "description": str(p.get("description") or ""),
                    "output": False, "input": False, "crs": False}
            if p.get("default") is not None:
                item["default"] = p["default"]
            if isinstance(p.get("choices"), list):
                item["choices"] = p["choices"]
            out.append(item)
    elif tool == "rustgis_run_tool":
        for p in payload.get("params") or []:
            kind = p.get("kind")
            item = {"name": p.get("name"), "required": bool(p.get("required")),
                    "description": p.get("help") or p.get("label") or "", "output": False,
                    "input": str(kind or "").lower().endswith("layer"), "crs": "crs" in str(kind or "").lower()}
            if isinstance(kind, dict) and isinstance(kind.get("choice"), list):
                item["type"], item["choices"] = "string", kind["choice"]
            else:
                item["type"] = _type_from(str(kind or ""))
                if str(kind or "").lower().endswith("layer"):
                    item["description"] = (item["description"] + " (capa por nombre)").strip()
            if p.get("default") not in (None, ""):
                item["default"] = p["default"]
            out.append(item)
    return [p for p in out if p.get("name")]


def _first_list(payload: Any) -> list[Any]:
    """La lista de resultados de un buscador (cada programa la devuelve con su propia llave)."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "tasks", "matches", "tools", "results", "algorithms"):
            if isinstance(payload.get(key), list):
                return payload[key]
        for value in payload.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
    return []


def normalize_search(tool: str, payload: Any) -> list[dict[str, Any]]:
    """Resultados de un buscador -> [{id, title, description, group?}]. En arcpy el id es `toolbox.tool_name`."""
    out: list[dict[str, Any]] = []
    for item in _first_list(payload):
        if not isinstance(item, dict):
            continue
        if tool == "run_arcpy_tool":
            if not item.get("toolbox") or not item.get("tool_name"):
                continue
            entry = {"id": f"{item['toolbox']}.{item['tool_name']}", "title": item["tool_name"],
                     "group": item["toolbox"], "description": str(item.get("doc") or "")[:200]}
        else:
            ident = item.get("id") or item.get("task_name") or item.get("name")
            if not ident:
                continue
            entry = {"id": str(ident),
                     "title": str(item.get("title") or item.get("display_name") or item.get("name") or ident),
                     "description": str(item.get("description_short") or item.get("summary")
                                        or item.get("description") or "")[:200]}
            if item.get("toolbox"):
                entry["group"] = str(item["toolbox"])
            elif tool in _GEE_RECIPE_TOOLS and item.get("origin"):
                entry["group"] = "Recetas de fabrica" if item["origin"] == "factory" else "Mis scripts"
        out.append(entry)
    return out


async def algorithms(router: Any, tool: str, query: str) -> dict[str, Any]:
    """Algoritmos de la herramienta `tool` que coinciden con `query` (consultados a su programa, solo lectura)."""
    from atlasgeo_ai.gateway import local_tools

    if tool not in SEARCHERS:
        return {"error": f"'{tool}' no tiene una lista de algoritmos."}
    searcher, arg = SEARCHERS[tool]
    res = await router.call_tool(searcher, {arg: str(query or "")})
    failure = local_tools._tool_failure(res)
    if failure:
        return {"error": failure}
    return {"tool": tool, "query": query, "items": normalize_search(tool, local_tools._recipe_payload(res))}


async def describe(router: Any, tool: str, ident: str) -> dict[str, Any]:
    """Parametros de `ident` (algoritmo, tarea o herramienta) para el paso `tool` de una receta."""
    from atlasgeo_ai.gateway import local_tools

    if tool not in DESCRIBERS:
        return {"error": f"'{tool}' no tiene parametros dinamicos."}
    if not str(ident or "").strip():
        return {"error": "Indica primero el algoritmo, tarea o herramienta."}
    describer, arg = DESCRIBERS[tool]
    res = await router.call_tool(describer, {arg: ident})
    failure = local_tools._tool_failure(res)
    if failure:
        return {"error": failure}
    payload = local_tools._recipe_payload(res)
    params = normalize_details(tool, payload, ident)
    if not params:
        return {"error": f"'{ident}' no devolvio parametros."}
    return {"tool": tool, "id": ident, "params": params}


async def run_recipe(router: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Lanza una receta en `args['workspace']` (sesion propia para que sus pasos usen ese workspace)."""
    from atlasgeo_ai.gateway import local_tools
    from atlasgeo_ai.gateway import session as _session
    from atlasgeo_ai.gateway.pathguard import workspace_roots
    from atlasgeo_ai.tools import recipe_runner

    ws = str(args.get("workspace") or "").strip()
    if ws not in workspace_roots():
        return {"error": f"No existe el workspace '{ws}'."}
    call = {k: args[k] for k in ("name", "parameters", "from_step", "confirm_overwrite") if args.get(k) not in (None, "")}
    token = recipe_runner.USER_LAUNCH.set(True)                # lo lanza el usuario: ya es su aprobacion
    try:
        with _session.bind(_session.SessionInfo(id="webui-" + uuid.uuid4().hex[:6], workspace=ws, client="webui")):
            res = await local_tools._handle_workflow_run(router, call)
    finally:
        recipe_runner.USER_LAUNCH.reset(token)
    text = local_tools._result_text(res)
    if local_tools._result_is_error(res):
        return {"error": text}
    try:
        return json.loads(text)
    except ValueError:
        return {"error": text or "sin respuesta"}
