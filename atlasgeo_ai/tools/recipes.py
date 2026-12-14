"""Recetas propias de AtlasGeo (`*.atlas.json`): una automatización que encadena tools del gateway de uno o
varios programas (Metashape, QGIS, ArcGIS Pro, bases espaciales...) y se repite siempre igual, sin que el LLM
vuelva a razonar cada paso. Lectura, validacion estatica (llaves, tools prohibidas, referencias entre pasos,
entradas y control de flujo), resolución de referencias y guardado de recetas nuevas o editadas. Todas las
llaves del archivo van en ingles."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FORMAT_KEY = "atlasgeo_workflow"
FORMAT_VERSION = 1
SUFFIX = ".atlas.json"

TOP_KEYS = {FORMAT_KEY, "name", "description", "inputs", "steps", "outputs", "layout"}
LAYOUT_KEYS = {"nodes", "links"}  # posiciones y conexiones del editor visual
INPUT_KEYS = {"type", "description", "required", "default"}
STEP_KEYS = {"id", "tool", "server", "description", "arguments", "wait", "timeout_min", "when", "repeat", "control",
             "expression", "count", "items", "message", "crs", "language", "code", "file", "artifact", "workspace", "filename", "timer"}
CONTROL_TYPES = {"if", "elif", "else", "for", "and", "or", "xor", "not", "notify", "stop", "script", "workspace",
                 "timer"}
# Decisiones: dos salidas (1 = se cumple, 2 = no se cumple). Sin salida 2, si no se cumple la receta se detiene.
DECISIONS = {"if", "elif", "and", "or", "xor", "not"}
# Bloques de varias condiciones: `expression` es una lista (AND = todas, OR = alguna, XOR = exactamente una).
MULTI = {"and": "AND", "or": "OR", "xor": "XOR"}
# Bloques con dos salidas (decisiones y FOR: 1 = cuerpo del bucle, 2 = despues del bucle).
TWO_WAY = DECISIONS | {"for"}
# Entrada de tipo capa: una ruta, o un subconjunto de una base espacial que se extrae al workspace al empezar.
INPUT_TYPES = {"string": str, "path": str, "layer": (str, dict), "number": (int, float), "integer": int,
               "boolean": bool, "object": dict, "array": list}
LAYER_SOURCES = {"spatial_db": "db", "postgis": "conn"}       # source -> llave con el nombre de la base
LAYER_KEYS = {"source", "db", "conn", "schema", "table", "where"}
CRS_MODES = ("input", "previous", "workspace", "manual")
CRS_KEYS = {"mode", "epsg"}
REF_ROOTS = ("inputs", "steps", "workspace", "loop")
WORKSPACE_FIELDS = ("name", "path", "epsg")
LOOP_FIELDS = ("item", "index", "count")
MAX_STEPS = 50
# Caja Timer: espera un tiempo (`duration`), hasta una hora del dia (`until`, HH:MM local) o hasta que exista un
# archivo (`file`, con tope `timeout_min`). Topes: 24 h de espera y 24 h de vigilancia del archivo.
TIMER_MODES = ("duration", "until", "file")
TIMER_KEYS = {"mode", "seconds", "time", "path", "timeout_min"}
TIMER_MAX_S = 86_400
TIMER_MAX_MIN = 1_440
TIMER_DEFAULT_MIN = 60
TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"     # HH:MM de 24 h
_TIME_RE = re.compile(TIME_PATTERN)

_STEP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_INPUT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,59}$")
_REF_RE = re.compile(r"\$\{([^}]*)\}")

# Una receta se repite sin el LLM: nada de cambiar el workspace, borrar ni validar scripts (paso de desarrollo).
FORBIDDEN_TOOLS = frozenset({
    "validate_script",
    "atlas_call", "atlasgeo_reload", "workspace_select", "workspace_create", "workflow_save", "workflow_job",
    "workflow_canvas",
    "delete_file", "delete_dataset", "remove_layer", "remove_task", "gee_delete_asset", "cancel_job", "cancel_task",
    "close_arcgis_pro", "metashape_close_session", "envi_close_session",
})
# Tools que ya no existen -> que usar en su lugar (una receta vieja se marca con el reemplazo, no con "desconocida").
REMOVED_TOOLS = {
    "gee_composite": "gee_export con script_id de un script de gee_run_code que deje la imagen en EXPORT "
                     "(o source=<id> para una imagen del catalogo)",
    "gee_script": "gee_run_code (ejecuta) y una tool de GEE del Code Editor para reutilizar",
    "gee_timeseries": "gee_run_code con la serie escrita en el script (o un script del Code Editor con script_id)",
    "gee_list_recipes": "gee_list_code_editor_scripts (los analisis viven en el Code Editor del usuario)",
}
# Tools renombradas: una receta guardada con el nombre anterior se lee con el nuevo (`upgrade`).
RENAMED_TOOLS = {"execute_code": "run_qgis_code"}
# Tools que ejecutan codigo en su programa. En una receta el codigo va escrito en el paso (`code`), en un archivo que
# se lee al ejecutar (`code_file`: el script de un colega se usa en su version actual) o, en gee_run_code, como script
# guardado (`script_id`). Cada programa lo sigue inspeccionando al ejecutarlo. Valor = extensiones de `code_file`.
CODE_TOOLS: dict[str, tuple[str, ...]] = {
    "run_qgis_code": (".py",), "run_metashape_code": (".py",), "run_idl_code": (".pro",), "gee_run_code": (".py", ".js"),
    "run_arcpy_code": (".py",), "colab_run_code": (".py",),
}
# Cajas de codigo cuya tool exige `reason` (por que se programa en vez de usar una tool): en una receta el codigo lo
# escribio el usuario en el editor, asi que la receta lo dice por el.
CODE_REASON_TOOLS = frozenset({"run_qgis_code", "run_arcpy_code"})
CODE_FILE_KEY = "code_file"
# Bandas a descargar de una escena STAC: el editor las ofrece en `download_assets` y la receta filtra con ellas las
# que llegan de la busqueda (`assets` = {banda: url}) antes de llamar a la tool.
BAND_FILTER_KEY = "bands"
BAND_FILTER_TOOLS = {"download_assets": "assets"}
# gee_export solo exporta un id del catalogo o un asset: lo que procesa un script se exporta desde gee_run_code.
RETIRED_GEE_EXPORT_ARGS = ("script_id", "variable", "params")
_CODE_SOURCES = {"gee_run_code": ("code", CODE_FILE_KEY, "script_id")}
# Caja Script: Python o JavaScript en el sandbox de AtlasGeo (escrito en la caja o en un archivo .py/.js).
SCRIPT_LANGUAGES = ("py",)          # caja Script: solo Python (pasa la revision de seguridad antes de ejecutar)
SCRIPT_SUFFIX = ".py"
SCRIPT_MAX_CHARS = 200_000
# Confirmaciones que solo da el usuario en el momento: una receta no puede traerlas puestas.
CONFIRM_KEYS = frozenset({"confirm_destructive", "confirm_global_write", "confirm", "confirm_replace",
                          "confirm_install", "allow_any_path"})


def _code_source_problems(where: str, tool: str, args: dict[str, Any]) -> list[str]:
    """Un paso de codigo lleva su codigo de UNA sola fuente; un `code_file` fijo debe tener la extension del programa."""
    sources = _CODE_SOURCES.get(tool, ("code", CODE_FILE_KEY))
    given = [k for k in sources if args.get(k) not in (None, "")]
    if len(given) != 1:
        names = ", ".join(f"'{k}'" for k in sources)
        return [f"{where}: '{tool}' necesita su codigo en una sola de {names}."]
    path = args.get(CODE_FILE_KEY)
    if isinstance(path, str) and not refs(path) and not path.lower().endswith(CODE_TOOLS[tool]):
        return [f"{where}: '{CODE_FILE_KEY}' debe ser un archivo {' o '.join(CODE_TOOLS[tool])}."]
    return []


def filter_bands(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """Deja en `assets` solo las bandas de `bands` (y quita `bands`, que no es de la tool). Vacio = todas."""
    target = BAND_FILTER_TOOLS.get(tool)
    if not target or BAND_FILTER_KEY not in args:
        return args
    out = dict(args)
    wanted = [str(b).strip() for b in out.pop(BAND_FILTER_KEY) or [] if str(b).strip()]
    assets = out.get(target)
    if not wanted or not isinstance(assets, dict):
        return out
    missing = [b for b in wanted if b not in assets]
    if missing:
        raise RecipeError(f"La escena no tiene las bandas {', '.join(missing)}. Tiene: {', '.join(sorted(assets))}.")
    out[target] = {b: assets[b] for b in wanted}
    return out


def inline_code_file(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """Lee el `code_file` de un paso de codigo (ya con sus referencias resueltas) y lo pasa como `code`."""
    if tool not in CODE_TOOLS or CODE_FILE_KEY not in args:
        return args
    path = Path(str(args[CODE_FILE_KEY]))
    if path.suffix.lower() not in CODE_TOOLS[tool] or not path.is_file():
        raise RecipeError(f"El archivo de codigo no existe o no es {' o '.join(CODE_TOOLS[tool])}: {path}")
    code = path.read_text(encoding="utf-8")
    if not code.strip() or len(code) > SCRIPT_MAX_CHARS:
        raise RecipeError(f"El archivo de codigo esta vacio o supera {SCRIPT_MAX_CHARS} caracteres: {path}")
    out = {k: v for k, v in args.items() if k != CODE_FILE_KEY}
    out["code"] = code
    if tool == "gee_run_code" and not out.get("lang"):
        out["lang"] = path.suffix.lower().lstrip(".")
    return out


def with_code_reason(tool: str, args: dict[str, Any], step_id: str) -> dict[str, Any]:
    """`reason` de una caja de codigo de la receta (si su tool lo exige y la caja no trae uno)."""
    if tool not in CODE_REASON_TOOLS or str(args.get("reason") or "").strip():
        return args
    return {**args, "reason": f"Caja {step_id} de una receta: codigo escrito por el usuario en el editor de workflows."}


class RecipeError(ValueError):
    """La receta no se puede usar (el mensaje va al usuario)."""


def is_recipe(raw: bytes) -> bool:
    return f'"{FORMAT_KEY}"' in raw.decode("utf-8", "ignore")


def upgrade(recipe: dict[str, Any]) -> dict[str, Any]:
    """La receta con los nombres actuales de las tools (RENAMED_TOOLS); sin tools renombradas, la misma."""
    steps = recipe.get("steps") if isinstance(recipe, dict) else None
    if not isinstance(steps, list) or not any(isinstance(s, dict) and s.get("tool") in RENAMED_TOOLS for s in steps):
        return recipe
    return {**recipe, "steps": [{**s, "tool": RENAMED_TOOLS[s["tool"]]}
                                if isinstance(s, dict) and s.get("tool") in RENAMED_TOOLS else s for s in steps]}


def load(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise RecipeError(f"la receta no es JSON valido: {exc}") from exc
    if not isinstance(data, dict) or FORMAT_KEY not in data:
        raise RecipeError(f"falta la llave '{FORMAT_KEY}'")
    return upgrade(data)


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


def layout_graph(recipe: dict[str, Any]) -> tuple[dict[str, set[str]], dict[str, dict[str, set[str]]]]:
    """Build the directed graph and each control node's output-port roots."""
    graph: dict[str, set[str]] = {}
    roots: dict[str, dict[str, set[str]]] = {}
    links = (recipe.get("layout") or {}).get("links") or []
    for edge in links:
        if not isinstance(edge, (list, tuple)) or len(edge) < 2:
            continue
        source, target = str(edge[0]), str(edge[1])
        port = str(edge[2]) if len(edge) > 2 else "output_1"
        graph.setdefault(source, set()).add(target)
        graph.setdefault(target, set())
        roots.setdefault(source, {}).setdefault(port, set()).add(target)
    return graph, roots


