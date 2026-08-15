# ==============================================================================
# SCRIPT_ID: views_webui_skills
# DESCRIPTION: Vista Skills de la WebUI: registrar skill y listar los
#   registrados. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import badge, code, empty, esc, filter_input
from atlas_ai.views.webui.registry import view


@view("skills", "Skills", "skills", "Skills",
      "Skills registrados disponibles para el agente", order=20)
def render(state: dict[str, Any]) -> str:
    skills = state.get("skills") or []

    def rows() -> str:
        if not skills:
            return empty("Sin skills registrados. Usa el formulario para registrar uno.")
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
<div class="grid">
  <div class="card"><h3>Registrar skill</h3>
    <p class="sub">Nombre (de skills/) o ruta a una carpeta con SKILL.md.</p>
    <form data-kind="install-skill">
      <input name="name_or_path" placeholder="ej. spatial_machine_learning o C:/ruta/mi-skill" required>
      <button class="primary">Registrar skill</button>
    </form></div>
  <div class="card"><h3>Skills registrados</h3>
    <div style="margin:0 0 10px">{filter_input('#tbl-skills', 'Filtrar skills…')}</div>
    <div class="wrap-gap">{rows()}</div></div>
</div>
"""