# ==============================================================================
# SCRIPT_ID: metashape_ops_tools
# DESCRIPTION: Tools reutilizables de AtlasGeo-AI para Metashape (lado del servidor): validarlas en Metashape sin
#   ventana con sus parametros de prueba (el proyecto se abre en solo lectura: no cambia), instalarlas en
#   ~/.atlasgeo/tools/metashape/ con su ficha .json, recargar el menu AtlasGeo-AI > Tools de la ventana conectada y
#   ejecutarlas. Metashape no tiene caja de herramientas: el menu hace ese papel.
# INPUTS: {"name": "str", "code": "str", "test_parameters": "dict (+ project/chunk reservados)"}
# OUTPUTS: {"dict": "saved/tool_id/card o error; resultado de la tool"}
# DEPENDENCIES: [session.manager, ops.common, tools.script_registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.ops.common import where
from atlasgeo_ai.builtin_mcps.metashape.session import manager

SERVER = "metashape"
ALIAS = "atlasgeoai"
CARD_SUFFIX = ".json"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,62}$")
TOOL_MARK = "def execute(self, ctx"
TEMPLATE_FILE = Path(__file__).resolve().parent.parent / "templates" / "atlasgeo_tool.py"
TEMPLATE_TOOL = "atlasgeo_tool_template_metashape"
RUN_TOOL = "run_metashape_tool"
RESERVED_TEST_KEYS = ("project", "chunk")      # en test_parameters: donde se prueba, no parametros de la tool
VALIDATE_TIMEOUT_S = 1800.0


def tools_folder() -> Path:
    from atlasgeo_ai.paths import tools_dir

    return tools_dir(SERVER)


def tool_id(name: str) -> str:
    return f"{ALIAS}:{name}"


def run_with(name: str) -> str:
    return f"{RUN_TOOL}(tool='{name}', params={{...}}, project=..., chunk=...)"


def template() -> str:
    return TEMPLATE_FILE.read_text(encoding="utf-8")


def name_problem(name: str, code: str) -> str | None:
    """Por que no se puede guardar (None si se puede)."""
    if not NAME_PATTERN.match(name or ""):
        return "tool_name: minusculas, numeros y '_' (3-63 caracteres, empieza por letra), p. ej. resumen_alineacion"
    if TOOL_MARK not in code or f"class {name}" not in code or "parameters" not in code:
        return (f"Una tool de Metashape es una clase `{name}` con `parameters` y `execute(self, ctx, params)` "
                f"(plantilla: {TEMPLATE_TOOL}). Este codigo no lo es: se puede ejecutar con run_metashape_code, "
                "pero no guardar.")
    return None


def _card(name: str, report: dict) -> dict:
    return {
        "tool_id": tool_id(name), "name": name, "server": SERVER,
        "display_name": report.get("display_name") or name, "description": report.get("description") or "",
        "group": report.get("group") or "",
        "parameters": report.get("parameters") or [], "outputs": [],
        "run_tool": RUN_TOOL, "run_with": run_with(name), "updated": datetime.now().isoformat(timespec="seconds"),
    }


def _validate(name: str, code: str, test_parameters: dict) -> dict:
    """Ejecuta la tool nueva en Metashape sin ventana desde una copia temporal del .py (el proyecto, en solo lectura)."""
    values = dict(test_parameters or {})
    project, chunk = (values.pop(key, None) for key in RESERVED_TEST_KEYS)
    folder = Path(tempfile.mkdtemp(prefix="atlasgeoai_tool_"))
    try:
        staged = folder / f"{name}.py"
        staged.write_text(code, encoding="utf-8")
        return manager.call("validate_atlas_tool", {"path": str(staged), "params": values}, project=project,
                            chunk=chunk, target="headless", timeout=VALIDATE_TIMEOUT_S)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _refresh_window_menu() -> dict | None:
    """Recarga el menu de tools de la ventana conectada (None si no hay ninguna)."""
    if manager.SESSION.mode() == manager.MODE_NONE:
        return None
    return manager.call("refresh_atlas_menu", target="live", timeout=60.0)


def save_impl(name: str, code: str, test_parameters: dict, overwrite: bool = False) -> dict[str, Any]:
    """Valida la tool en Metashape y, si funciona, la instala con su ficha y recarga el menu de la ventana."""
    problem = name_problem(name, code)
    if problem:
        return {"saved": False, "error": problem}
    dest = tools_folder() / f"{name}.py"
    if dest.is_file() and not overwrite:
        return {"saved": False, "error": f"Ya existe la tool {tool_id(name)}: reutilizala, o pasa overwrite=true para "
                                         "reemplazarla (la version anterior se archiva)."}
    report = _validate(name, code, test_parameters)
    if report.get("status") != "ok":
        return {"saved": False, "error": report.get("error") or "la tool fallo al validarla",
                **({"traceback": report["traceback"]} if report.get("traceback") else {})}

    from atlasgeo_ai.tools import script_registry, tool_registry   # versiones en _versions/ y regla del grupo

    group_error = tool_registry.group_problem(report.get("group"))
    if group_error:
        return {"saved": False, "error": group_error}

    dest.parent.mkdir(parents=True, exist_ok=True)
    previous = script_registry.archive_previous(dest, code)
    dest.write_text(code, encoding="utf-8")
    card = _card(name, report)
    dest.with_suffix(CARD_SUFFIX).write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out: dict[str, Any] = {"saved": True, "tool_id": card["tool_id"], "path": str(dest), "card": card,
                           "test_result": report.get("result")}
    if previous is not None:
        out["replaced_version"] = str(previous)
    menu = _refresh_window_menu()
    if menu is not None:
        out["metashape_menu"] = menu
    return out


def run_impl(tool: str, params: dict, project: str | None, chunk: Any, target: str, timeout: float) -> dict[str, Any]:
    """Ejecuta una tool instalada: en tu ventana si esta conectada, si no sin ventana (con `project`)."""
    if not (tools_folder() / f"{tool}.py").is_file():
        return {"error": f"No existe la tool {tool_id(tool)} (list_generated_scripts muestra las instaladas)."}
    dest, err = where(target, project, needs_project=False)
    if err:
        return err
    return manager.call("run_atlas_tool", {"tool": tool, "params": dict(params or {})}, project=project, chunk=chunk,
                        target=dest, timeout=timeout)
