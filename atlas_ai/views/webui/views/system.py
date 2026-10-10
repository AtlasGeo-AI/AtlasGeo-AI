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

from atlas_ai.tools.gateway_activity import gateway_activity
from atlas_ai.views.webui.helpers import badge, code, empty, esc, pw_badge, render_pending_alerts
from atlas_ai.views.webui.registry import view


def _gateway_html() -> str:
    """Tarjetas de estado por backend + feed de actividad reciente (Fase 2.3/7.2),
    reconstruidos de gateway.log (el gateway corre en otro proceso — ver nota en
    gateway_activity.py sobre por qué esto lee el log en vez de un canal en vivo)."""
    data = gateway_activity()
    backends = data["backends"]
    activity = data["activity"]

    if not backends:
        backends_html = empty("Sin datos aún: arranca el gateway (atlas-gateway) para ver su estado aquí.")
    else:
        cards = []
        for name, info in sorted(backends.items()):
            up = info["status"] == "up"
            dot = "🟢" if up else "🔴"
            reason = f'<div class="sub">{esc(info.get("reason") or "")}</div>' if info.get("reason") else ""
            calls = info.get("calls")
            calls_html = (
                f'<div class="sub">{calls["total"]} llamadas · {calls["success"]} ok / {calls["error"]} error '
                f'· {calls["avg_latency_ms"]:.0f} ms prom.</div>'
                if calls else ""
            )
            cards.append(
                f'<div class="card" style="padding:10px 14px">'
                f'<div><strong>{dot} {esc(name)}</strong> — {"conectado" if up else "caído"}</div>'
                f'<div class="sub">{info.get("tools", 0)} herramientas · visto {esc(info["last_seen"])}</div>'
                f'{calls_html}{reason}</div>'
            )
        backends_html = f'<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px">{"".join(cards)}</div>'

    if not activity:
        activity_html = empty("Sin llamadas registradas todavía.")
    else:
        rows = "".join(
            f'<tr><td>{esc(a["ts"])}</td><td>{esc(a["tool"])}</td><td>{esc(a["server"])}</td>'
            f'<td>{"✓" if a["state"] == "ok" else ("⛔" if a["state"] == "circuito abierto" else "✗")} {esc(a["state"])}</td>'
            f'<td>{a["duration_ms"]:.0f} ms</td></tr>'
            for a in activity
        )
        activity_html = f'<table><thead><tr><th>Hora</th><th>Tool</th><th>Backend</th><th>Estado</th><th>Latencia</th></tr></thead><tbody>{rows}</tbody></table>'

    return f"""
<div class="card" style="margin-bottom:16px"><h3>Gateway — backends</h3>
  <p class="sub">Reconstruido de gateway.log (el gateway corre en un proceso aparte de esta WebUI).</p>
  {backends_html}
</div>
<div class="card" style="margin-bottom:16px"><h3>Gateway — actividad reciente</h3>
  {activity_html}
</div>
"""


@view("system", "Sistema", "system", "Sistema",
      "Dependencias, notas externas y estado del entorno", order=70)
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

    ext = state.get("external_notes") or []
    ext_html = (
        "".join(
            f'<div class="wrap-gap"><code>{esc(p)}</code> '
            f'<button type="button" class="btn" data-job="disconnect-notes" data-path="{esc(p)}">Desconectar</button></div>'
            for p in ext
        )
        or empty("Sin notas externas conectadas (opcional).")
    )
    ob_html = (
        f'<p class="sub">URL: <code>{esc(ob.get("url") or "-")}</code><br>'
        f'Token: {pw_badge(ob.get("token_set"))}</p>'
        if ob.get("url")
        else empty("Sin conexión Obsidian configurada.")
    )

    return f"""
{alerts_html}
{_gateway_html()}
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
</div>
<details class="card fold" style="margin-top:16px">
  <summary><h3>Integraciones opcionales · notas externas y Obsidian</h3></summary>
<div class="grid" style="margin-top:12px">
  <div class="card"><h3>Notas externas (opcional)</h3>
    <p class="sub">Conecta una carpeta de tus apuntes en Markdown (p. ej. tu bóveda de Obsidian) para que Atlas
       pueda <b>consultarla</b>. Es solo lectura: Atlas nunca la modifica ni la copia. El cerebro de Atlas
       no depende de Obsidian.</p>
    <form data-kind="connect-notes">
      <input name="path" placeholder="carpeta de tus notas .md (ej. D:/Notas/MiBoveda)" required>
      <button class="primary">Conectar notas</button>
    </form>
    <div style="margin-top:12px">{ext_html}</div></div>
  <div class="card"><h3>Obsidian MCP (opcional)</h3>
    <p class="sub">Solo si quieres que Atlas use el plugin MCP de Obsidian (URL + API key opcional).</p>
    <form data-kind="set-obsidian">
      <input name="url" placeholder="URL del plugin (http://127.0.0.1:27200/mcp)">
      <input name="token" type="password" placeholder="API key (opcional, vacío = no cambiar)">
      <button class="primary">Guardar conexión</button>
    </form>
    <div class="wrap-gap" style="margin-top:14px">{ob_html}</div></div>
</div>
</details>
<div class="card" style="margin-top:16px"><h3>Mantenimiento</h3>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px">
    <button class="primary" data-job="install-deps">Instalar dependencias (uv sync)</button>
    <button class="ghost" data-job="graphify-update">Actualizar grafo (graphify)</button>
  </div></div>
"""