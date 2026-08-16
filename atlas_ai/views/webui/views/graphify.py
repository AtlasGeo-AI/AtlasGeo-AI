# ==============================================================================
# SCRIPT_ID: views_webui_graphify
# DESCRIPTION: Vista Graphify de la WebUI: estado del binario, instalar el
#   skill en clientes LLM, listar plataformas y actualizar grafo. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import code, empty, esc
from atlas_ai.views.webui.registry import view


@view("graphify", "Conocimiento", "graphify", "Conocimiento (graphify)",
      "Grafo de conocimiento y skill en clientes LLM", order=60)
def render(state: dict[str, Any]) -> str:
    g = state.get("graphify") or {}

    status = (f'<p class="sub">Binary detectado en <code>{esc(g.get("bin"))}</code></p>'
              if g.get("available")
              else '<p class="sub">Binary no detectado (instálalo con <code>uv tool install graphifyy</code>).</p>')

    def plats() -> str:
        installed = g.get("installed") or []
        if not installed:
            return empty("Sin plataformas con el skill instalado.")
        trs = "".join(
            f"""<tr><td><b>{esc(p)}</b></td><td>
              <button class="danger sm" data-job="graphify-uninstall" data-platform="{esc(p)}">Desinstalar</button>
            </td></tr>"""
            for p in installed
        )
        return f'<table><tr><th>Plataforma</th><th></th></tr>{trs}</table>'

    return f"""
<div class="grid">
  <div class="card"><h3>Estado</h3>{status}</div>
  <div class="card"><h3>Instalar skill en cliente</h3>
    <p class="sub">Instala el skill de graphify en el cliente LLM (claude, antigravity, opencode...).</p>
    <form data-kind="graphify-install">
      <input name="platforms" placeholder="claude, antigravity, opencode" value="claude, antigravity, opencode">
      <button class="primary">Instalar graphify</button>
    </form></div>
</div>
<div class="card" style="margin-top:16px"><h3>Plataformas instaladas</h3><div class="wrap-gap">{plats()}</div></div>
"""