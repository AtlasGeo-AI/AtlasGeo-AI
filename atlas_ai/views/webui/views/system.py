# ==============================================================================
# SCRIPT_ID: views_webui_system
# DESCRIPTION: Vista Sistema de la WebUI: entorno, Obsidian y mantenimiento.
#   Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import badge, code, empty, esc, pw_badge, render_pending_alerts
from atlas_ai.views.webui.registry import view


@view("system", "Sistema", "system", "Sistema",
      "Dependencias, Obsidian y estado del entorno", order=70)
def render(state: dict[str, Any]) -> str:
    s = state.get("system") or {}
    ob = state.get("obsidian") or {}
    alerts_html = render_pending_alerts(state)

    env_rows = "".join(
        f"<tr><td>Python</td><td>{code(s.get('python'))}</td></tr>"
        f"<tr><td>uv</td><td>{badge(bool(s.get('uv')))} <code>{esc(s.get('uv') or '-')}</code></td></tr>"
        f"<tr><td>git</td><td>{badge(bool(s.get('git')))} <code>{esc(s.get('git') or '-')}</code></td></tr>"
        f"<tr><td>Directorio MCPs</td><td>{code(s.get('mcp_dir'))}</td></tr>"
        f"<tr><td>Resultados graphify</td><td>{code(str(s.get('graphify_out', '-')))}</td></tr>"
    )

    ob_html = (
        f'<p class="sub">URL: <code>{esc(ob.get("url") or "-")}</code><br>'
        f'Token: {pw_badge(ob.get("token_set"))}</p>'
        if ob.get("url")
        else empty("Sin conexión Obsidian configurada.")
    )

    return f"""
{alerts_html}
<div class="card" style="margin-bottom:16px">
  <h3>Inicialización de AtlasAI (Asistente Init)</h3>
  <p class="sub">Configura el perfil de usuario (~/.atlasai), inyecta el gateway en los clientes LLM detectados, asegura los dos cerebros de conocimiento, instala SpatiaLite y compila el grafo de Graphify.</p>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px;margin-top:12px">
    <button class="primary" data-job="atlas-init-default">Inicialización Rápida (atlas-ai init --default)</button>
    <button class="ghost" data-job="atlas-init">Inicialización Completa (atlas-ai init)</button>
  </div>
</div>

<div class="grid">
  <div class="card"><h3>Entorno</h3><table>{env_rows}</table></div>
  <div class="card"><h3>Obsidian</h3>
    <p class="sub">Conexión del plugin MCP de Obsidian (URL + API key opcional).</p>
    <form data-kind="set-obsidian">
      <input name="url" placeholder="URL del plugin (http://127.0.0.1:27200/mcp)">
      <input name="token" type="password" placeholder="API key (opcional, vacío = no cambiar)">
      <button class="primary">Guardar conexión</button>
    </form>
    <div class="wrap-gap" style="margin-top:14px">{ob_html}</div></div>
</div>
<div class="card" style="margin-top:16px"><h3>Mantenimiento</h3>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px">
    <button class="primary" data-job="install-deps">Instalar dependencias (uv sync)</button>
    <button class="ghost" data-job="graphify-update">Actualizar grafo (graphify)</button>
  </div></div>
"""