def reachable(graph: dict[str, set[str]], starts: set[str]) -> set[str]:
    """Return all nodes reachable from `starts`, terminating safely even for cyclic input."""
    seen: set[str] = set()
    stack = list(starts)
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, set()) - seen)
    return seen


_COND_TOKEN = re.compile(r"""\s*(?:(\$\{[^}]*\})|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(-?\d+(?:\.\d+)?)|"""
                         r"""(==|!=|>=|<=|>|<|&&|\|\||!|\(|\)|\[|\]|,)|([A-Za-z_]+))""")
_COMPARE = {"==": "EQ", "!=": "NE", ">": "GT", ">=": "GTE", "<": "LT", "<=": "LTE"}
_WORD_OPS = {"and": "and", "y": "and", "&&": "and", "or": "or", "o": "or", "||": "or", "xor": "xor",
             "not": "not", "no": "not", "!": "not"}
_LITERALS = {"true": True, "verdadero": True, "false": False, "falso": False, "null": None, "none": None,
             "nulo": None}
_TEXT_OPS = {v: k for k, v in _COMPARE.items()}


def _unquote(quoted: str) -> str:
    body = quoted[1:-1]
    out, i = [], 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            out.append(body[i + 1])
            i += 2
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


def _tokens(text: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    pos = 0
    while pos < len(text) and text[pos:].strip():
        m = _COND_TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise RecipeError(f"condicion: no se entiende '{text[pos:].strip()[:30]}'.")
        ref, quoted, number, op, word = m.groups()
        if ref:
            tokens.append(("val", ref))
        elif quoted:
            tokens.append(("val", _unquote(quoted)))
        elif number:
            tokens.append(("val", float(number) if "." in number else int(number)))
        elif op:
            tokens.append(("op", _WORD_OPS.get(op, op)))
        elif word.lower() in _WORD_OPS:
            tokens.append(("op", _WORD_OPS[word.lower()]))
        elif word.lower() in _LITERALS:
            tokens.append(("val", _LITERALS[word.lower()]))
        else:
            raise RecipeError(f"condicion: '{word}' no es una referencia ${{...}}, un numero ni un texto entre comillas.")
        pos = m.end()
    return tokens


def parse_condition(text: str) -> Any:
    """Condicion escrita como texto -> expresion declarativa (AND/OR/NOT/EQ...). Sin eval: solo referencias ${...},
    numeros, textos entre comillas, true/false/null, listas [..] y los operadores ==, !=, >, >=, <, <=,
    and/or/not (tambien y/o/no, &&, ||, !) y parentesis. Un valor solo (`${steps.v.ok}`) se cumple si es verdadero."""
    tokens = _tokens(str(text or ""))
    if not tokens:
        raise RecipeError("condicion vacia.")
    pos = 0

    def peek() -> tuple[str, Any] | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> tuple[str, Any]:
        nonlocal pos
        if pos >= len(tokens):
            raise RecipeError("condicion incompleta.")
        pos += 1
        return tokens[pos - 1]

    def value() -> Any:
        kind, tok = take()
        if kind == "val":
            return tok
        if tok == "[":
            items: list[Any] = []
            while peek() != ("op", "]"):
                items.append(value())
                if peek() == ("op", ","):
                    take()
            take()
            return items
        raise RecipeError(f"condicion: se esperaba un valor y llego '{tok}'.")

    def comparison() -> Any:
        if peek() == ("op", "("):
            take()
            inner = disjunction()
            if take() != ("op", ")"):
                raise RecipeError("condicion: falta cerrar un parentesis.")
            return inner
        left = value()
        nxt = peek()
        if nxt and nxt[0] == "op" and nxt[1] in _COMPARE:
            take()
            return {_COMPARE[nxt[1]]: [left, value()]}
        return {"TRUTHY": left}

    def negation() -> Any:
        if peek() == ("op", "not"):
            take()
            return {"NOT": negation()}
        return comparison()

    def conjunction() -> Any:
        items = [negation()]
        while peek() == ("op", "and"):
            take()
            items.append(negation())
        return items[0] if len(items) == 1 else {"AND": items}

    def exclusive() -> Any:
        items = [conjunction()]
        while peek() == ("op", "xor"):
            take()
            items.append(conjunction())
        return items[0] if len(items) == 1 else {"XOR": items}

    def disjunction() -> Any:
        items = [exclusive()]
        while peek() == ("op", "or"):
            take()
            items.append(exclusive())
        return items[0] if len(items) == 1 else {"OR": items}

    expr = disjunction()
    if pos != len(tokens):
        raise RecipeError(f"condicion: sobra '{tokens[pos][1]}'.")
    return expr


def _operand_text(value: Any) -> str:
    return value if isinstance(value, str) and value.startswith("${") else json.dumps(value, ensure_ascii=False)


def condition_text(expr: Any) -> str:
    """La expresion declarativa como texto legible (mensajes al usuario y editor)."""
    if isinstance(expr, str):
        return expr
    if isinstance(expr, bool):
        return "true" if expr else "false"
    if not isinstance(expr, dict) or len(expr) != 1:
        return json.dumps(expr, ensure_ascii=False)
    op, args = next(iter(expr.items()))
    if op in ("AND", "OR", "XOR") and isinstance(args, list):
        parts = [f"({condition_text(a)})" if isinstance(a, dict) and set(a) & {"AND", "OR", "XOR"} else condition_text(a)
                 for a in args]
        return f" {op.lower()} ".join(parts)
    if op == "NOT":
        inner = condition_text(args)
        return f"not ({inner})" if isinstance(args, dict) and set(args) & {"AND", "OR", "XOR"} else "not " + inner
    if op == "TRUTHY":
        return _operand_text(args)
    if op in _TEXT_OPS and isinstance(args, list) and len(args) == 2:
        return f"{_operand_text(args[0])} {_TEXT_OPS[op]} {_operand_text(args[1])}"
    return json.dumps(expr, ensure_ascii=False)


def as_expression(expr: Any) -> Any:
    """Una condicion en texto pasa a la expresion declarativa; las demas quedan igual."""
    return parse_condition(expr) if isinstance(expr, str) else expr


def _expression_problems(expr: Any, where: str) -> list[str]:
    if isinstance(expr, str):
        try:
            expr = parse_condition(expr)
        except RecipeError as exc:
            return [f"{where}: {exc}"]
    if isinstance(expr, bool):
        return []
    if not isinstance(expr, dict) or len(expr) != 1:
        return [f"{where}: expresión lógica inválida; usa AND, OR, NOT, EQ, NE, GT, GTE, LT o LTE."]
    operator, operands = next(iter(expr.items()))
    if operator in {"AND", "OR", "XOR"}:
        if not isinstance(operands, list) or not operands:
            return [f"{where}: {operator} requiere una lista no vacía."]
        return [problem for index, item in enumerate(operands, 1)
                for problem in _expression_problems(item, f"{where}.{operator}[{index}]")]
    if operator == "NOT":
        return _expression_problems(operands, f"{where}.NOT")
    if operator == "TRUTHY":
        return []
    if operator in {"EQ", "NE", "GT", "GTE", "LT", "LTE"}:
        if not isinstance(operands, list) or len(operands) != 2:
            return [f"{where}: {operator} requiere exactamente dos valores."]
        return []
    return [f"{where}: operador desconocido '{operator}'."]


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
    if root == "loop" and parts[1] not in LOOP_FIELDS:
        return f"{where}: '${{{ref}}}' no valida (loop.item, loop.index o loop.count)."
    return None


def _ref_problems(value: Any, inputs: dict[str, Any], earlier: list[str], where: str) -> list[str]:
    """Referencias `${...}` de `value` que no apuntan a una entrada ni a un paso anterior."""
    return [msg for ref in refs(value) if (msg := _check_ref(ref, inputs, earlier, where))]


def _header_problems(recipe: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Formato, nombre, descripcion y entradas de la receta. Devuelve (problemas, entradas validas como objeto)."""
    problems = _unknown("receta", recipe, TOP_KEYS)
    if recipe.get(FORMAT_KEY) != FORMAT_VERSION:
        problems.append(f"'{FORMAT_KEY}' debe ser {FORMAT_VERSION}.")
    for key in ("name", "description"):
        if key in recipe and not isinstance(recipe[key], str):
            problems.append(f"'{key}' debe ser texto.")
    inputs = recipe.get("inputs", {})
    if inputs is None:
        inputs = {}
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
        elif kind == "layer" and isinstance(spec.get("default"), dict):
            problems += layer_problems(spec["default"], where)
    return problems, inputs


def _tool_step_problems(where: str, tool: Any) -> list[str]:
    """Paso que llama a una tool del gateway: que la nombre, que exista y que se permita en una receta."""
    problems: list[str] = []
    if not isinstance(tool, str) or not tool.strip():
        problems.append(f"{where}: 'tool' obligatorio (nombre de la tool del gateway).")
    elif tool in REMOVED_TOOLS:
        problems.append(f"{where}: la tool '{tool}' ya no existe; usa {REMOVED_TOOLS[tool]}.")
    elif tool in FORBIDDEN_TOOLS:
        problems.append(f"{where}: la tool '{tool}' no se permite en una receta (borrado, cambio de workspace "
                        "o validacion de scripts).")
    return problems


def _decision_problems(step: dict[str, Any], control: str, where: str, inputs: dict[str, Any],
                       earlier: list[str]) -> list[str]:
    """IF / ELIF / WHILE...: su condicion (una o, en los multiples, una lista de al menos dos)."""
    problems: list[str] = []
    expression = step.get("expression")
    allowed_expr = (dict, bool, str, list) if control in MULTI else (dict, bool, str)
    if not isinstance(expression, allowed_expr) or expression == "":
        problems.append(f"{where}: escribe la condicion del bloque.")
    elif control in MULTI and isinstance(expression, list):
        if len(expression) < 2:
            problems.append(f"{where}: {control.upper()} necesita al menos dos condiciones.")
        else:
            problems += [problem for index, item in enumerate(expression, 1)
                         for problem in _expression_problems(item, f"{where} {control.upper()}[{index}]")]
    else:
        problems += _expression_problems(expression, where + " expression")
    return problems + _ref_problems(expression, inputs, earlier, where + " expression")


def _for_problems(step: dict[str, Any], where: str, inputs: dict[str, Any], earlier: list[str]) -> list[str]:
    """FOR (count) o FOR EACH (items: referencias a salidas de pasos anteriores)."""
    problems: list[str] = []
    items = step.get("items")
    if items is None:
        if (isinstance(step.get("count"), bool) or not isinstance(step.get("count"), int)
                or not 1 <= step["count"] <= 100):
            problems.append(f"{where}: FOR requiere count entre 1 y 100 o una lista items.")
    elif not isinstance(items, list) or not 1 <= len(items) <= 100:
        problems.append(f"{where}: FOR EACH requiere entre 1 y 100 elementos en items.")
    else:
        for index, item in enumerate(items, 1):
            item_refs = refs(item)
            if not isinstance(item, str) or len(item_refs) != 1 or not item.strip().startswith("${"):
                problems.append(f"{where}: items[{index}] debe ser una referencia a un resultado, p. ej. "
                                "'${steps.ndvi.output_path}'.")
            for ref in item_refs:
                if not ref.startswith("steps."):
                    problems.append(f"{where}: items[{index}] debe apuntar a la salida de un paso anterior.")
                msg = _check_ref(ref, inputs, earlier, f"{where} items[{index}]")
                if msg:
                    problems.append(msg)
    return problems


def _script_problems(step: dict[str, Any], where: str, inputs: dict[str, Any], earlier: list[str]) -> list[str]:
    """Caja Script: codigo en la caja o un archivo .py (uno de los dos), en Python y dentro del tope."""
    problems: list[str] = []
    code, file = step.get("code"), step.get("file")
    has_code = isinstance(code, str) and bool(code.strip())
    has_file = isinstance(file, str) and bool(file.strip())
    if has_code == has_file:
        problems.append(f"{where}: escribe el script en la caja o carga un archivo {SCRIPT_SUFFIX} (uno de los dos).")
    if has_code and len(code) > SCRIPT_MAX_CHARS:
        problems.append(f"{where}: el script supera {SCRIPT_MAX_CHARS} caracteres.")
    if has_file and not refs(file) and Path(file).suffix.lower() != SCRIPT_SUFFIX:
        problems.append(f"{where}: el archivo de script debe ser {SCRIPT_SUFFIX}.")
    if step.get("language", SCRIPT_LANGUAGES[0]) not in SCRIPT_LANGUAGES:
        problems.append(f"{where}: la caja Script solo admite Python ('py').")
    return problems + _ref_problems(file, inputs, earlier, where + " file")


def _workspace_step_problems(step: dict[str, Any], where: str, inputs: dict[str, Any],
                             earlier: list[str]) -> list[str]:
    """Caja Workspace: destino, la salida que copia y, opcional, el nombre del archivo."""
    problems: list[str] = []
    if not isinstance(step.get("workspace"), str) or not step["workspace"].strip():
        problems.append(f"{where}: selecciona el workspace de destino.")
    if not isinstance(step.get("artifact"), str) or not refs(step.get("artifact")):
        problems.append(f"{where}: selecciona una salida de proceso como artefacto.")
    problems += _ref_problems(step.get("artifact"), inputs, earlier, where + " artifact")
    filename = step.get("filename", "")
    if not isinstance(filename, str) or (filename and (Path(filename).name != filename or filename in {".", ".."})):
        problems.append(f"{where}: filename debe ser solo un nombre de archivo.")
    return problems


def _step_problems(n: int, step: Any, inputs: dict[str, Any], earlier: list[str]) -> list[str]:
    """Problemas de UN paso (tool o bloque de control). `earlier`: ids de los pasos anteriores."""
    if not isinstance(step, dict):
        return [f"steps[{n}]: debe ser un objeto."]
    sid = step.get("id")
    where = f"paso {n} ({sid})" if sid else f"paso {n}"
    problems = _unknown(where, step, STEP_KEYS)
    if not isinstance(sid, str) or not _STEP_ID_RE.match(sid):
        problems.append(f"{where}: 'id' obligatorio en minusculas, numeros y _ (p. ej. 'ortho').")
    elif sid in earlier:
        problems.append(f"{where}: 'id' repetido.")
    tool = step.get("tool")
    control = step.get("control")
    if control is not None and control not in CONTROL_TYPES:
        problems.append(f"{where}: bloque de control desconocido.")
    if not control:
        problems += _tool_step_problems(where, tool)
    if "server" in step and not isinstance(step["server"], str):
        problems.append(f"{where}: 'server' debe ser texto.")
    args = step.get("arguments", {})
    if not isinstance(args, dict):
        problems.append(f"{where}: 'arguments' debe ser un objeto.")
        args = {}
    if not control and tool in CODE_TOOLS:
        problems += _code_source_problems(where, tool, args)
    if not control and tool == "gee_export" and any(k in args for k in RETIRED_GEE_EXPORT_ARGS):
        problems.append(f"{where}: gee_export ya no ejecuta scripts (solo exporta un dato del catalogo o un asset); "
                        "usa gee_run_code con el script y su seccion Exportar (export_destination...).")
    for key in _confirm_keys(args):
        problems.append(f"{where}: '{key}' no puede ir en la receta: esa confirmacion la da el usuario al "
                        "ejecutar.")
    if "wait" in step and not isinstance(step["wait"], bool):
        problems.append(f"{where}: 'wait' debe ser true o false.")
    timeout = step.get("timeout_min")
    if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0):
        problems.append(f"{where}: 'timeout_min' debe ser un numero de minutos mayor que 0.")
    if "when" in step:
        problems += _expression_problems(step["when"], where + " when")
    problems += _ref_problems(step.get("when"), inputs, earlier, where + " when")
    if "repeat" in step and (isinstance(step["repeat"], bool) or not isinstance(step["repeat"], int)
                              or not 1 <= step["repeat"] <= 100):
        problems.append(f"{where}: 'repeat' debe ser un entero entre 1 y 100.")
    problems += _ref_problems([args, step.get("items")], inputs, earlier, where)
    if control in DECISIONS:
        problems += _decision_problems(step, control, where, inputs, earlier)
    if control == "for":
        problems += _for_problems(step, where, inputs, earlier)
    if control == "script":
        problems += _script_problems(step, where, inputs, earlier)
    if control == "workspace":
        problems += _workspace_step_problems(step, where, inputs, earlier)
    if control == "timer" or "timer" in step:
        problems += _timer_problems(step.get("timer"), where)
        if isinstance(step.get("timer"), dict):
            problems += _ref_problems(step["timer"].get("path"), inputs, earlier, where + " timer.path")
    if "message" in step and not isinstance(step["message"], str):
        problems.append(f"{where}: 'message' debe ser texto.")
    if control in {"notify", "stop"}:
        if not str(step.get("message") or "").strip():
            problems.append(f"{where}: escribe el mensaje del bloque {'Notify' if control == 'notify' else 'Stop'}.")
        problems += _ref_problems(step.get("message"), inputs, earlier, where + " message")
    if "crs" in step:
        problems += crs_problems(step["crs"], where)
    return problems


def _link_problems(links: list[Any], step_by_id: dict[str, dict[str, Any]], step_ids: list[str]
                   ) -> tuple[list[str], list[tuple[str, str, str]], set[tuple[str, str]]]:
    """Cada conexion [origen, destino, puerto]: pasos que existen, puerto que el origen tiene, sin duplicados y en el
    orden de `steps`. Devuelve (problemas, conexiones validas, salidas (paso, puerto) conectadas)."""
    problems: list[str] = []
    valid_links: list[tuple[str, str, str]] = []
    seen_links: set[tuple[str, str, str]] = set()
    connected: set[tuple[str, str]] = set()
    step_order = {sid: index for index, sid in enumerate(step_ids)}
    for index, edge in enumerate(links, 1):
        where = f"layout.links[{index}]"
        if not isinstance(edge, (list, tuple)) or len(edge) not in {2, 3}:
            problems.append(f"{where} debe ser [origen, destino] o [origen, destino, puerto].")
            continue
        source, target = edge[0], edge[1]
        port = edge[2] if len(edge) == 3 else "output_1"
        if not isinstance(source, str) or source not in step_by_id:
            problems.append(f"{where}: paso de origen desconocido '{source}'.")
            continue
        if not isinstance(target, str) or target not in step_by_id:
            problems.append(f"{where}: paso de destino desconocido '{target}'.")
            continue
        if source == target:
            problems.append(f"{where}: un paso no puede conectarse consigo mismo.")
            continue
        source_control = step_by_id[source].get("control")
        allowed_ports = ({"output_1", "output_2"} if source_control in TWO_WAY
                         else set() if source_control == "stop" else {"output_1"})
        if port not in allowed_ports:
            problems.append(f"{where}: el paso '{source}' no tiene una salida '{port}'.")
            continue
        normalized = (source, target, port)
        if normalized in seen_links:
            problems.append(f"{where}: conexión duplicada '{source}' → '{target}'.")
            continue
        seen_links.add(normalized)
        connected.add((source, port))
        valid_links.append(normalized)
        if step_order[source] >= step_order[target]:
            problems.append(f"{where}: '{source}' debe aparecer antes de '{target}' en steps.")
    return problems, valid_links, connected


def _has_cycle(graph: dict[str, set[str]], step_ids: list[str]) -> bool:
    """True si las conexiones forman un ciclo (orden topologico de Kahn incompleto)."""
    indegree = {sid: 0 for sid in step_ids}
    for targets in graph.values():
        for target in targets:
            if target in indegree:
                indegree[target] += 1
    queue = [sid for sid, degree in indegree.items() if degree == 0]
    visited = 0
    while queue:
        source = queue.pop()
        visited += 1
        for target in graph.get(source, set()):
            if target in indegree:
                indegree[target] -= 1
                if indegree[target] == 0:
                    queue.append(target)
    return visited != len(indegree)


def _control_link_problems(control_steps: list[dict[str, Any]], step_by_id: dict[str, dict[str, Any]],
                           valid_links: list[tuple[str, str, str]], connected: set[tuple[str, str]],
                           graph: dict[str, set[str]], roots: dict[str, dict[str, set[str]]]) -> list[str]:
    """Salidas obligatorias de cada bloque de control, la entrada No de ELIF/ELSE y el cuerpo de FOR."""
    problems: list[str] = []
    for step in control_steps:
        sid, kind = step.get("id"), step.get("control")
        if kind in TWO_WAY:
            # Decision sin salida "no": si no se cumple, la receta se detiene y avisa.
            needed = ("output_1",) if kind in DECISIONS else ("output_1", "output_2")
            for port in needed:
                if (sid, port) not in connected:
                    problems.append(f"Bloque {sid} necesita conectar la salida {port}.")
        if kind in {"elif", "else"}:
            parents = [(source, port) for source, target, port in valid_links
                       if target == sid and step_by_id[source].get("control") in {"if", "elif"}]
            if len(parents) != 1 or parents[0][1] != "output_2":
                problems.append(f"Bloque {sid} requiere una entrada No desde un IF o ELIF.")
        if kind == "for":
            body = reachable(graph, roots.get(sid, {}).get("output_1", set()))
            exits = reachable(graph, roots.get(sid, {}).get("output_2", set()))
            body -= exits
            if not body:
                problems.append(f"FOR {sid} requiere al menos un paso en el cuerpo antes de su salida.")
            nested = [body_id for body_id in body if step_by_id.get(body_id, {}).get("control") == "for"]
            if nested:
                problems.append(f"FOR anidados no están soportados: {sid} contiene {nested}.")
    return problems


def _layout_problems(layout: Any, steps: list[Any]) -> list[str]:
    """El layout del editor: posiciones de pasos que existen y conexiones validas, sin ciclos, con las salidas que
    piden los bloques de control."""
    control_steps = [s for s in steps if isinstance(s, dict) and s.get("control")]
    if layout is None:
        return (["La receta usa bloques de control, pero no tiene layout.links para definir sus ramas."]
                if control_steps else [])
    if not isinstance(layout, dict):
        return ["'layout' debe ser un objeto (posiciones del editor visual)."]
    problems = _unknown("layout", layout, LAYOUT_KEYS)
    step_ids = [s.get("id") for s in steps if isinstance(s, dict) and isinstance(s.get("id"), str)]
    step_by_id = {s.get("id"): s for s in steps if isinstance(s, dict) and isinstance(s.get("id"), str)}
    nodes = layout.get("nodes", {})
    if not isinstance(nodes, dict):
        problems.append("layout.nodes debe ser un objeto de posiciones por id de paso.")
    else:
        problems += [f"layout.nodes: no existe el paso '{node_id}'." for node_id in nodes if node_id not in step_by_id]
    links = layout.get("links", [])
    if not isinstance(links, list):
        return problems + ["layout.links debe ser una lista de conexiones."]
    link_problems, valid_links, connected = _link_problems(links, step_by_id, step_ids)
    problems += link_problems
    graph, roots = layout_graph({"layout": {"links": valid_links}})
    if _has_cycle(graph, step_ids):
        problems.append("layout.links contiene un ciclo; usa los puertos de salida de FOR para modelar repeticiones.")
    return problems + _control_link_problems(control_steps, step_by_id, valid_links, connected, graph, roots)


def _outputs_problems(recipe: dict[str, Any], inputs: dict[str, Any], earlier: list[str]) -> list[str]:
    outputs = recipe.get("outputs", {})
    if outputs is None:
        return []
    if not isinstance(outputs, dict):
        return ["'outputs' debe ser un objeto {nombre: '${steps.<id>.<campo>}'}."]
    return [msg for name, value in outputs.items() for msg in _ref_problems(value, inputs, earlier, f"outputs.{name}")]


def check(recipe: dict[str, Any]) -> list[str]:
    """Problemas de la receta que se ven sin ejecutarla (vacio = se puede ejecutar)."""
    recipe = upgrade(recipe)
    if not isinstance(recipe, dict):
        return ["La receta debe ser un objeto JSON."]
    problems, inputs = _header_problems(recipe)
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        return problems + ["'steps' debe ser una lista con al menos un paso."]
    if len(steps) > MAX_STEPS:
        problems.append(f"La receta tiene {len(steps)} pasos (max. {MAX_STEPS}).")
    earlier: list[str] = []
    for n, step in enumerate(steps, 1):
        problems += _step_problems(n, step, inputs, earlier)
        if isinstance(step, dict) and isinstance(step.get("id"), str):
            earlier.append(step["id"])
    problems += _layout_problems(recipe.get("layout"), steps)
    return problems + _outputs_problems(recipe, inputs, earlier)


def evaluate_when(expr: Any, context: dict[str, Any]) -> bool:
    """Evalua condiciones declarativas (o escritas como texto); no ejecuta codigo arbitrario."""
    expr = as_expression(expr)
    if isinstance(expr, bool):
        return expr
    if not isinstance(expr, dict) or len(expr) != 1:
        raise RecipeError("Expresion when invalida: usa AND, OR, NOT, EQ, NE, GT, GTE, LT o LTE.")
    op, args = next(iter(expr.items()))
    if op in ("AND", "OR", "XOR"):
        if not isinstance(args, list) or not args:
            raise RecipeError(f"{op} requiere una lista no vacia.")
        values = [evaluate_when(item, context) for item in args]
        if op == "XOR":
            return sum(values) == 1                   # exactamente una se cumple
        return all(values) if op == "AND" else any(values)
    if op == "NOT":
        return not evaluate_when(args, context)
    if op == "TRUTHY":
        return bool(resolve(args, context))
    if op in ("EQ", "NE", "GT", "GTE", "LT", "LTE") and isinstance(args, list) and len(args) == 2:
        left, right = (resolve(v, context) for v in args)
        if op not in ("EQ", "NE"):
            left, right = _sized(left, right), _sized(right, left)
        try:
            return {"EQ": lambda: left == right, "NE": lambda: left != right, "GT": lambda: left > right,
                    "GTE": lambda: left >= right, "LT": lambda: left < right, "LTE": lambda: left <= right}[op]()
        except TypeError as exc:
            shown = [condition_text(a) for a in args]
            raise RecipeError(f"No se puede comparar {shown[0]} ({_kind_of(left)}) {_TEXT_OPS[op]} {shown[1]} "
                              f"({_kind_of(right)}): elige un campo numerico o de texto (p. ej. 'count').") from exc
    raise RecipeError(f"Operador when no valido: {op}.")


def layer_problems(spec: Any, where: str) -> list[str]:
    """Subconjunto de una base como entrada: {"source": "spatial_db"|"postgis", "db"|"conn", "table", "where"}."""
    if not isinstance(spec, dict):
        return [f"{where}: la capa debe ser una ruta o un objeto con source y table."]
    problems = _unknown(where, spec, LAYER_KEYS)
    source = spec.get("source")
    if source not in LAYER_SOURCES:
        return problems + [f"{where}: 'source' debe ser {' o '.join(LAYER_SOURCES)}."]
    if not str(spec.get(LAYER_SOURCES[source]) or "").strip():
        problems.append(f"{where}: falta '{LAYER_SOURCES[source]}' (la base de datos).")
    if not str(spec.get("table") or "").strip():
        problems.append(f"{where}: falta 'table' (la tabla o capa).")
    if "where" in spec and not isinstance(spec["where"], str):
        problems.append(f"{where}: 'where' debe ser texto (filtro SQL).")
    return problems


def _timer_problems(timer: Any, where: str) -> list[str]:
    """Problemas de la llave `timer` de una caja Timer (ver TIMER_MODES)."""
    if not isinstance(timer, dict):
        return [f"{where}: la caja Timer necesita 'timer' con su modo (duration, until o file)."]
    problems = _unknown(where + " timer", timer, TIMER_KEYS)
    mode = timer.get("mode")
    if mode not in TIMER_MODES:
        return problems + [f"{where}: timer.mode debe ser uno de {list(TIMER_MODES)}."]
    if mode == "duration":
        seconds = timer.get("seconds")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= TIMER_MAX_S:
            problems.append(f"{where}: timer.seconds debe estar entre 1 y {TIMER_MAX_S} (24 h).")
    elif mode == "until":
        if not isinstance(timer.get("time"), str) or not _TIME_RE.match(timer["time"]):
            problems.append(f"{where}: timer.time debe ser una hora HH:MM de 24 h (p. ej. '22:30').")
    else:
        if not isinstance(timer.get("path"), str) or not timer["path"].strip():
            problems.append(f"{where}: timer.path debe ser la ruta del archivo que se espera.")
        limit = timer.get("timeout_min", TIMER_DEFAULT_MIN)
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 0 < limit <= TIMER_MAX_MIN:
            problems.append(f"{where}: timer.timeout_min debe estar entre 1 y {TIMER_MAX_MIN} (24 h).")
    return problems


def crs_problems(crs: Any, where: str) -> list[str]:
    if not isinstance(crs, dict):
        return [f"{where}: 'crs' debe ser un objeto {{mode, epsg}}."]
    problems = _unknown(where + " crs", crs, CRS_KEYS)
    mode = crs.get("mode")
    if mode not in CRS_MODES:
        problems.append(f"{where}: crs.mode debe ser uno de {list(CRS_MODES)}.")
    epsg = crs.get("epsg")
    if mode == "manual" and (isinstance(epsg, bool) or not isinstance(epsg, int) or epsg <= 0):
        problems.append(f"{where}: CRS manual sin EPSG (p. ej. 32718).")
    elif epsg is not None and (isinstance(epsg, bool) or not isinstance(epsg, int)):
        problems.append(f"{where}: crs.epsg debe ser un numero entero.")
    return problems


def _sized(value: Any, other: Any) -> Any:
    """Una lista u objeto comparado (>, >=, <, <=) con un numero cuenta por su cantidad de elementos:
    `${steps.search.scenes} >= 1` = hay al menos una escena."""
    is_number = isinstance(other, (int, float)) and not isinstance(other, bool)
    return len(value) if is_number and isinstance(value, (list, dict)) else value


def _kind_of(value: Any) -> str:
    if isinstance(value, bool):
        return "verdadero/falso"
    if isinstance(value, (int, float)):
        return "numero"
    if isinstance(value, str):
        return "texto"
    if isinstance(value, list):
        return "lista"
    if isinstance(value, dict):
        return "objeto"
    return "vacio" if value is None else type(value).__name__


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


def clean_path(value: Any) -> Any:
    """Ruta pegada desde el explorador de Windows ("Copiar como ruta de acceso" agrega comillas): sin comillas que la
    rodeen ni espacios sobrantes."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def _coerce(value: Any, kind: str) -> Any:
    """Valores que llegan como texto (CLI, --param) al tipo declarado."""
    if kind == "path":
        return clean_path(value)
    if kind == "layer":
        if isinstance(value, str) and value.strip().startswith("{"):
            try:
                return json.loads(value)
            except ValueError:
                return value
        return clean_path(value)
    if not isinstance(value, str) or kind == "string":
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
            value = clean_path(spec["default"]) if kind in ("path", "layer") else spec["default"]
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
        },
        "steps": [
            {"id": "reproject", "tool": "run_processing", "server": "qgis",
             "arguments": {"algorithm": "gdal:warpreproject",
                           "parameter": {"INPUT": "${inputs.dem}", "TARGET_CRS": "EPSG:${workspace.epsg}",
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
