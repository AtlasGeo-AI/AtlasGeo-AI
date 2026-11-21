# ==============================================================================
# SCRIPT_ID: recipes
# DESCRIPTION: Recetas propias de AtlasGeo (`*.atlas.json`): una automatizacion que encadena tools del gateway
#   de uno o varios programas (Metashape, QGIS, ArcGIS Pro, bases espaciales...) y se repite siempre igual, sin
#   que el LLM vuelva a razonar cada paso. Lectura, validacion estatica (llaves, tools prohibidas, referencias
#   entre pasos, entradas), resolucion de referencias `${inputs.x}` / `${steps.id.campo}` / `${workspace.path}`,
#   plantilla para escribirla a mano y guardado de la receta que arma el LLM tras una corrida exitosa.
#   Todas las llaves del archivo van en ingles.
# INPUTS: {"path": "str ruta de la receta", "recipe": "dict receta", "params": "dict valores de las entradas"}
# OUTPUTS: {"dict": "pasos, entradas, problemas; argumentos resueltos"}
# DEPENDENCIES: [json, re]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FORMAT_KEY = "atlasgeo_workflow"
FORMAT_VERSION = 1
SUFFIX = ".atlas.json"

TOP_KEYS = {FORMAT_KEY, "name", "description", "inputs", "steps", "outputs"}
INPUT_KEYS = {"type", "description", "required", "default"}
STEP_KEYS = {"id", "tool", "server", "description", "arguments", "wait", "timeout_min"}
INPUT_TYPES = {"string": str, "path": str, "number": (int, float), "integer": int, "boolean": bool,
               "object": dict, "array": list}
REF_ROOTS = ("inputs", "steps", "workspace")
WORKSPACE_FIELDS = ("name", "path")
MAX_STEPS = 50

_STEP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_INPUT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")
_REF_RE = re.compile(r"\$\{([^}]*)\}")

# Una receta se repite sin el LLM: nada de codigo libre, de cambiar el workspace ni de borrar.
FORBIDDEN_TOOLS = frozenset({
    "execute_code", "run_idl_code", "run_metashape_code", "gee_run_code", "validate_script",
    "atlas_call", "atlasgeo_reload", "workspace_select", "workspace_create", "workflow_save", "workflow_job",
    "delete_file", "delete_dataset", "remove_layer", "remove_task", "gee_delete_asset", "cancel_job", "cancel_task",
    "close_arcgis_pro", "metashape_close_session", "envi_close_session",
})
# Confirmaciones que solo da el usuario en el momento: una receta no puede traerlas puestas.
CONFIRM_KEYS = frozenset({"confirm_destructive", "confirm_global_write", "confirm", "confirm_replace",
                          "confirm_install", "allow_any_path"})


class RecipeError(ValueError):
    """La receta no se puede usar (el mensaje va al usuario)."""


def is_recipe(raw: bytes) -> bool:
    return f'"{FORMAT_KEY}"' in raw.decode("utf-8", "ignore")


