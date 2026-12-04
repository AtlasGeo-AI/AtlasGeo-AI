# ==============================================================================
# SCRIPT_ID: colab_scripts
# DESCRIPTION: De cuaderno a tool: las celdas de codigo que funcionaron se guardan, a pedido del usuario, como tool
#   reutilizable de Colab en ~/.atlasgeo/tools/colab/ (codigo <nombre>.py + ficha <nombre>.json), junto a las tools de
#   los demas programas: se listan, buscan y quitan con el registro comun (`atlasgeo tools`, Sistema > Tools) y el
#   cerebro guarda solo su referencia (que hace, parametros, como ejecutarla), que se borra al quitarla. Lo variable
#   va en un diccionario literal PARAMS = {...}; al ejecutarla se reemplazan solo los valores indicados.
# INPUTS: {"cells": "celdas del cuaderno en orden", "script_id": "str", "description": "str", "params": "dict"}
# OUTPUTS: {"dict": "tool guardada, quitada o registro de su ejecucion"}
# DEPENDENCIES: [tools.tool_registry, tools.script_registry]
# EPSG_TARGET: n/a
# ==============================================================================
"""Tools reutilizables de Colab hechas desde el cuaderno."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError

SERVER = "colab"
TOOLS_LABEL = "Google Colab"               # nombre del programa en Sistema > Tools
PARAMS_NAME = "PARAMS"
RUN_TOOL = "colab_run_script"
TOOL_ID_PREFIX = "atlasgeoai:"           # mismo formato de id que las tools de las cajas de los demas programas
DEPENDENCIES = "[colab]"
OK_STATUS = "ok"
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,63}$")
PARAMS_HINT = (f"Pon lo que cambia entre corridas (rutas, fechas, umbrales, nombres de capa) en un diccionario "
               f"{PARAMS_NAME} = {{...}} con valores literales en una celda, y usalo en el codigo como "
               f"{PARAMS_NAME}['clave'].")


def _params_node(code: str) -> ast.Assign | None:
    """La asignacion `PARAMS = {...}` de nivel superior (la primera)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ColabError(f"El codigo del cuaderno no es Python valido: {exc}") from exc
    return next((n for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                 and isinstance(n.targets[0], ast.Name) and n.targets[0].id == PARAMS_NAME), None)


def params_of(code: str) -> dict[str, Any]:
    node = _params_node(code)
    if node is None:
        raise ColabError(f"El codigo no define {PARAMS_NAME}. {PARAMS_HINT}")
    try:
        value = ast.literal_eval(node.value)
    except ValueError as exc:
        raise ColabError(f"{PARAMS_NAME} debe tener solo valores literales (texto, numeros, listas). {PARAMS_HINT}") from exc
    if not isinstance(value, dict) or not value:
        raise ColabError(f"{PARAMS_NAME} debe ser un diccionario con al menos un valor. {PARAMS_HINT}")
    return value


def _cell_codes(cells: list[dict[str, Any]]) -> list[str]:
    """Codigo de las celdas ejecutadas sin error, en el orden del cuaderno."""
    from atlasgeo_ai.builtin_mcps.colab.engine import session

    codes = []
    for cell in cells:
        record = session.read_execution(str(cell.get("exec") or "")) if isinstance(cell, dict) else None
        if record and record.get("status") == OK_STATUS and str(record.get("code") or "").strip():
            codes.append(str(record["code"]).strip())
    if not codes:
        raise ColabError("El cuaderno no tiene celdas de codigo que hayan funcionado.")
    return codes


def _folder() -> Path:
    from atlasgeo_ai.paths import tools_dir

    return tools_dir(SERVER)


def _card(name: str, description: str, params: dict[str, Any]) -> dict[str, Any]:
    example = json.dumps(params, ensure_ascii=False)
    return {"tool_id": TOOL_ID_PREFIX + name, "name": name, "server": SERVER, "display_name": name,
            "description": description, "run_tool": RUN_TOOL,
            "run_with": f"{RUN_TOOL}(script_id='{name}', params={example})",
            "parameters": [{"name": k, "type": type(v).__name__, "optional": True, "default": v,
                            "description": f"valor guardado: {v!r}"} for k, v in params.items()]}


