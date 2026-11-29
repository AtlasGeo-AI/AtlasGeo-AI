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
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway import workflow_fields
from atlasgeo_ai.tools.recipe_data import CRS_ARGS
from atlasgeo_ai.tools.recipes import BAND_FILTER_KEY, BAND_FILTER_TOOLS, CODE_FILE_KEY, CODE_TOOLS, FORBIDDEN_TOOLS
from atlasgeo_ai.tools.tool_outputs import PROCESSING_TOOLS
from atlasgeo_ai.tools.workflow_formats import WORKFLOW_EXTS

# Herramientas que ejecutan un algoritmo/tarea/comando de su programa: argumento con su nombre (`id_arg`, en arcpy
# junto con `group_arg`) y argumento-objeto con sus parametros. El nombre se elige de una lista y debe ser texto fijo.
# `optional`: el nombre puede quedar vacio (gee_export/gee_preview tambien aceptan `source` en vez de una receta).
ALGORITHM_ARGS: dict[str, dict[str, Any]] = {
    "run_processing": {"id_arg": "algorithm", "object_arg": "parameter"},
    "run_envi_task": {"id_arg": "task_name", "object_arg": "params"},
    "rustgis_run_tool": {"id_arg": "tool", "object_arg": "params"},
    "rustgis_run_command": {"id_arg": "command", "object_arg": "params"},
    "run_arcpy_tool": {"id_arg": "tool_name", "group_arg": "toolbox", "object_arg": "params"},
    "gee_preview": {"id_arg": "script_id", "object_arg": "params", "optional": True},
}
# Recetas GEE (de fabrica y del usuario): se listan y se describen con la misma tool del servidor GEE.
_GEE_RECIPE_TOOLS = ("gee_preview",)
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


# Campos de GEE que se eligen de una lista: fija (`enum`) o buscada en el catalogo publico (`lookup`, ver lookup()).
LOOKUP_COLLECTION, LOOKUP_SOURCE, LOOKUP_BAND, LOOKUP_RECIPE = "gee_collection", "gee_source", "gee_band", "gee_recipe"
LOOKUP_STAC, LOOKUP_STAC_ASSET = "stac_collection", "stac_asset"
LOOKUP_POSTGIS_CONN, LOOKUP_POSTGIS_TABLE = "postgis_conn", "postgis_table"
LOOKUP_ASPRS, LOOKUP_LIDAR_MODEL = "asprs_class", "lidar_model"
LOOKUP_SPATIAL_DB, LOOKUP_SPATIAL_TABLE, LOOKUP_ANY_DB = "spatial_db", "spatial_table", "any_db"
LOOKUP_SCRIPT, LOOKUP_WORKFLOW = "generated_script", "workflow_name"
LOOKUP_BIBLIOTECA_FOLDER = "biblioteca_folder"
# Clases ASPRS de una nube LAS (estandar LAS 1.4).
ASPRS_CLASSES = {1: "Sin clasificar", 2: "Suelo", 3: "Vegetación baja", 4: "Vegetación media", 5: "Vegetación alta",
                 6: "Edificio", 7: "Ruido bajo", 9: "Agua", 10: "Ferrocarril", 11: "Carretera", 13: "Cable (guarda)",
                 14: "Cable (conductor)", 15: "Torre", 17: "Puente", 18: "Ruido alto"}
LIDAR_MODEL_EXT = (".joblib", ".pkl", ".onnx")       # el .meta.json acompana al modelo, no es otro
# Cajas de catalogos STAC: la coleccion se busca por nombre y fija sola el catalogo (`stac_url`); sus bandas, de la
# lista que publica esa coleccion.
_STAC_HINTS = {tool: {"collection": {"lookup": LOOKUP_STAC}, "assets": {"lookup": LOOKUP_STAC_ASSET}}
               for tool in ("search_stac", "download_scene")}
LOOKUP_LIMIT = 30


