"""Vista Skills de la WebUI: lista las skills del usuario y las quita (del perfil y del cerebro). Se agregan
desde Documentos. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("skills", "Skills", "skills", "Skills",
      "Tus skills: procedimientos que el cerebro le recomienda al LLM", order=20)
def render(state: dict[str, Any]) -> str:
    return templates.render_template("views/skills.html", state=state)