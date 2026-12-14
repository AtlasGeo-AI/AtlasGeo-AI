"""Parte de AtlasGeo AI -- tools reutilizables de la caja AtlasGeo-AI de ArcGIS Pro.

Una tool es un ``.py`` con una clase de herramienta de caja de Python (``getParameterInfo`` + ``execute``) llamada
como el archivo, en ``<perfil AtlasGeo>/tools/arcgispro/``, junto a la caja ``AtlasGeo-AI.pyt`` que la carga y a su
ficha ``<nombre>.json`` (descripcion, parametros y salidas leidos con arcpy al validarla), que el gateway usa para
listarla y buscarla sin abrir ArcGIS Pro. ``call_worker`` es la funcion del servidor que ejecuta un pedido en el
worker de arcpy (se recibe para no importar ``server``).
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Awaitable, Callable

ALIAS = "atlasgeoai"                 # alias de la caja: las tools son arcpy.atlasgeoai.<nombre>
SERVER = "arcgispro"
TOOLBOX_NAME = "AtlasGeo-AI.pyt"
TOOLBOX_SOURCE = Path(__file__).resolve().parent / TOOLBOX_NAME
TEMPLATE_FILE = Path(__file__).resolve().parent / "templates" / "atlasgeo_tool.py"
LIVE_RUN_FILE = Path(__file__).resolve().parent / "templates" / "run_tool_live.py"   # ejecuta una tool dentro de Pro
REFRESH_ACTION = "refresh_atlasgeo_toolbox"    # accion del add-in: anade o recarga la caja en el proyecto abierto
REFRESH_MIN_BRIDGE = "1.9.0"                   # primera version del add-in con esa accion
TEMPLATE_TOOL = "atlasgeo_tool_template_arcgis"
TOOL_MARKS = ("def getParameterInfo", "def execute")
RUN_TOOL = "run_arcpy_tool"

CallWorker = Callable[[str, dict, float], Awaitable[dict]]


def tools_folder() -> Path:
    from atlasgeo_ai.paths import tools_dir

    return tools_dir(SERVER)


def tool_id(name: str) -> str:
    return f"{ALIAS}:{name}"


def run_with(name: str) -> str:
    return f"{RUN_TOOL}(toolbox='{ALIAS}', tool_name='{name}', params={{...}})"


def ensure_toolbox() -> Path:
    """La caja AtlasGeo-AI.pyt en la carpeta de tools (se copia o actualiza desde AtlasGeo si cambio)."""
    folder = tools_folder()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / TOOLBOX_NAME
    source = TOOLBOX_SOURCE.read_text(encoding="utf-8")
    if not target.is_file() or target.read_text(encoding="utf-8") != source:
        target.write_text(source, encoding="utf-8")
    return target


def name_problem(name: str, code: str) -> str | None:
    """Por que no se puede guardar (None si se puede)."""
    from atlasgeo_ai.tools import tool_registry

    problem = tool_registry.name_rule_problem(name, "area_poligonos")
    if problem:
        return problem
    if not all(mark in code for mark in TOOL_MARKS) or f"class {name}" not in code:
        return (f"Una tool de ArcGIS Pro es una clase `{name}` con getParameterInfo y execute (plantilla: "
                f"{TEMPLATE_TOOL}). Este codigo no lo es: se puede ejecutar con run_arcpy_code, pero no guardar.")
    return None


def template() -> str:
    """Plantilla comentada de una tool de la caja AtlasGeo-AI."""
    return TEMPLATE_FILE.read_text(encoding="utf-8")


def live_run_code() -> str:
    """Fragmento fijo que ejecuta una tool de la caja dentro de la sesion abierta de Pro (con ARGS)."""
    return LIVE_RUN_FILE.read_text(encoding="utf-8")


def _card(name: str, report: dict) -> dict:
    from atlasgeo_ai.tools import tool_registry

    return tool_registry.make_card(name, SERVER, tool_id(name), RUN_TOOL, run_with(name), report)


async def _validate(name: str, code: str, test_parameters: dict, call_worker: CallWorker, timeout: float) -> dict:
    """Valida la tool con arcpy desde una copia temporal de la caja (nunca toca la caja instalada)."""
    folder = Path(tempfile.mkdtemp(prefix="atlasgeoai_tool_"))
    try:
        shutil.copyfile(TOOLBOX_SOURCE, folder / TOOLBOX_NAME)
        (folder / f"{name}.py").write_text(code, encoding="utf-8")
        outcome = await call_worker("validate_atlasgeo_tool", {
            "toolbox": str(folder / TOOLBOX_NAME), "tool": name, "alias": ALIAS,
            "parameters": dict(test_parameters or {})}, timeout)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if outcome.get("status") != "ok":
        return {"error": outcome.get("message") or "la tool fallo al validarla", "error_type": outcome.get("error_type")}
    return outcome["result"]


async def save(name: str, code: str, test_parameters: dict, call_worker: CallWorker, *, overwrite: bool = False,
               timeout: float = 600.0) -> dict[str, Any]:
    """Valida la tool con arcpy y, si funciona, la instala en la caja AtlasGeo-AI con su ficha."""
    from atlasgeo_ai.tools import tool_registry

    dest = tools_folder() / f"{name}.py"
    problem = name_problem(name, code) or tool_registry.exists_problem(dest, tool_id(name), overwrite)
    if problem:
        return {"saved": False, "error": problem}
    report = await _validate(name, code, test_parameters, call_worker, timeout)
    if report.get("status") != "ok":
        return {"saved": False, **report}
    card = _card(name, report)
    group_error = tool_registry.group_problem(card["group"])
    if group_error:
        return {"saved": False, "error": group_error}
    toolbox = ensure_toolbox()
    out = tool_registry.install(dest, code, card)
    out.update(toolbox=str(toolbox), test_result=report.get("result"), messages=report.get("messages"))
    return out
