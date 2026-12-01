"""Operaciones de las tools de AtlasGeo-AI (corre DENTRO de Metashape).

* ``run_atlas_tool``: ejecuta una tool instalada sobre el documento y el chunk del pedido (guarda si tiene ruta).
* ``validate_atlas_tool``: ejecuta una tool NUEVA (aun no instalada) con sus parametros de prueba sin guardar nada:
  sin ventana el proyecto se abre en solo lectura, asi la prueba no cambia el ``.psx`` del usuario.
* ``refresh_atlas_menu``: recarga el submenu AtlasGeo-AI > Tools de la ventana (tras guardar una tool).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from . import atlas_tools
from .context import Context, OpError
from .dispatch import op
from .serialize import to_json

_RESULT_DEPTH = 3


def _execute(ctx: Context, tool: type, values: Dict[str, Any]) -> Any:
    tool_ctx = atlas_tools.ToolContext(ctx.M, ctx.doc, ctx.chunk(required=False),
                                       ctx.callback(tool.__name__, 0, 100))
    try:
        return atlas_tools.execute(tool, tool_ctx, values)
    except ValueError as exc:               # parametros que no valen: se informan sin traceback
        raise OpError(str(exc)) from exc


@op("run_atlas_tool", writes=True)
def run_atlas_tool(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    name = str(p.get("tool") or "")
    path = atlas_tools.tools_folder() / (name + ".py")
    if not path.is_file():
        raise OpError("No existe la tool {} en {}".format(name, path.parent))
    tool, problem = atlas_tools.load_tool(path)
    if problem:
        raise OpError(problem)
    result = _execute(ctx, tool, dict(p.get("params") or {}))
    ctx.dirty = atlas_tools.writes(tool)        # una tool de solo lectura no vuelve a guardar el proyecto
    return {"tool": name, "result": to_json(result, _RESULT_DEPTH)}


@op("validate_atlas_tool")
def validate_atlas_tool(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    tool, problem = atlas_tools.load_tool(Path(str(p.get("path") or "")))
    if problem:
        raise OpError(problem)
    result = _execute(ctx, tool, dict(p.get("params") or {}))
    return {"status": "ok", **atlas_tools.describe(tool), "result": to_json(result, _RESULT_DEPTH)}


@op("refresh_atlas_menu")
def refresh_atlas_menu(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    if not ctx.live:
        raise OpError("El menu de tools solo existe en la ventana de Metashape.")
    from .bridge_main import refresh_tools_menu

    return refresh_tools_menu()
