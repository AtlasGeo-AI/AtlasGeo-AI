"""Vista Herramientas de la WebUI: las tools de todos los MCP que el gateway le entrega al LLM, agrupadas por
servidor, con su forma de llamada (directa / atlas_call), sus parametros y las protecciones de confirmacion
(borrar o sobrescribir). Datos vivos del daemon (/api/gateway/tools). Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("tools", "Herramientas", "system", "Herramientas del LLM",
      "Las tools de los MCP tal como las recibe el LLM", order=95)
def render(state: dict[str, Any]) -> str:
    return templates.render_template("views/tools.html", state=state)