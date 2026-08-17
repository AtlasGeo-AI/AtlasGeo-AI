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

from atlas_ai.views.webui.helpers import code, empty, esc, icons_svg, render_pending_alerts
from atlas_ai.views.webui.registry import view


@view("dashboard", "Dashboard", "dashboard", "Panel de control",
      "Visión global del sistema de AtlasAI", order=10)
def render(state: dict[str, Any]) -> str:
    g = state.get("graphify") or {}
    alerts_html = render_pending_alerts(state)

    active_mcps = (state.get("use_mcps") or [])
    active_html = ("".join(code(m) for m in active_mcps) if active_mcps
                   else empty("ninguno seleccionado (se usan todos)"))

    ginst = (g.get("installed") or [])
    ginst_html = ("".join(code(p) for p in ginst) if ginst
                  else empty("sin skill instalado en clientes"))

    kpis = [
        ("Skills", len(state.get("skills") or []), "ok", "auto_stories"),
        ("MCPs", len(state.get("mcps") or []), "", "dns"),
        ("BDs", len(state.get("spatial_dbs") or []) + len(state.get("postgis_conns") or []), "", "database"),
        ("Workspaces", len(state.get("workspaces") or []), "", "workspaces"),
        ("Proyectos", len(state.get("projects") or []), "", "account_tree"),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="kpi-head"><span class="l">{esc(label)}</span>'
        f'{icons_svg(icon)}</div><div class="n {cls}">{n}</div></div>'
        for label, n, cls, icon in kpis
    )

    return f"""
{alerts_html}
<div class="kpis">{kpi_html}</div>
<div class="grid">
  <div class="card"><h3>MCPs activos en el gateway</h3><div class="wrap-gap">{active_html}</div></div>
  <div class="card"><h3>Conocimiento graphify</h3>
    <p class="sub">Binario: {code(g.get("bin"))}</p>
    <div class="wrap-gap">{ginst_html}</div></div>
</div>
<div class="card" style="margin-top:16px"><h3>Acciones rápidas</h3>
  <div class="grid" style="grid-template-columns:1fr 1fr;gap:12px">
    <button class="primary" data-job="graphify-update">Actualizar grafo de conocimiento</button>
    <button class="ghost" data-job="install-deps">Instalar dependencias (uv sync)</button>
  </div></div>
"""
