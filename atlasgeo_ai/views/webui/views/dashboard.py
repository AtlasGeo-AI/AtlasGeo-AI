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

from atlasgeo_ai.tools.gateway_activity import gateway_activity
from atlasgeo_ai.views.webui.helpers import esc, icons_svg, render_pending_alerts, stat_bars
from atlasgeo_ai.views.webui.registry import view


@view("dashboard", "Dashboard", "dashboard", "Panel de control",
      "Visión global del sistema de AtlasGeo AI", order=10)
def render(state: dict[str, Any]) -> str:
    alerts_html = render_pending_alerts(state)

    try:
        _act = gateway_activity().get("backends") or {}
    except Exception:  # noqa: BLE001 - el dashboard nunca debe caer por la telemetria
        _act = {}

    try:
        _usage = gateway_activity().get("usage") or []
    except Exception:  # noqa: BLE001
        _usage = []
    _by: dict[str, list[float]] = {}
    for u in _usage:
        o = _by.setdefault("gateway·local" if u.get("server") == "__local__" else str(u.get("server") or "?"), [0.0, 0.0])
        o[0] += float(u.get("calls") or 0)
        o[1] += float(u.get("fail") or 0)
    _calls = sum(v[0] for v in _by.values())
    _fail = sum(v[1] for v in _by.values())
    _rate = f"{round(100 * (_calls - _fail) / _calls, 1)} %" if _calls else "—"
    _top = sorted(_by.items(), key=lambda kv: kv[1][0], reverse=True)[:6]
    usage_card = (
        '<div class="card"><div class="card-head"><h3>Uso del gateway</h3>'
        f'<span class="h3-note">{int(_calls):,} llamadas · éxito {esc(_rate)}</span></div>'
        '<p class="sub">Llamadas por backend. El detalle completo está en Inicio › Workflow en vivo.</p>'
        + stat_bars([(k, v[0], v[1], f"{int(v[0]):,}") for k, v in _top])
        + '<div class="card-foot"><button class="btn sm" data-goto="workflow">Ver estadísticas completas</button></div></div>'
    )

    kpis = [
        ("Skills", len(state.get("skills") or []), "", "skills"),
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
        from atlasgeo_ai.tools import experts as _experts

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
            'Genéralos con <code>atlasgeo experts install</code>.</p>'
            '<table><thead><tr><th>Experto</th><th>MCP</th><th>Skills</th><th>Estado</th><th>Llamadas</th></tr></thead>'
            f'<tbody>{_rows}</tbody></table></div>'
        )
    except Exception:  # noqa: BLE001 - el dashboard no debe caer por esta tarjeta
        experts_card = ""

    return f"""
{alerts_html}
<div class="kpis">{kpi_html}</div>
<div class="cols-main">
  {experts_card}
  {usage_card}
</div>
"""
