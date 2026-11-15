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

from atlasgeo_ai.tools.gateway_activity import gateway_activity
from atlasgeo_ai.views.webui.helpers import badge, code, empty, esc, pw_badge, render_pending_alerts
from atlasgeo_ai.views.webui.registry import view


def _num(value: Any) -> float:
    """Numero tolerante: los datos vienen de un log y pueden faltar o ser texto."""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _gateway_html() -> str:
    """Estado por backend (arriba/caído, herramientas, llamadas), reconstruido de
    gateway.log. La actividad y el uso se ven como estadísticas en Workflow."""
    data = gateway_activity()
    backends = data.get("backends") or {}

    if not backends:
        body = empty("Sin datos aún: arranca el gateway (atlasgeo-gateway) para ver su estado aquí.")
    else:
        tiles = []
        for name, info in sorted(backends.items()):
            st = info.get("status")
            tone = "ok" if st == "up" else ("warn" if st in ("idle", "unconfigured", "degraded") else "err")
            word = {"up": "conectado", "down": "caído", "idle": "sin iniciar",
                    "unconfigured": "sin configurar", "degraded": "degradado"}.get(st, str(st or "—"))
            calls = info.get("calls") or {}
            meta = f'{esc(info.get("tools", 0))} herramientas'
            if calls:
                meta += f' · {esc(calls.get("total", 0))} llamadas · {_num(calls.get("avg_latency_ms")):.0f} ms'
            reason = f'<small>{esc(info.get("reason") or info.get("note") or "")}</small>' if (info.get("reason") or info.get("note")) else ""
            tiles.append(
                f'<div class="status-tile"><span class="dot {tone}"></span>'
                f'<div><b>{esc(name)}</b><span class="st-{tone}">{esc(word)}</span>'
                f'<small>{meta}</small>{reason}</div></div>'
            )
        body = f'<div class="status-grid">{"".join(tiles)}</div>'

    return f"""
<div class="card"><div class="card-head"><h3>Backends del gateway</h3>
  <button class="btn sm" data-goto="workflow">Ver estadísticas</button></div>
  <p class="sub">Reconstruido de gateway.log (el gateway corre en un proceso aparte de esta WebUI).</p>
  {body}
</div>
"""


def install_card() -> str:
    """Instalacion y clientes LLM (solo texto). Se muestra en Sistema > Configuración."""
    return """
<div class="card">
  <h3>Instalación y clientes LLM</h3>
  <p class="sub">La instalación se hace solo por consola, para que sea siempre la misma:
    <code>atlasgeo init</code> (asistente) o <code>atlasgeo init --default</code> (sin preguntas).
    Para conectar otro cliente LLM después: <code>atlasgeo detect</code> y
    <code>atlasgeo setup --auto --client &lt;cliente&gt;</code>.</p>
</div>
"""


def integrations_card(state: dict[str, Any]) -> str:
    """Importar notas y Obsidian MCP. Se muestra en Sistema > Configuración."""
    ob = state.get("obsidian") or {}
    ob_html = (
        f'<p class="sub">URL: <code>{esc(ob.get("url") or "-")}</code><br>'
        f'Token: {pw_badge(ob.get("token_set"))}</p>'
        if ob.get("url")
        else empty("Sin conexión Obsidian configurada.")
    )
    return f"""
<div class="grid" style="margin-top:12px">
  <div class="card"><h3>Importar mis notas</h3>
    <p class="sub">Importa una carpeta de apuntes en Markdown (p. ej. tu bóveda de Obsidian) al cerebro de
       aprendizaje de AtlasGeo. Tus archivos no se modifican y puedes repetir la importación sin duplicar.</p>
    <form data-kind="import-notes">
      <input name="path" placeholder="carpeta de tus notas .md (ej. D:/Notas/MiBoveda)" required>
      <button class="primary">Importar notas</button>
    </form>
  </div>
  <div class="card"><h3>Obsidian MCP (opcional)</h3>
    <p class="sub">Solo si quieres que AtlasGeo use el plugin MCP de Obsidian (URL + API key opcional).</p>
    <form data-kind="set-obsidian">
      <input name="url" placeholder="URL del plugin (http://127.0.0.1:27200/mcp)">
      <input name="token" type="password" placeholder="API key (opcional, vacío = no cambiar)">
      <button class="primary">Guardar conexión</button>
    </form>
    <div class="wrap-gap" style="margin-top:14px">{ob_html}</div></div>
</div>
"""


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - una deteccion rota no debe tumbar la vista
        return default


def _arcgis_bridge() -> dict[str, Any]:
    from atlasgeo_ai.commands import arcgis_cmd

    st = arcgis_cmd.status()
    return {"present": bool(st.get("pro_version")), "installed": bool(st.get("addin_installed")),
            "current": not st.get("bridge_outdated"), "alive": bool(st.get("bridge_alive")),
            "version": st.get("pro_version")}