def _gee_field_hints() -> dict[str, dict[str, dict[str, Any]]]:
    from atlasgeo_ai.builtin_mcps.gee.engine import exporter
    from atlasgeo_ai.builtin_mcps.gee.engine.op_search import CLOUD_SCOPES
    from atlasgeo_ai.builtin_mcps.gee.engine.settings import ORBIT_PASSES
    from atlasgeo_ai.tools.gee_recipes import INDICES

    orbit = {"enum": list(ORBIT_PASSES)}
    collection = {"lookup": LOOKUP_COLLECTION}
    destinations = {"enum": list(exporter.DESTINATIONS)}
    formats = {"enum": sorted(set(exporter.IMAGE_FORMATS) | set(exporter.TABLE_FORMATS))}
    return {
        "gee_search": {"collection": collection, "cloud_scope": {"enum": list(CLOUD_SCOPES)}, "orbit_pass": orbit},
        "gee_timeseries": {"collection": collection, "band": {"lookup": LOOKUP_BAND}, "index": {"enum": sorted(INDICES)},
                           "orbit_pass": orbit},
        "gee_export": {"source": {"lookup": LOOKUP_SOURCE}, "destination": destinations, "format": formats},
        "gee_preview": {"source": {"lookup": LOOKUP_SOURCE}},
        "gee_run_code": {"script_id": {"lookup": LOOKUP_RECIPE}, "export_destination": destinations,
                         "export_format": formats},
    }


def _whole_words(query: str, entry: dict[str, Any]) -> int:
    """Palabras de la busqueda que aparecen COMPLETAS en el id o el titulo: 'sentinel 2' prefiere Sentinel-2 a los
    NO2/SO2 de Sentinel-5P, donde el '2' solo es parte de otra palabra."""
    text = f"{entry.get('id', '')} {entry.get('title', '')}".lower()
    return sum(1 for w in str(query or "").lower().split() if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text))


_EXPORT_DICT = re.compile(r"(?:\bvar\s+|\blet\s+|\bconst\s+|^\s*)EXPORT\s*=\s*\{", re.M)
_KEY = re.compile(r"""\s*(?:"([^"]+)"|'([^']+)'|([A-Za-z_$][\w$]*))\s*:""")
_OPEN, _CLOSE = "{[(", "}])"


