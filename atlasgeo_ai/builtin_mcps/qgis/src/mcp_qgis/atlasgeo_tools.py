"""Tools reutilizables del grupo AtlasGeo-AI de QGIS: validarlas con QGIS, instalarlas con su ficha y recargar el grupo.

Una tool es un ``.py`` con una clase ``QgsProcessingAlgorithm`` en ``QGIS_TOOLS_PATH`` (``~/.atlasgeo/tools/qgis/``)
mas su ficha ``<nombre>.json`` (descripcion, parametros y salidas leidos de QGIS al validarla), que el gateway usa
para listarla y buscarla sin abrir QGIS. El grupo AtlasGeo-AI de la Caja de herramientas solo carga los ``.py``.
"""

import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from src.mcp_qgis import connection, snippet_runner
from src.setting.config import QGIS_TOOLS_PATH

PROVIDER_ID = "atlasgeoai"
CARD_SUFFIX = ".json"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,62}$")
REFRESH_COMMAND = "refresh_atlasgeo_tools"
RUN_TOOL = "run_processing"          # herramienta del servidor que ejecuta las tools del grupo
NOT_FOUND = "not found"              # error de Processing (con o sin ventana) cuando el algoritmo no esta registrado
TEMPLATE_TOOL = "atlasgeo_tool_template"
TEMPLATE_FILE = Path(__file__).resolve().parent / "templates" / "atlasgeo_tool.py"


def tool_id(name: str) -> str:
    return f"{PROVIDER_ID}:{name}"


def name_problem(name: str, code: str) -> str | None:
    """Por que no se puede guardar (None si se puede)."""
    if not NAME_PATTERN.match(name or ""):
        return "tool_name: minusculas, numeros y '_' (3-63 caracteres, empieza por letra), p. ej. area_poligonos"
    if "QgsProcessingAlgorithm" not in code:
        return (f"Una tool de QGIS es una clase QgsProcessingAlgorithm con name() = '{name}' (plantilla: "
                f"{TEMPLATE_TOOL}). Este codigo es PyQGIS suelto: se puede ejecutar, pero no guardar como tool.")
    return None


def template() -> str:
    """Plantilla comentada de una tool del grupo AtlasGeo-AI."""
    return TEMPLATE_FILE.read_text(encoding="utf-8")


def _card(name: str, report: dict) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    return {
        "tool_id": tool_id(name), "name": name, "server": "qgis",
        "display_name": report.get("display_name") or name, "description": report.get("description") or "",
        "group": report.get("group") or "",
        "parameters": report.get("parameters") or [], "outputs": report.get("outputs") or [],
        "run_tool": RUN_TOOL, "run_with": f"{RUN_TOOL}(algorithm='{tool_id(name)}', parameter={{...}})",
        "updated": now,
    }


async def _validate(name: str, code: str, test_parameters: dict) -> dict:
    """Carga y ejecuta la tool en QGIS (abierto o sin ventana) desde una copia temporal; nunca toca el grupo."""
    folder = Path(tempfile.mkdtemp(prefix="atlasgeo_tool_"))
    try:
        staged = folder / f"{name}.py"
        staged.write_text(code, encoding="utf-8")
        return await snippet_runner.run_snippet(snippet_runner.build_snippet(
            "validate_atlasgeo_tool", path=str(staged), parameters=dict(test_parameters or {})))
    except RuntimeError as exc:          # error de la tool al ejecutarse: vuelve al LLM para corregirla
        return {"error": str(exc)}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def _refresh_open_qgis() -> dict | None:
    """Recarga el grupo en la ventana de QGIS si esta abierta (sin ventana, cada pedido lo carga de nuevo)."""
    if not await connection.plugin_listening():
        return None
    try:
        return await connection.send(REFRESH_COMMAND, {})
    except RuntimeError as exc:
        return {"error": str(exc)}


async def run(algorithm: str, parameter: dict) -> dict:
    """Ejecuta un algoritmo en QGIS. Si es una tool del grupo que la ventana abierta aun no conoce (se guardo desde
    otra sesion o con QGIS cerrado), recarga el grupo y reintenta una vez."""
    try:
        return await connection.send(RUN_TOOL, {"algorithm": algorithm, "parameter": parameter})
    except RuntimeError as exc:
        if not algorithm.startswith(f"{PROVIDER_ID}:") or NOT_FOUND not in str(exc):
            raise
        if await _refresh_open_qgis() is None:   # sin ventana el grupo se carga en cada pedido: no hay que recargar
            raise
        return await connection.send(RUN_TOOL, {"algorithm": algorithm, "parameter": parameter})


async def save(name: str, code: str, test_parameters: dict, overwrite: bool = False) -> dict:
    """Valida la tool con QGIS y, si funciona, la instala en el grupo AtlasGeo-AI con su ficha."""
    problem = name_problem(name, code)
    if problem:
        return {"saved": False, "error": problem}
    dest = QGIS_TOOLS_PATH / f"{name}.py"
    if dest.is_file() and not overwrite:
        return {"saved": False, "error": f"Ya existe la tool {tool_id(name)}: reutilizala, o pasa overwrite=true para "
                                         "reemplazarla (la version anterior se archiva)."}
    report = await _validate(name, code, test_parameters)
    if report.get("status") != "ok":
        return {"saved": False, **report}

    from atlasgeo_ai.tools import script_registry, tool_registry   # versiones en _versions/ y regla del grupo

    group_error = tool_registry.group_problem(report.get("group"))
    if group_error:
        return {"saved": False, "error": group_error}

    QGIS_TOOLS_PATH.mkdir(parents=True, exist_ok=True)
    previous = script_registry.archive_previous(dest, code)
    dest.write_text(code, encoding="utf-8")
    card = _card(name, report)
    dest.with_suffix(CARD_SUFFIX).write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out = {"saved": True, "tool_id": card["tool_id"], "path": str(dest), "card": card, "test_result": report["result"]}
    if previous is not None:
        out["replaced_version"] = str(previous)
    refreshed = await _refresh_open_qgis()
    if refreshed is not None:
        out["toolbox"] = refreshed
    return out