def _envi_bridge() -> dict[str, Any]:
    from atlasgeo_ai.commands import envi_cmd

    st = envi_cmd.status()
    if st.get("ok") is False:
        return {"present": False}
    return {"present": True, "installed": bool(st.get("extension_installed")), "current": bool(st.get("extension_current")),
            "alive": bool(st.get("bridge_alive")), "version": st.get("envi_version")}


def _metashape_bridge() -> dict[str, Any]:
    from atlasgeo_ai.commands import metashape_cmd

    st = metashape_cmd.status()
    if st.get("ok") is False:
        return {"present": False}
    return {"present": True, "installed": bool(st.get("bridge_installed")), "current": bool(st.get("bridge_current")),
            "alive": bool(st.get("bridge_alive")), "version": st.get("metashape_version")}


def _bridge_row(program: str, piece: str, info: dict[str, Any], job: str, closed_hint: str) -> str:
    if not info.get("present"):
        state, action = '<span style="color:var(--muted)">no detectado</span>', ""
    else:
        if not info.get("installed"):
            state = '<span class="st-warn">sin instalar</span>'
        elif not info.get("current"):
            state = '<span class="st-warn">instalado · versión antigua</span>'
        else:
            state = '<span class="st-ok">instalado</span>' + (
                ' · <span class="st-ok">conectado ahora</span>' if info.get("alive") else
                ' · <span style="color:var(--muted)">sin conexión (abre el programa)</span>')
        verb = "Reinstalar" if info.get("installed") and info.get("current") else (
            "Actualizar" if info.get("installed") else "Instalar")
        action = f'<button class="ghost sm" data-job="{job}" title="{esc(closed_hint)}">{verb}</button>'
    version = f' <small style="color:var(--muted)">{esc(info["version"])}</small>' if info.get("version") else ""
    return f"<tr><td><b>{esc(program)}</b>{version}</td><td>{esc(piece)}</td><td>{state}</td><td>{action}</td></tr>"


def desktop_card() -> str:
    """Plugins de QGIS y puentes de ArcGIS Pro, ENVI y Metashape. Se muestra en Sistema > Configuración."""
    rows = (
        _bridge_row("ArcGIS Pro", "Add-in «AtlasGeo AI Bridge»", _safe(_arcgis_bridge, {"present": False}),
                    "install-arcgis-addin", "Cierra ArcGIS Pro antes de instalar; se activa al abrirlo")
        + _bridge_row("ENVI", "Extensión «AtlasGeo Bridge»", _safe(_envi_bridge, {"present": False}),
                      "install-envi-extension", "Cierra ENVI antes de instalar; se activa al abrirlo")
        + _bridge_row("Metashape", "Script «AtlasGeo Bridge»", _safe(_metashape_bridge, {"present": False}),
                      "install-metashape-bridge", "Se activa al abrir (o reiniciar) Metashape")
    )
    return f"""
<div class="card"><h3>Software de escritorio</h3>
  <p class="sub">Copia o detecta lo necesario para conectar QGIS, ArcGIS Pro, ENVI y Metashape con el gateway.</p>
  <div class="grid-2">
    <button class="ghost" data-job="install-qgis-plugin">Configurar QGIS (copiar plugin)</button>
    <button class="ghost" data-job="install-arcgis">Configurar ArcGIS Pro (detectar arcpy)</button>
  </div>
  <h3 style="margin-top:18px">Puentes en vivo</h3>
  <p class="sub">Con el puente instalado, AtlasGeo trabaja en la ventana que ya tienes abierta. Instálalo con el
     programa cerrado y ábrelo después: el puente conecta al iniciar. También por consola:
     <code>atlasgeo arcgis install-addin</code> · <code>atlasgeo envi install-extension</code> ·
     <code>atlasgeo metashape install-bridge</code>.</p>
  <table><thead><tr><th>Programa</th><th>Pieza</th><th>Estado</th><th></th></tr></thead><tbody>{rows}</tbody></table>
</div>
"""


@view("system", "Sistema", "system", "Sistema",
      "Dependencias, notas externas y estado del entorno", order=70)
def render(state: dict[str, Any]) -> str:
    s = state.get("system") or {}
    alerts_html = render_pending_alerts(state)

    env_rows = "".join(
        f"<tr><td>Python</td><td>{code(s.get('python'))}</td></tr>"
        f"<tr><td>uv</td><td>{badge(bool(s.get('uv')))} <code>{esc(s.get('uv') or '-')}</code></td></tr>"
        f"<tr><td>git</td><td>{badge(bool(s.get('git')))} <code>{esc(s.get('git') or '-')}</code></td></tr>"
        f"<tr><td>Resultados graphify</td><td>{code(str(s.get('graphify_out', '-')))}</td></tr>"
    )

    return f"""
{alerts_html}
{_gateway_html()}

<div class="grid">
  <div class="card"><h3>Entorno</h3><table>{env_rows}</table></div>
</div>
<div class="card" style="margin-top:16px"><h3>Mantenimiento</h3>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px">
    <button class="primary" data-job="install-deps">Instalar dependencias (uv sync)</button>
    <button class="ghost" data-job="graphify-update">Actualizar grafo (graphify)</button>
  </div></div>
"""