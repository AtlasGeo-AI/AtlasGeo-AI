# ==============================================================================
# SCRIPT_ID: views_webui_mcps
# DESCRIPTION: Vista MCPs de la WebUI: lista los MCPs de fábrica y configura
#   QGIS/ArcGIS Pro. Todo vía consola en vivo (SSE). Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import badge, code, empty, esc, filter_input
from atlas_ai.views.webui.registry import view


@view("mcps", "Servidores MCP", "mcps", "Servidores MCP",
      "MCPs de fábrica disponibles en el gateway", order=30)
def render(state: dict[str, Any]) -> str:
    mcps = state.get("mcps") or []

    def rows() -> str:
        if not mcps:
            return empty("Sin MCPs de fábrica detectados.")
        trs = "".join(
            f"""<tr><td><b>{esc(m['name'])}</b></td><td>{badge(m.get('active', True))}</td>
            <td>{code(m.get('entry'))}</td></tr>"""
            for m in mcps
        )
        return f'<table id="tbl-mcps"><tr><th>MCP</th><th>Estado</th><th>Entry</th></tr>{trs}</table>'

    return f"""
<div class="card" style="margin-bottom:16px"><h3>Configurar MCPs de fábrica</h3>
  <p class="sub">Copia/detecta lo necesario para conectar QGIS y ArcGIS Pro (activos de fábrica en el gateway).</p>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px">
    <button class="ghost" data-job="install-qgis-plugin">Configurar QGIS (copiar plugin)</button>
    <button class="ghost" data-job="install-arcgis">Configurar ArcGIS Pro (detectar arcpy)</button>
  </div>
</div>
<div class="grid">
  <div class="card"><h3>MCPs de fábrica</h3>
    <div style="margin:0 0 10px">{filter_input('#tbl-mcps', 'Filtrar por nombre o entry…')}</div>
    <div class="wrap-gap">{rows()}</div></div>
</div>
"""