def load(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise RecipeError(f"la receta no es JSON valido: {exc}") from exc
    if not isinstance(data, dict) or FORMAT_KEY not in data:
        raise RecipeError(f"falta la llave '{FORMAT_KEY}'")
    return data


def _unknown(where: str, obj: dict[str, Any], allowed: set[str]) -> list[str]:
    return [f"{where}: llave desconocida '{k}' (validas: {sorted(allowed)})." for k in obj if k not in allowed]


def refs(value: Any) -> list[str]:
    """Referencias `${...}` dentro de un valor (cadenas, listas y objetos anidados)."""
    if isinstance(value, str):
        return [m.strip() for m in _REF_RE.findall(value)]
    if isinstance(value, dict):
        return [r for v in value.values() for r in refs(v)]
    if isinstance(value, list):
        return [r for v in value for r in refs(v)]
    return []


def _confirm_keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        found = [k for k in value if str(k).lower() in CONFIRM_KEYS]
        return found + [k for v in value.values() for k in _confirm_keys(v)]
    if isinstance(value, list):
        return [k for v in value for k in _confirm_keys(v)]
    return []


def _check_ref(ref: str, inputs: dict[str, Any], earlier: list[str], where: str) -> str | None:
    parts = ref.split(".")
    root = parts[0]
    if root not in REF_ROOTS:
        return f"{where}: referencia '${{{ref}}}' no valida (empieza por {', '.join(REF_ROOTS)})."
    if len(parts) < 2 or not all(parts):
        return f"{where}: referencia '${{{ref}}}' incompleta."
    if root == "inputs" and parts[1] not in inputs:
        return f"{where}: '${{{ref}}}' usa la entrada '{parts[1]}', que no esta en inputs."
    if root == "steps" and parts[1] not in earlier:
        return f"{where}: '${{{ref}}}' usa el paso '{parts[1]}', que no existe o va despues."
    if root == "steps" and len(parts) < 3:
        return f"{where}: '${{{ref}}}' debe indicar el campo del resultado (steps.<id>.<campo>)."
    if root == "workspace" and parts[1] not in WORKSPACE_FIELDS:
        return f"{where}: '${{{ref}}}' no valida (workspace.name o workspace.path)."
    return None


def check(recipe: dict[str, Any]) -> list[str]:
    """Problemas de la receta que se ven sin ejecutarla (vacio = se puede ejecutar)."""
    problems = _unknown("receta", recipe, TOP_KEYS)
    if recipe.get(FORMAT_KEY) != FORMAT_VERSION:
        problems.append(f"'{FORMAT_KEY}' debe ser {FORMAT_VERSION}.")
    for key in ("name", "description"):
        if key in recipe and not isinstance(recipe[key], str):
            problems.append(f"'{key}' debe ser texto.")
    inputs = recipe.get("inputs") or {}
    if not isinstance(inputs, dict):
        problems.append("'inputs' debe ser un objeto {nombre: definicion}.")
        inputs = {}
    for name, spec in inputs.items():
        where = f"inputs.{name}"
        if not _INPUT_RE.match(str(name)):
            problems.append(f"{where}: nombre no valido (letras, numeros y _).")
        if not isinstance(spec, dict):
            problems.append(f"{where}: debe ser un objeto con 'type'.")
            continue
        problems += _unknown(where, spec, INPUT_KEYS)
        kind = spec.get("type")
        if kind not in INPUT_TYPES:
            problems.append(f"{where}: 'type' debe ser uno de {sorted(INPUT_TYPES)}.")
        elif "default" in spec and not _type_ok(spec["default"], kind):
            problems.append(f"{where}: 'default' no es de tipo {kind}.")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        return problems + ["'steps' debe ser una lista con al menos un paso."]
    if len(steps) > MAX_STEPS:
        problems.append(f"La receta tiene {len(steps)} pasos (max. {MAX_STEPS}).")
    earlier: list[str] = []
    for n, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            problems.append(f"steps[{n}]: debe ser un objeto.")
            continue
        sid = step.get("id")
        where = f"paso {n} ({sid})" if sid else f"paso {n}"
        problems += _unknown(where, step, STEP_KEYS)
        if not isinstance(sid, str) or not _STEP_ID_RE.match(sid):
            problems.append(f"{where}: 'id' obligatorio en minusculas, numeros y _ (p. ej. 'ortho').")
        elif sid in earlier:
            problems.append(f"{where}: 'id' repetido.")
        tool = step.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            problems.append(f"{where}: 'tool' obligatorio (nombre de la tool del gateway).")
        elif tool in FORBIDDEN_TOOLS:
            problems.append(f"{where}: la tool '{tool}' no se permite en una receta (codigo libre, borrado o "
                            "cambio de workspace).")
        if "server" in step and not isinstance(step["server"], str):
            problems.append(f"{where}: 'server' debe ser texto.")
        args = step.get("arguments", {})
        if not isinstance(args, dict):
            problems.append(f"{where}: 'arguments' debe ser un objeto.")
            args = {}
        for key in _confirm_keys(args):
            problems.append(f"{where}: '{key}' no puede ir en la receta: esa confirmacion la da el usuario al "
                            "ejecutar.")
        if "wait" in step and not isinstance(step["wait"], bool):
            problems.append(f"{where}: 'wait' debe ser true o false.")
        timeout = step.get("timeout_min")
        if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                                    or timeout <= 0):
            problems.append(f"{where}: 'timeout_min' debe ser un numero de minutos mayor que 0.")
        for ref in refs(args):
            msg = _check_ref(ref, inputs, earlier, where)
            if msg:
                problems.append(msg)
        if isinstance(sid, str):
            earlier.append(sid)
    outputs = recipe.get("outputs") or {}
    if not isinstance(outputs, dict):
        problems.append("'outputs' debe ser un objeto {nombre: '${steps.<id>.<campo>}'}.")
        outputs = {}
    for name, value in outputs.items():
        for ref in refs(value):
            msg = _check_ref(ref, inputs, earlier, f"outputs.{name}")
            if msg:
                problems.append(msg)
    return problems


def _type_ok(value: Any, kind: str) -> bool:
    if kind in ("number", "integer") and isinstance(value, bool):
        return False
    return isinstance(value, INPUT_TYPES[kind])


def read(path: str | Path) -> dict[str, Any]:
    """Resumen para el registro de workflows: pasos, entradas y salidas (las llaves del registro son las de
    los demas formatos)."""
    recipe = load(path)
    steps = [s for s in recipe.get("steps") or [] if isinstance(s, dict)]
    inputs = recipe.get("inputs") if isinstance(recipe.get("inputs"), dict) else {}
    return {
        "titulo": recipe.get("name") or "",
        "descripcion": recipe.get("description") or "",
        "pasos": [{"paso": s.get("tool") or "", "id": s.get("id") or "", "servidor": s.get("server") or "",
                   "descripcion": s.get("description") or ""} for s in steps],
        "entradas": [{"nombre": name, "tipo": (spec or {}).get("type"), "descripcion": (spec or {}).get("description") or "",
                      "opcional": not is_required(spec)} for name, spec in inputs.items() if isinstance(spec, dict)],
        "salidas": [{"nombre": name} for name in (recipe.get("outputs") or {})],
    }


