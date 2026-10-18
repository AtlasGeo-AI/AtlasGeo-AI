# ==============================================================================
# SCRIPT_ID: views_webui_brain
# DESCRIPTION: Vista "Cerebro": el cerebro de aprendizaje de AtlasGeo dibujado en 2D
#   (canvas propio, estilo Obsidian) y creciendo en tiempo real. La logica vive en
#   static/js/brain2d.js y los datos en /api/brain/* (brain_api.py). El cerebro
#   BASE solo se muestra en modo desarrollo. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry, atlasgeo_ai.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view


@view("brain", "Cerebro", "brain", "Cerebro de aprendizaje",
      "Lo que AtlasGeo va aprendiendo, en vivo", order=24)
def render(state: dict[str, Any]) -> str:
    return """
<div class="brain-wrap">
  <div class="brain-stage">
    <div id="brain-graph" class="brain-canvas"></div>
    <div id="brain-empty" class="brain-empty" style="display:none">
      <div><b>El cerebro está vacío</b><p>Cada script validado, lección, documento o instalación
      que AtlasGeo aprenda aparecerá aquí como un nodo nuevo, en tiempo real.</p></div>
    </div>
    <div class="brain-hud brain-hud-top">
      <span id="brain-stats" class="brain-stats"></span>
      <input id="brain-search" class="brain-search" placeholder="Buscar en el cerebro…">
      <button type="button" id="brain-orbit" class="btn">Rotar</button>
      <button type="button" id="brain-reset" class="btn">Centrar</button>
    </div>
    <div id="brain-legend" class="brain-hud brain-hud-bottom"></div>
  </div>
  <div class="brain-side">
    <div class="card" id="brain-detail-card">
      <h3>Detalle</h3>
      <div id="brain-detail"><p class="sub">Haz clic en un nodo para ver lo que AtlasGeo aprendió y sus conexiones.</p></div>
    </div>
    <div class="card">
      <h3>Aprendido ahora</h3>
      <div id="brain-feed" class="brain-feed"><p class="sub">Los nodos nuevos aparecen aquí.</p></div>
    </div>
  </div>
</div>
"""
