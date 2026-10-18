# ==============================================================================
# SCRIPT_ID: views_webui_skills
# DESCRIPTION: Vista Skills de la WebUI: instalar skill (local o GitHub),
#   listar, actualizar y quitar los registrados. Sin LLM.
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
      "Skills registrados disponibles para el agente", order=20)
def render(state: dict[str, Any]) -> str:
    skills = state.get("skills") or []

    def rows() -> str:
        if not skills:
            return empty("Sin skills registrados. Usa el formulario para instalar uno.")
        trs = "".join(
            f"""<tr><td><b>{esc(s['name'])}</b></td><td>{badge(s.get('active', True))}</td>
            <td>{code(s.get('path'))}</td>
            <td><div class="row-actions">
              <button class="ghost sm" data-job="update-skill" data-name="{esc(s['name'])}">Actualizar</button>
              <button class="danger sm" data-job="remove-skill" data-name="{esc(s['name'])}">Quitar</button>
            </div></td></tr>"""
            for s in skills
        )
        return f'<table id="tbl-skills"><tr><th>Skill</th><th>Estado</th><th>Ruta</th><th>Acciones</th></tr>{trs}</table>'

    return f"""
<div class="grid">
  <div class="card"><h3>Instalar skill</h3>
    <p class="sub">Nombre (de skills/), ruta a carpeta con SKILL.md, <b>o URL de GitHub</b>.</p>
    <form data-kind="install-skill">
      <input name="name_or_path" placeholder="spatial_ml · /ruta/a/mi-skill · https://github.com/user/skill" required>
      <label class="sub" style="display:flex;gap:6px;align-items:center;margin:6px 0">
        <input type="checkbox" name="allow_risky"> Permitir hallazgos sospechosos (solo si confías en el origen)</label>
      <button class="primary">Revisar e instalar skill</button>
    </form></div>
  <div class="card"><h3>Skills registrados</h3>
    <div style="margin:0 0 10px">{filter_input('#tbl-skills', 'Filtrar skills…')}</div>
    <div class="wrap-gap">{rows()}</div></div>
</div>
"""