def export_dict_keys(code: str) -> list[str]:
    """Claves del diccionario que el script deja en EXPORT (`EXPORT = {ndvi: ..., 'agua': ...}`, JS o Python): solo
    las del primer nivel. Vacio si EXPORT es un solo resultado o no se puede leer sin ejecutar el codigo."""
    match = None
    for match in _EXPORT_DICT.finditer(code or ""):
        pass                                             # la ultima asignacion es la que vale al terminar
    if not match:
        return []
    keys: list[str] = []
    depth, i, expect_key, quote = 1, match.end(), True, ""
    while i < len(code) and depth:
        ch = code[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == "#" or code.startswith("//", i):            # comentario de linea (Python / JS)
            end = code.find("\n", i)
            i = len(code) if end < 0 else end
            continue
        elif code.startswith("/*", i):
            end = code.find("*/", i + 2)
            i = len(code) if end < 0 else end + 2
            continue
        elif ch in "\"'`":
            if depth == 1 and expect_key:
                hit = _KEY.match(code, i)
                if hit:
                    keys.append(next(g for g in hit.groups() if g))
                    i, expect_key = hit.end(), False
                    continue
            quote = ch
        elif ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == "," and depth == 1:
            expect_key = True
        elif depth == 1 and expect_key and not ch.isspace():
            hit = _KEY.match(code, i)
            if hit:
                keys.append(next(g for g in hit.groups() if g))
                i, expect_key = hit.end(), False
                continue
            expect_key = False
        i += 1
    return list(dict.fromkeys(keys))


def export_keys(code: str = "", code_file: str = "", script_id: str = "") -> dict[str, Any]:
    """Nombres de los archivos que exportara una caja de codigo (las claves de su EXPORT), para enlazar cada uno."""
    from atlasgeo_ai.tools import gee_recipes

    try:
        if code_file.strip():
            code = Path(code_file.strip()).read_text(encoding="utf-8")
        elif script_id.strip():
            code = gee_recipes.load_saved_code(script_id.strip())["code"]
    except (OSError, ValueError, KeyError) as exc:
        return {"keys": [], "message": f"No se pudo leer el codigo: {exc}"}
    return {"keys": export_dict_keys(code)}


def _script_by_file(path: str) -> dict[str, Any]:
    """Opcion del buscador para un archivo .py: su script validado (el registro que usa run_generated_script)."""
    from atlasgeo_ai.paths import generated_scripts_dir
    from atlasgeo_ai.tools import script_registry

    entry = script_registry.find_by_path(path, generated_scripts_dir())
    if entry is None:
        return {"items": [], "message": ("Ese archivo no es un script validado: pruébalo en una caja Script, o pide "
                                         "al asistente que lo valide y lo guarde.")}
    return {"items": [{"id": entry["script_id"], "title": entry["script_id"], "description": entry["path"],
                       "group": entry["server"]}]}


def _workflow_by_file(path: str) -> dict[str, Any]:
    """Opcion del buscador para un archivo de workflow: su nombre en el registro (el que usa workflow_run)."""
    from atlasgeo_ai.tools import workflows

    item = workflows.find_by_path(path)
    if item is None:
        return {"items": [], "message": "Ese archivo no está registrado: regístralo en Mis workflows y vuelve a elegirlo."}
    return {"items": [{"id": item["nombre"], "title": item["nombre"], "description": item["path"],
                       "group": workflows.SOFTWARE_NAMES.get(item.get("software"), str(item.get("software") or "")),
                       "software": str(item.get("software") or "")}]}


def lookup(kind: str, query: str = "", collection: str = "") -> dict[str, Any]:
    """Opciones de un campo con buscador: colecciones o imagenes/tablas del catalogo de GEE, o las bandas de una
    coleccion. Usa el catalogo publico local (sin sesion de Google). {items: [{id, title, description, group}]}."""
    from atlasgeo_ai.tools import gee_catalog, gee_recipes, stac_collections

    if kind == LOOKUP_STAC:
        return stac_collections.lookup(query)
    if kind == LOOKUP_STAC_ASSET:
        return stac_collections.asset_lookup(collection, query)
    if kind == LOOKUP_ASPRS:
        words = str(query or "").lower().split()
        return {"items": [{"id": str(code), "title": f"{code} · {name}", "description": "", "group": ""}
                          for code, name in ASPRS_CLASSES.items()
                          if all(w in f"{code} {name}".lower() for w in words)]}
    if kind == LOOKUP_LIDAR_MODEL:                    # modelos que el usuario entreno (train_lidar_model)
        from atlasgeo_ai.paths import lidar_models_dir

        folder = lidar_models_dir()
        names = sorted({p.stem for p in folder.iterdir() if p.suffix.lower() in LIDAR_MODEL_EXT}) if folder.is_dir() else []
        names = [n for n in names if all(w in n.lower() for w in str(query or "").lower().split())]
        return {"items": [{"id": n, "title": n, "description": "", "group": ""} for n in names[:LOOKUP_LIMIT]],
                **({} if names else {"message": "Aún no tienes modelos entrenados (train_lidar_model)."})}
    words = str(query or "").lower().split()

    def match(*texts: Any) -> bool:
        return all(w in " ".join(str(t) for t in texts).lower() for w in words)

    if kind in (LOOKUP_SPATIAL_DB, LOOKUP_ANY_DB):    # bases registradas (y, en any_db, las conexiones PostGIS)
        from atlasgeo_ai.gateway import postgis, spatial

        rows = [{"id": n, "title": n, "description": str(e.get("path") or ""), "group": "Base local"}
                for n, e in sorted(spatial.registered_dbs().items()) if match(n, e.get("path"))]
        if kind == LOOKUP_ANY_DB:
            rows += [{"id": n, "title": n, "description": "", "group": "PostGIS / Supabase"}
                     for n in sorted(postgis.registered_conns()) if match(n)]
        return {"items": rows[:LOOKUP_LIMIT], **({} if rows else {"message": "No hay bases registradas."})}
    if kind == LOOKUP_SCRIPT and str(query or "").lower().endswith(".py"):   # archivo elegido -> su script validado
        return _script_by_file(query)
    if kind == LOOKUP_SCRIPT:                         # scripts validados del cerebro (run_generated_script)
        from atlasgeo_ai.tools import knowledge

        rows = [{"id": sid, "title": sid, "description": str(meta.get("descripcion") or "")[:120],
                 "group": str(meta.get("server") or "")}
                for sid, meta in sorted(knowledge.list_scripts().items()) if match(sid, meta.get("descripcion"))]
        return {"items": rows[:LOOKUP_LIMIT], **({} if rows else {"message": "No hay scripts validados."})}
    if kind == LOOKUP_BIBLIOTECA_FOLDER:              # carpetas registradas de la Biblioteca (biblioteca_find)
        from atlasgeo_ai.tools import biblioteca

        rows = [{"id": n, "title": n, "description": str(item.get("path") or ""), "group": ""}
                for n, item in sorted(biblioteca.carpetas().items()) if match(n, item.get("path"))]
        return {"items": rows[:LOOKUP_LIMIT], **({} if rows else {"message": "No hay carpetas en la Biblioteca."})}
    if kind == LOOKUP_WORKFLOW and Path(str(query or "")).suffix.lower() in WORKFLOW_EXTS:   # archivo -> su nombre
        return _workflow_by_file(query)
    if kind == LOOKUP_WORKFLOW:                       # workflows registrados (workflow_run)
        from atlasgeo_ai.tools import workflows

        rows = [{"id": w["nombre"], "title": w["nombre"], "description": str(w.get("path") or ""),
                 "group": workflows.SOFTWARE_NAMES.get(w.get("software"), str(w.get("software") or "")),
                 "software": str(w.get("software") or "")} for w in workflows.listing(texto=query)]
        return {"items": rows[:LOOKUP_LIMIT], **({} if rows else {"message": "No hay workflows registrados."})}
    if kind == LOOKUP_POSTGIS_CONN:                   # conexiones registradas por el usuario (sin credenciales)
        from atlasgeo_ai.gateway import postgis

        words = str(query or "").lower().split()
        names = [n for n in sorted(postgis.registered_conns()) if all(w in n.lower() for w in words)]
        return {"items": [{"id": n, "title": n, "description": "", "group": ""} for n in names[:LOOKUP_LIMIT]],
                **({} if names else {"message": "No hay conexiones PostGIS registradas (WebUI > Bases de datos)."})}
    if kind == LOOKUP_RECIPE:                    # scripts guardados en AtlasGeo y recetas de fabrica
        return {"items": [{"id": r["name"], "title": r["name"], "description": r.get("description") or "",
                           "group": "Receta de fabrica" if r["origin"] == "factory" else "Mi script"}
                          for r in gee_recipes.list_recipes(query)[:LOOKUP_LIMIT]]}
    if kind == LOOKUP_BAND:
        card = gee_catalog.get_card(collection) if str(collection or "").strip() else None
        if card is None:
            return {"items": [], "message": "Elige primero la coleccion."}
        words = str(query or "").lower().split()
        bands = [b for b in card.get("bands", []) if all(w in f"{b['name']} {b.get('description', '')}".lower() for w in words)]
        return {"items": [{"id": b["name"], "title": b["name"], "description": str(b.get("description") or ""),
                           "group": ""} for b in bands[:LOOKUP_LIMIT]]}
    if kind not in (LOOKUP_COLLECTION, LOOKUP_SOURCE):
        return {"items": [], "message": f"Lista desconocida: {kind}."}
    if not str(query or "").strip():
        return {"items": [], "message": "Escribe parte del nombre: sentinel, landsat, modis, dem, precipitation..."}
    found = gee_catalog.search(query, kind="image_collection" if kind == LOOKUP_COLLECTION else "",
                               limit=gee_catalog.SEARCH_LIMIT_MAX)
    if kind == LOOKUP_SOURCE:                    # gee_export/gee_preview toman una imagen o una tabla, no una coleccion
        found = [c for c in found if c.get("type") != "image_collection"]
    # Vigentes antes que obsoletas y palabras completas primero; a igualdad, el orden del catalogo (sort estable).
    found = sorted(found, key=lambda c: (bool(c.get("deprecated")), -_whole_words(query, c)))
    return {"items": [{"id": c["id"], "title": c.get("title") or c["id"],
                       "description": " ".join(x for x in (c.get("start"), c.get("end"),
                                                           "(obsoleta)" if c.get("deprecated") else "") if x),
                       "group": c.get("type") or ""} for c in found[:LOOKUP_LIMIT]]}


def _with_band_filter(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """`download_assets` recibe todas las bandas de la escena: el editor ofrece elegir cuales bajar (`bands`)."""
    if name not in BAND_FILTER_TOOLS:
        return schema
    props = {**(schema.get("properties") or {}), BAND_FILTER_KEY: {
        "type": "array", "items": {"type": "string"}, "lookup": LOOKUP_STAC_ASSET, "title": "Bandas a descargar",
        "description": "Las bandas de la escena que bajas (red, nir, scl...). Vacío = todas las que llegan de la búsqueda.",
    }}
    return {**schema, "properties": props}


def with_code_file(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Las cajas de codigo aceptan tambien el script de un archivo (`code_file`), que se lee al ejecutar; el campo
    lleva el filtro del explorador con las extensiones de su programa (CODE_TOOLS)."""
    if name not in CODE_TOOLS:
        return schema
    props = {**(schema.get("properties") or {}), CODE_FILE_KEY: {
        "type": "string",
        "description": f"Ruta de un archivo {' o '.join(CODE_TOOLS[name])} con el script (en vez de escribirlo en "
                       "`code`); se lee al ejecutar, asi se usa su version actual.",
        "file": workflow_fields.file_filter("Scripts", ";".join(f"*{ext}" for ext in CODE_TOOLS[name])),
    }}
    return {**schema, "properties": props, "required": [r for r in schema.get("required") or [] if r != "code"]}


def catalog(router: Any) -> dict[str, Any]:
    schemas = getattr(router, "_schemas", {})
    routes = getattr(router, "routes", {})
    servers: dict[str, list[dict[str, Any]]] = {}
    hints = {**_gee_field_hints(), **_STAC_HINTS}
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
            "schema": workflow_fields.with_field_ui(
                name, _with_band_filter(name, with_code_file(name, (tool.inputSchema if tool is not None else None)
                                                              or {"type": "object", "properties": {}})),
                hints.get(name)),
            "fields": meta["fields"],
            "job": meta["job"],
            **({"dynamic": dynamic_of(name)} if name in ALGORITHM_ARGS else {}),
            **({"crs_arg": CRS_ARGS[name][0]} if name in CRS_ARGS else {}),
            **({"list_items": LIST_ITEMS[name]} if name in LIST_ITEMS else {}),
            **({"link_from": workflow_fields.LINK_FROM[name]} if name in workflow_fields.LINK_FROM else {}),
            **({"band_outputs": workflow_fields.BAND_OUTPUTS[name]} if name in workflow_fields.BAND_OUTPUTS else {}),
            **({"algorithm_outputs": workflow_fields.ALGORITHM_OUTPUTS[name]}
               if name in workflow_fields.ALGORITHM_OUTPUTS else {}),
            "palette": in_palette(name),
        })
    return {"servers": [{"server": s, "tools": servers[s]} for s in sorted(servers)],
            "total": sum(len(v) for v in servers.values())}


def in_palette(name: str) -> bool:
    """La paleta del editor ofrece solo las herramientas que procesan datos (y las de codigo). Las de consulta,
    diagnostico, cerebro o administracion las usa el asistente; siguen en el catalogo para dibujar recetas viejas."""
    return name in PROCESSING_TOOLS or name in CODE_TOOLS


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


def envi_output_ref(name: str, envi_type: str) -> str:
    """Campo del resultado de run_envi_task con una salida: el servidor la publica en minusculas y cada raster como
    {path, size_cols_rows_bands} (un arreglo de rasters, como lista); vectores, textos y numeros van tal cual."""
    t = envi_type.lower()
    ref = f"outputs.{name.lower()}"
    if t == "envirasterarray":
        return f"{ref}.0.path"
    return f"{ref}.path" if t == "enviraster" else ref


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
            if not is_input:
                item["ref"] = envi_output_ref(str(p.get("name") or ""), ptype)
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
            if p.get("name") == "collection":            # el id de GEE se busca en el catalogo, no se recuerda
                item["lookup"] = LOOKUP_COLLECTION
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
    for p in out:                    # una opcion cerrada o un si/no se pregunta al ejecutar, no viene de otra caja
        p["link"] = workflow_fields.LINK_INPUTS if p.get("choices") or p.get("type") == "boolean" else workflow_fields.LINK_ALL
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
