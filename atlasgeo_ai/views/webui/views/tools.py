# ==============================================================================
# SCRIPT_ID: views_webui_tools
# DESCRIPTION: Vista Herramientas de la WebUI: las tools de todos los MCP que el gateway le entrega al LLM, agrupadas por
#   servidor, con su forma de llamada (directa / atlas_call), sus parametros y las protecciones de confirmacion (borrar o
#   sobrescribir). Datos vivos del daemon (/api/gateway/tools). Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view

_CSS = """
<style>
.tl-page{display:grid;gap:16px}
.tl-bar{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.tl-bar input{flex:1;min-width:220px}
.tl-srv{border:1px solid var(--line,#30363d);border-radius:12px;overflow:hidden}
.tl-srv>summary{cursor:pointer;padding:12px 16px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;list-style:none}
.tl-srv>summary b{font-size:15px}
.tl-srv .tl-n{font-family:var(--mono);font-size:11px;color:var(--muted)}
.tl-list{display:grid;gap:0;border-top:1px solid var(--line,#30363d)}
.tl-tool{padding:10px 16px;border-bottom:1px solid var(--line,#30363d)}
.tl-tool:last-child{border-bottom:0}
.tl-name{font-family:var(--mono);font-size:13px;font-weight:600}
.tl-desc{color:var(--dim);font-size:12.5px;margin:4px 0 0}
.tl-params{font-family:var(--mono);font-size:11.5px;color:var(--muted);margin-top:4px}
.tl-params b{color:var(--ink)}
.tl-tag{display:inline-block;margin-left:6px;padding:1px 7px;border-radius:999px;font-size:10px;font-family:var(--mono);
  text-transform:uppercase;letter-spacing:.04em;background:var(--brand-soft);color:var(--brand)}
.tl-tag.warn{background:rgba(210,153,34,.18);color:#d29922}
.tl-tag.red{background:rgba(248,81,73,.16);color:#f85149}
.tl-guard{font-size:12px;color:#d29922;margin-top:4px}
</style>
"""


@view("tools", "Herramientas", "system", "Herramientas del LLM",
      "Las tools de los MCP tal como las recibe el LLM", order=95)
def render(state: dict[str, Any]) -> str:
    return _CSS + """
<div class="tl-page" id="tools-root">
  <div class="card">
    <h3>Herramientas que ve el LLM</h3>
    <p class="sub">Todas las tools de los MCP conectados al gateway. <b>directa</b> = el LLM la llama por su nombre;
      <b>atlas_call</b> = la descubre con <code>find_tool_for_task</code> y la ejecuta con <code>atlas_call</code>;
      <b>solo directa</b> = destructiva o de codigo, nunca por <code>atlas_call</code>. Las marcadas con un aviso naranja
      <b>piden confirmacion antes de borrar o sobrescribir</b>.</p>
    <div class="tl-bar">
      <input id="tools-q" type="search" placeholder="Filtrar por nombre, servidor o parametro…">
      <button class="ghost sm" id="tools-refresh">Actualizar</button>
      <span class="sub" id="tools-count"></span>
    </div>
  </div>
  <div id="tools-list"><p class="sub">Cargando…</p></div>
</div>
"""
