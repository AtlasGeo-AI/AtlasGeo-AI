"""Tools reutilizables del grupo AtlasGeo-AI de QGIS: validarlas con QGIS, instalarlas con su ficha y recargar el grupo.

Una tool es un ``.py`` con una clase ``QgsProcessingAlgorithm`` en ``QGIS_TOOLS_PATH`` (``~/.atlasgeo/tools/qgis/``)
mas su ficha ``<nombre>.json`` (descripcion, parametros y salidas leidos de QGIS al validarla), que el gateway usa
para listarla y buscarla sin abrir QGIS. El grupo AtlasGeo-AI de la Caja de herramientas solo carga los ``.py``.
"""

import shutil
import tempfile
from pathlib import Path

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis import connection, snippet_runner
from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis.config import QGIS_TOOLS_PATH

PROVIDER_ID = "atlasgeoai"
REFRESH_COMMAND = "refresh_atlasgeo_tools"
RUN_TOOL = "run_processing"          # herramienta del servidor que ejecuta las tools del grupo
NOT_FOUND = "not found"              # error de Processing (con o sin ventana) cuando el algoritmo no esta registrado
TEMPLATE_TOOL = "atlasgeo_tool_template"
TEMPLATE_FILE = Path(__file__).resolve().parent / "templates" / "atlasgeo_tool.py"


def tool_id(name: str) -> str:
    return f"{PROVIDER_ID}:{name}"


def name_problem(name: str, code: str) -> str | None:
    """Por que no se puede guardar (None si se puede)."""
    from atlasgeo_ai.tools import tool_registry

    problem = tool_registry.name_rule_problem(name, "area_poligonos")
    if problem:
        return problem
    if "QgsProcessingAlgorithm" not in code:
        return (f"Una tool de QGIS es una clase QgsProcessingAlgorithm con name() = '{name}' (plantilla: "
                f"{TEMPLATE_TOOL}). Este codigo es PyQGIS suelto: se puede ejecutar, pero no guardar como tool.")
    return None


def template() -> str:
    """Plantilla comentada de una tool del grupo AtlasGeo-AI."""
    return TEMPLATE_FILE.read_text(encoding="utf-8")


def _card(name: str, report: dict) -> dict:
    from atlasgeo_ai.tools import tool_registry

    return tool_registry.make_card(name, "qgis", tool_id(name), RUN_TOOL,
                                   f"{RUN_TOOL}(algorithm='{tool_id(name)}', parameter={{...}})", report)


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
    from atlasgeo_ai.tools import tool_registry

    dest = QGIS_TOOLS_PATH / f"{name}.py"
    problem = name_problem(name, code) or tool_registry.exists_problem(dest, tool_id(name), overwrite)
    if problem:
        return {"saved": False, "error": problem}
    report = await _validate(name, code, test_parameters)
    if report.get("status") != "ok":
        return {"saved": False, **report}
    out = tool_registry.install(dest, code, _card(name, report))
    if not out["saved"]:
        return out
    out["test_result"] = report["result"]
    refreshed = await _refresh_open_qgis()
    if refreshed is not None:
        out["toolbox"] = refreshed
    return out
