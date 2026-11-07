# ==============================================================================
# SCRIPT_ID: views_webui_graphify
# DESCRIPTION: Vista "Grafo" de la WebUI: mapa de conocimiento (graphify) en un
#   iframe + actualizar el grafo + instalar/quitar el skill en clientes LLM.
#   Une las antiguas vistas "Mapa" y "Conocimiento" (mostraban lo mismo).
# INPUTS: {"state": "dict estado de la consola"}
# OUTPUTS: {"html": "str fragmento"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.paths import graphify_out_dir
from atlasgeo_ai.views.webui.helpers import empty, esc
from atlasgeo_ai.views.webui.registry import view


def skill_card(state: dict[str, Any]) -> str:
    """Tarjeta «Skill de graphify en clientes LLM». Vive en Sistema > Configuración (antes estaba en la vista Grafo)."""
    g = state.get("graphify") or {}
    installed = g.get("installed") or []
    if installed:
        trs = "".join(
            f"""<tr><td><b>{esc(p)}</b></td><td>
              <button class="danger sm" data-job="graphify-uninstall" data-platform="{esc(p)}">Desinstalar</button>
            </td></tr>"""
            for p in installed
        )
        plats = f'<table><tr><th>Plataforma</th><th></th></tr>{trs}</table>'
    else:
        plats = empty("Sin plataformas con el skill instalado.")

    return f"""
<div class="card">
  <h3>Skill de graphify en clientes LLM</h3>
  <p class="sub">Instala el skill en el cliente LLM (claude, antigravity, opencode…).</p>
  <form data-kind="graphify-install">
    <input name="platforms" placeholder="claude, antigravity, opencode" value="claude, antigravity, opencode">
    <button class="primary">Instalar graphify</button>
  </form>
  <div class="wrap-gap" style="margin-top:12px">{plats}</div>
</div>
"""


@view("graphify", "Grafo", "graphify", "Grafo de conocimiento",
      "Mapa del código y skill de graphify en tus clientes LLM", order=60)
def render(state: dict[str, Any]) -> str:
    g = state.get("graphify") or {}
    graph_path = graphify_out_dir() / "graph.html"

    if graph_path.exists():
        status = f'<p class="sub">Grafo en <code>{esc(graph_path)}</code></p>'
        iframe = (
            '<div class="map-frame-wrap">'
            '<iframe class="map-frame" src="/api/graph" title="grafo de conocimiento" '
            'sandbox="allow-scripts"></iframe></div>'
        )
    else:
        status = ('<p class="sub">Aún no hay grafo generado. Pulsa "Actualizar grafo" para crear '
                  '<code>graphify-out/graph.html</code> en el perfil (~/.atlasgeo/graphify/).</p>')
        iframe = '<div class="empty">Sin grafo — pulsa "Actualizar grafo" para generarlo.</div>'

    bin_line = (f'<p class="sub">Binario: <code>{esc(g.get("bin"))}</code></p>' if g.get("available")
                else '<p class="sub">Binario no detectado (instálalo con <code>uv tool install graphifyy</code>).</p>')

    return f"""
<div class="card map-card">
  <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap">
    <div style="flex:1;min-width:260px">
      <h3>Mapa · Grafo de conocimiento</h3>
      {status}{bin_line}
    </div>
    <div class="row-actions">
      <button class="primary" data-job="graphify-update">Actualizar grafo</button>
      <button class="ghost" data-graph-open>Abrir en pestaña</button>
    </div>
  </div>
</div>
{iframe}
"""
