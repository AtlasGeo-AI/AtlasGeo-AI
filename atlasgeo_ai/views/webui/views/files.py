"""Vista Archivos de la WebUI: - Soltar archivos/carpetas dentro de un workspace ya creado (drag&drop). - Buscar
en los workspaces registrados y abrir en el sistema (os.startfile). La creación de workspaces (plantilla) y el
mapeo de carpetas viven en la vista Workspaces. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("files", "Archivos", "workspaces", "Archivos",
      "Suelta archivos en tus workspaces y búscalos", order=45)
def render(state: dict[str, Any]) -> str:
    return templates.render_template("views/files.html", state=state)