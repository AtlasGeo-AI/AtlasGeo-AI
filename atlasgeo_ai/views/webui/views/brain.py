"""Vista "Cerebro": el cerebro de aprendizaje de AtlasGeo dibujado en 2D (canvas propio, estilo Obsidian) y
creciendo en tiempo real. La logica vive en static/js/brain2d.js y los datos en /api/brain/* (brain_api.py).
El cerebro BASE solo se muestra en modo desarrollo. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("brain", "Cerebro", "brain", "Cerebro de aprendizaje",
      "Lo que AtlasGeo va aprendiendo, en vivo", order=24)
def render(state: dict[str, Any]) -> str:
    return templates.render_template("views/brain.html", state=state)