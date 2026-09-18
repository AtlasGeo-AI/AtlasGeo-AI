# ==============================================================================
# SCRIPT_ID: views_webui_mcps
# DESCRIPTION: Vista MCPs de la WebUI: instalar (descarga + deps + registro),
#   listar, activar en el gateway. Todo vía consola en vivo (SSE). Sin LLM.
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
      "MCPs instalados en ~/.atlasai/mcps y activos en el gateway", order=30)
def render(state: dict[str, Any]) -> str:
    mcps = state.get("mcps") or []

    def rows() -> str:
        if not mcps:
            return empty("Sin MCPs instalados. Descarga uno desde GitHub o añade una carpeta local.")
        trs = "".join(
            f"""<tr><td><b>{esc(m['name'])}</b></td><td>{badge(m.get('active', True))}</td>
            <td>{code(m.get('entry'))}</td>
            <td><div class="row-actions">
              <button class="ghost sm" data-job="update-mcp" data-name="{esc(m['name'])}">Actualizar</button>
              <button class="danger sm" data-job="remove-mcp" data-name="{esc(m['name'])}">Eliminar</button>
            </div></td></tr>"""
            for m in mcps
        )
        return f'<table id="tbl-mcps"><tr><th>MCP</th><th>Estado</th><th>Entry</th><th>Acciones</th></tr>{trs}</table>'

    return f"""
<div class="card" style="margin-bottom:16px"><h3>Configurar MCPs de fábrica</h3>
  <p class="sub">Copia/detecta lo necesario para conectar QGIS y ArcGIS Pro (activos de fábrica en el gateway).</p>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px">
    <button class="ghost" data-job="install-qgis-plugin">Configurar QGIS (copiar plugin)</button>
    <button class="ghost" data-job="install-arcgis">Configurar ArcGIS Pro (detectar arcpy)</button>
  </div>
</div>
<div class="grid">
  <div class="card"><h3>Instalar MCP</h3>
    <p class="sub">Se descarga (~/.atlasai/mcps) y se REVISA antes de instalar: licencia, punto de entrada, código de riesgo y dependencias. Después se comprueba que arranca; si no responde queda inactivo.</p>
    <form data-kind="install-mcp">
      <input name="source" placeholder="https://github.com/usuario/repo o /ruta/al/mcp" required>
      <input name="name" placeholder="nombre (opcional, default: del origen)">
      <label class="sub" style="display:flex;gap:6px;align-items:center;margin:6px 0">
        <input type="checkbox" name="allow_risky"> Permitir código de riesgo (solo si confías en el origen)</label>
      <button class="primary">Descargar, revisar e instalar</button>
    </form></div>
  <div class="card"><h3>MCPs instalados</h3>
    <div style="margin:0 0 10px">{filter_input('#tbl-mcps', 'Filtrar por nombre o entry…')}</div>
    <div class="wrap-gap">{rows()}</div></div>
</div>
<div class="card" style="margin-top:16px"><h3>Activar MCPs en el gateway</h3>
  <p class="sub">Escribe <b>all</b> para usar todos, o nombres separados por coma.</p>
  <form data-kind="use-mcps" class="frow">
    <input name="names" placeholder="all o qgis, obsidian, mi-mcp">
    <button class="primary">Aplicar selección</button>
  </form></div>
"""