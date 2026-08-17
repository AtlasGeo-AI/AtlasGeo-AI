# ==============================================================================
# SCRIPT_ID: views_webui_map
# DESCRIPTION: Vista Mapa de la WebUI: visor del grafo de conocimiento
#   (graphify) en un iframe. El HTML se sirve desde /api/graph (graphify-out/
#   graph.html). Botones para actualizar el grafo y abrirlo en pestaña nueva.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry, paths]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.paths import graphify_out_dir
from atlas_ai.views.webui.helpers import esc
from atlas_ai.views.webui.registry import view


@view("map", "Mapa", "map", "Mapa de conocimiento",
      "Grafo de conocimiento de AtlasAI (graphify)", order=25)
def render(state: dict[str, Any]) -> str:
    g = state.get("graphify") or {}
    graph_path = graphify_out_dir() / "graph.html"

    if graph_path.exists():
        status = (f'<p class="sub">Grafo generado en <code>{esc(graph_path)}</code>. '
                  f'Binario: <code>{esc(g.get("bin"))}</code></p>')
        iframe = (
            '<div class="map-frame-wrap">'
            '<iframe class="map-frame" src="/api/graph" title="grafo de conocimiento" '
            'sandbox="allow-scripts allow-same-origin"></iframe></div>'
        )
    else:
        status = ('<p class="sub">Aún no hay grafo generado. Ejecuta '
                  '"Actualizar grafo" para crear <code>graphify-out/graph.html</code> '
                  'en el perfil (~/.atlasai/graphify/).</p>')
        iframe = '<div class="empty">Sin grafo — pulsa "Actualizar grafo" para generarlo.</div>'

    return f"""
<div class="card map-card">
  <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap">
    <div style="flex:1;min-width:260px">
      <h3>Mapa · Grafo de conocimiento</h3>
      {status}
    </div>
    <div class="row-actions">
      <button class="primary" data-job="graphify-update">Actualizar grafo</button>
      <button class="ghost" data-graph-open>Abierto en pestaña</button>
    </div>
  </div>
</div>
{iframe}
"""