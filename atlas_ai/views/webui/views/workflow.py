# ==============================================================================
# SCRIPT_ID: views_webui_workflow
# DESCRIPTION: Vista "Workflow": diagrama en vivo de qué backends están
#   arriba/abajo y qué herramientas se están llamando (Fase 2.3 del plan de
#   desarrollo). El gateway corre en un proceso separado de la WebUI (ver
#   obsidian/AtlasAI/Memoria/errores_frecuentes.md) — el diagrama se alimenta
#   con polling de /api/gateway/activity (definido sobre gateway_activity(),
#   que lee el JSONL de eventos del gateway: core/activity_store.py). Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento (contenedor + JS de polling en app.js)"}
# DEPENDENCIES: [views.webui.helpers, registry, tools.gateway_activity]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.tools.gateway_activity import gateway_activity
from atlas_ai.views.webui.helpers import empty
from atlas_ai.views.webui.registry import view


@view("workflow", "Workflow", "mediation", "Workflow en tiempo real",
      "Qué backend está haciendo qué, ahora mismo", order=65)
def render(state: dict[str, Any]) -> str:
    data = gateway_activity()
    has_data = bool(data["backends"])
    empty_html = "" if has_data else empty(
        "Sin datos aún: arranca el gateway (atlas-gateway) para ver el flujo aquí."
    )

    return f"""
<div class="card flow-card" style="margin-bottom:16px">
  <div class="flow-head"><h3>Flujo en vivo</h3><span class="flow-live"><i></i>en directo</span></div>
  {empty_html}
  <div id="workflow-diagram"></div>
</div>
<div class="card" style="margin-bottom:16px">
  <h3>En ejecución ahora</h3>
  <div id="workflow-running"></div>
</div>
<div class="card" style="margin-bottom:16px">
  <h3>Jobs y pasos</h3>
  <p class="sub">Validación de scripts, reportes y demás trabajos con seguimiento paso a paso.</p>
  <div id="workflow-jobs"></div>
</div>
<div class="card" style="margin-bottom:16px">
  <h3>Actividad reciente</h3>
  <div id="workflow-activity"></div>
</div>
<div class="card">
  <h3>Uso de herramientas</h3>
  <p class="sub">Acumulado desde que el gateway empezó a registrar: qué se usa de verdad, cuánto tarda y cuánto falla.</p>
  <div id="workflow-usage"></div>
</div>
"""
