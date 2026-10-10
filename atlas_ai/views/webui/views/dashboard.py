# ==============================================================================
# SCRIPT_ID: views_webui_dashboard
# DESCRIPTION: Vista Dashboard de la WebUI: KPIs, MCPs activos, graphify y
#   acciones rapidas. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.tools.gateway_activity import gateway_activity
from atlas_ai.views.webui.helpers import empty, esc, icons_svg, render_pending_alerts
from atlas_ai.views.webui.registry import view


@view("dashboard", "Dashboard", "dashboard", "Panel de control",
      "Visión global del sistema de AtlasAI", order=10)
def render(state: dict[str, Any]) -> str:
    alerts_html = render_pending_alerts(state)

    active_mcps = [m for m in (state.get("use_mcps") or []) if m != "*"]
    all_active = not active_mcps
    try:
        _act = gateway_activity().get("backends") or {}
    except Exception:  # noqa: BLE001 - el dashboard nunca debe caer por la telemetria
        _act = {}
    backends = sorted(_act.keys())
    gateway_activity_status = {k: v.get("status") for k, v in _act.items()}
    names = sorted(set(backends) | set(active_mcps))
    if names:
        boxes = "".join(
            f'<label class="{"down" if (gateway_activity_status.get(n) == "down") else ""}">'
            f'<input type="checkbox" value="{esc(n)}"{" checked" if (all_active or n in active_mcps) else ""}> {esc(n)}</label>'
            for n in names
        )
        picker = f"""<form data-kind="use-mcps" class="mcp-profile">
    <div class="mcp-pick">{boxes}</div>
    <input type="hidden" name="names" value="{esc(",".join(active_mcps) if active_mcps else "all")}">
    <div class="row-actions">
      <button class="primary" type="submit">Aplicar selección</button>
      <button class="ghost" type="button" data-mcp-all>Usar todos</button>
    </div>
    <p class="sub">Menos MCPs expuestos = menos herramientas en el contexto del LLM (ahorra tokens). Se aplica al
    reconectar el gateway (<code>atlas_reload</code>).</p></form>"""
    else:
        picker = empty("Aún no hay backends registrados: arranca el gateway.")

    kpis = [
        ("Skills", len(state.get("skills") or []), "ok", "skills"),
        ("MCPs en el gateway", len([b for b, v in _act.items() if v.get("status") != "down"]) or len(state.get("mcps") or []), "", "mcps"),
        ("BDs", len(state.get("spatial_dbs") or []) + len(state.get("postgis_conns") or []), "", "databases"),
        ("Workspaces", len(state.get("workspaces") or []), "", "workspaces"),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="kpi-head"><span class="l">{esc(label)}</span>'
        f'{icons_svg(icon)}</div><div class="n {cls}">{n}</div></div>'
        for label, n, cls, icon in kpis
    )

    try:
        from atlas_ai.tools import experts as _experts

        _use = {u["experto"]: u for u in _experts.usage()}
        _rows = "".join(
            f"<tr><td><b>{esc(r['titulo'])}</b><div class='sub'><code>{esc(r['id'])}</code></div></td>"
            f"<td>{esc(', '.join(r['mcps']) or '—')}</td><td>{len(r['skills'])}</td>"
            f"<td><span class='badge {'ok' if r['estado'] == 'libre' else 'off'}'>{esc(r['estado'])}</span></td>"
            f"<td>{_use.get(r['id'], {}).get('calls', 0)}</td></tr>"
            for r in _experts.roster()
        )
        experts_card = (
            '<div class="card"><h3>Agentes expertos</h3>'
            '<p class="sub">Delega por área: cada experto ve solo los MCP y las skills de su dominio. '
            'Genéralos con <code>atlas-ai experts install</code>.</p>'
            '<table><thead><tr><th>Experto</th><th>MCP</th><th>Skills</th><th>Estado</th><th>Llamadas</th></tr></thead>'
            f'<tbody>{_rows}</tbody></table></div>'
        )
    except Exception:  # noqa: BLE001 - el dashboard no debe caer por esta tarjeta
        experts_card = ""

    return f"""
{alerts_html}
<div class="kpis">{kpi_html}</div>
<div class="card"><h3>MCPs que ve el LLM</h3>{picker}</div>
{experts_card}
"""