def save(cells: list[dict[str, Any]], script_id: str, description: str) -> dict[str, Any]:
    """Guarda las celdas que funcionaron como tool de Colab (codigo + ficha) y registra su referencia en el cerebro.
    Mismo nombre con otro codigo: reemplaza (la version anterior queda en `_versions/`)."""
    from atlasgeo_ai.tools import script_registry, tool_registry

    name, description = str(script_id or "").strip(), " ".join(str(description or "").split())
    if not _NAME.match(name):
        raise ColabError("El nombre de la tool: letras, numeros y _, empezando por letra (p. ej. clasificar_umbral).")
    if not description:
        raise ColabError("Indica que hace la tool (una frase): es lo que el cerebro compara con la tarea.")
    code = "\n\n".join(_cell_codes(cells)) + "\n"
    params = params_of(code)
    style = script_registry.style_only_reason(code, name, description)
    if style:
        return {"saved": False, "style_only": True, "script_id": name, "hint": style}
    folder = _folder()
    duplicate = script_registry.find_duplicate(code, folder, ignore=name)
    if duplicate:
        return {"saved": False, "duplicate_of": duplicate, "script_id": duplicate,
                "hint": f"Ya existe como '{duplicate}': ejecutala con otros valores en vez de guardarla de nuevo."}
    text = script_registry.contract_header(
        name, description, "py", inputs=json.dumps({k: type(v).__name__ for k, v in params.items()}),
        dependencies=DEPENDENCIES) + code
    dest = folder / f"{name}.py"
    card_path = dest.with_suffix(tool_registry.CARD_SUFFIX)
    card = _card(name, description, params)
    if dest.is_file() and script_registry.normalized_hash(dest.read_text(encoding="utf-8")) == \
            script_registry.normalized_hash(text) and card_path.is_file():
        return {"saved": False, "unchanged": True, "script_id": name, "path": str(dest), "params": params}
    folder.mkdir(parents=True, exist_ok=True)
    previous = script_registry.archive_previous(dest, text) if dest.is_file() else None
    dest.write_text(text, encoding="utf-8")
    card_path.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    out = {"saved": True, "script_id": name, "path": str(dest), "params": params, "run_with": card["run_with"],
           "brain": tool_registry.remember(name, SERVER)}
    if previous is not None:
        out["replaced_version"] = str(previous)
    return out


def list_saved() -> list[dict[str, Any]]:
    from atlasgeo_ai.tools import tool_registry

    return [{"script_id": c["name"], "description": c.get("description", ""),
             "params": {p["name"]: p.get("default") for p in c.get("parameters", [])}}
            for c in tool_registry.iter_tools(SERVER)]


def remove(script_id: str) -> dict[str, Any]:
    """Quita la tool: su codigo se archiva en `_versions/`, su ficha se borra y su referencia sale del cerebro."""
    from atlasgeo_ai.tools import tool_registry

    res = tool_registry.remove(str(script_id or "").strip(), SERVER)
    if res.get("error"):
        raise ColabError(res["error"])
    return res


def code_with(script_id: str, overrides: dict[str, Any] | None) -> str:
    """Codigo de la tool con los valores de PARAMS reemplazados por `overrides` (solo claves que ya existen)."""
    from atlasgeo_ai.tools import tool_registry

    card = tool_registry.find(str(script_id or "").strip(), SERVER)
    if card is None:
        raise ColabError(f"No hay una tool de Colab llamada {script_id!r} (colab_scripts para verlas).")
    code = Path(card["path"]).read_text(encoding="utf-8")
    overrides = dict(overrides or {})
    if not overrides:
        return code
    unknown = sorted(set(overrides) - set(params_of(code)))
    if unknown:
        raise ColabError(f"Parametros que la tool no tiene: {', '.join(unknown)}.")
    lines = code.splitlines()
    lines.insert(_params_node(code).end_lineno, f"{PARAMS_NAME}.update({overrides!r})")
    return "\n".join(lines) + "\n"


def lineage(script_id: str, params: dict[str, Any] | None) -> dict[str, Any]:
    """Linaje de la celda que ejecuta una tool guardada (va al informe)."""
    return {"script": {"id": script_id, "params": dict(params or {})}}


def run(colab: Any, script_id: str, params: dict[str, Any] | None = None, *, caller: str = "user") -> dict[str, Any]:
    """Ejecuta una tool de Colab en la maquina, como una celda mas, con sus valores reemplazados."""
    return colab.run(code_with(script_id, params), source=caller, lineage=lineage(script_id, params))
