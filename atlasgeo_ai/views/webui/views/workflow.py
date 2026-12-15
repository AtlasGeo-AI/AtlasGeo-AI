"""Vista "Workflow": diagrama en vivo de qué backends están arriba/abajo y qué herramientas se están llamando. El
gateway corre en un proceso separado de la WebUI: el diagrama se alimenta con polling de /api/gateway/activity
(definido sobre gateway_activity(), que lee el JSONL de eventos del gateway: core/activity_store.py). Las
llamadas y el uso se muestran como ESTADISTICAS (static/js/stats.js), no como listas que crecen. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.tools.gateway_activity import gateway_activity
from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("workflow", "Workflow", "mediation", "Workflow en tiempo real",
      "Qué backend está haciendo qué, ahora mismo", order=65)
def render(state: dict[str, Any]) -> str:
    data = gateway_activity()
    live = any(i.get("last_seen") for i in data["backends"].values())
    return templates.render_template("views/workflow.html", state=state, workflow_live=live)