def is_required(spec: dict[str, Any] | None) -> bool:
    spec = spec or {}
    return bool(spec.get("required", "default" not in spec))


def _coerce(value: Any, kind: str) -> Any:
    """Valores que llegan como texto (CLI, --param) al tipo declarado."""
    if not isinstance(value, str) or kind in ("string", "path"):
        return value
    text = value.strip()
    if kind == "boolean" and text.lower() in ("true", "false", "1", "0", "si", "no"):
        return text.lower() in ("true", "1", "si")
    if kind == "integer":
        try:
            return int(text)
        except ValueError:
            return value
    if kind == "number":
        try:
            return float(text)
        except ValueError:
            return value
    if kind in ("object", "array"):
        try:
            return json.loads(text)
        except ValueError:
            return value
    return value


def bind_inputs(recipe: dict[str, Any], params: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    """(valores de las entradas con sus defaults, problemas: faltan, sobran o no son del tipo)."""
    inputs = recipe.get("inputs") or {}
    params = dict(params or {})
    values: dict[str, Any] = {}
    problems = [f"La entrada '{k}' no existe en la receta (entradas: {sorted(inputs)})." for k in params
                if k not in inputs]
    for name, spec in inputs.items():
        kind = spec.get("type", "string")
        if name in params:
            value = _coerce(params[name], kind)
        elif "default" in spec:
            value = spec["default"]
        else:
            if is_required(spec):
                problems.append(f"Falta la entrada obligatoria '{name}' ({kind}).")
            continue
        if not _type_ok(value, kind):
            problems.append(f"La entrada '{name}' debe ser de tipo {kind}.")
            continue
        values[name] = value
    return values, problems


class ResolveError(LookupError):
    """Una referencia no tiene valor al ejecutar (p. ej. el paso anterior no devolvio ese campo)."""


def _lookup(ref: str, context: dict[str, Any]) -> Any:
    parts = ref.split(".")
    node: Any = context
    for i, part in enumerate(parts):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            where = ".".join(parts[:i]) or "contexto"
            keys = sorted(node) if isinstance(node, dict) else []
            hint = f" (campos disponibles: {keys[:25]})" if keys else ""
            raise ResolveError(f"'${{{ref}}}': '{where}' no tiene '{part}'{hint}.")
    return node


def resolve(value: Any, context: dict[str, Any]) -> Any:
    """Sustituye las referencias. Una cadena que es SOLO una referencia conserva el tipo del valor."""
    if isinstance(value, str):
        whole = _REF_RE.fullmatch(value.strip())
        if whole:
            return _lookup(whole.group(1).strip(), context)
        return _REF_RE.sub(lambda m: _as_text(_lookup(m.group(1).strip(), context)), value)
    if isinstance(value, dict):
        return {k: resolve(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, context) for v in value]
    return value


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def template() -> dict[str, Any]:
    """Ejemplo para escribir una receta a mano (`atlasgeo workflow template`)."""
    return {
        FORMAT_KEY: FORMAT_VERSION,
        "name": "DEM clip and slope",
        "description": "Reproyecta el DEM al UTM del workspace, lo recorta por el AOI y calcula la pendiente.",
        "inputs": {
            "dem": {"type": "path", "description": "DEM de entrada"},
            "aoi": {"type": "path", "description": "Poligono del area de interes"},
            "epsg": {"type": "integer", "default": 32718, "description": "CRS UTM de salida"},
        },
        "steps": [
            {"id": "reproject", "tool": "run_processing", "server": "qgis",
             "arguments": {"algorithm": "gdal:warpreproject",
                           "parameter": {"INPUT": "${inputs.dem}", "TARGET_CRS": "EPSG:${inputs.epsg}",
                                         "OUTPUT": "TEMPORARY_OUTPUT"}}},
            {"id": "clip", "tool": "run_processing", "server": "qgis",
             "arguments": {"algorithm": "gdal:cliprasterbymasklayer",
                           "parameter": {"INPUT": "${steps.reproject.output.OUTPUT}", "MASK": "${inputs.aoi}",
                                         "CROP_TO_CUTLINE": True,
                                         "OUTPUT": "${workspace.path}/outputs/dem_aoi.tif"}}},
            {"id": "slope", "tool": "run_processing", "server": "qgis",
             "arguments": {"algorithm": "native:slope",
                           "parameter": {"INPUT": "${steps.clip.output.OUTPUT}",
                                         "OUTPUT": "${workspace.path}/outputs/slope_aoi.tif"}}},
        ],
        "outputs": {"dem": "${steps.clip.output.OUTPUT}", "slope": "${steps.slope.output.OUTPUT}"},
    }
