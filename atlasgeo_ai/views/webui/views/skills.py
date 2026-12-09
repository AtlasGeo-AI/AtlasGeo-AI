# ==============================================================================
# SCRIPT_ID: views_webui_skills
# DESCRIPTION: Vista Skills de la WebUI: lista las skills del usuario y las
#   quita (del perfil y del cerebro). Se agregan desde Documentos. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.helpers import badge, code, empty, esc, filter_input
from atlasgeo_ai.views.webui.registry import view


@view("skills", "Skills", "skills", "Skills",
      "Tus skills: procedimientos que el cerebro le recomienda al LLM", order=20)
def render(state: dict[str, Any]) -> str:
    skills = state.get("skills") or []

    def rows() -> str:
        if not skills:
            return empty("Aún no agregaste skills propias.")
        trs = "".join(
            f"""<tr><td><b>{esc(s['name'])}</b></td><td>{badge(s.get('active', True))}</td>
            <td>{code(s.get('path'))}</td>
            <td><div class="row-actions">
              <button class="danger sm" data-job="remove-skill" data-name="{esc(s['name'])}">Quitar</button>
            </div></td></tr>"""
            for s in skills
        )
        return f'<table id="tbl-skills"><tr><th>Skill</th><th>Estado</th><th>Ruta</th><th>Acciones</th></tr>{trs}</table>'

    return f"""
<div class="card">
  <div class="card-head"><h3>Tus skills</h3>
    <button type="button" class="primary sm" data-goto="documents">Cargar en Documentos</button></div>
  {filter_input('#tbl-skills', 'Filtrar skills…')}
  <div class="wrap-gap">{rows()}</div>
</div>
"""
