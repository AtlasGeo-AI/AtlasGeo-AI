"""Vista Herramientas de la WebUI: las tools de todos los MCP que el gateway le entrega al LLM, agrupadas por
servidor, con su forma de llamada (directa / atlas_call), sus parametros y las protecciones de confirmacion
(borrar o sobrescribir). Datos vivos del daemon (/api/gateway/tools). Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view


@view("tools", "Herramientas", "system", "Herramientas del LLM",
      "Las tools de los MCP tal como las recibe el LLM", order=95)
def render(state: dict[str, Any]) -> str:
    return """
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
