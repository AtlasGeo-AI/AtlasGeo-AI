# ==============================================================================
# SCRIPT_ID: views_webui_projects
# DESCRIPTION: Vista Proyectos de la WebUI: lista el registro de workspaces
#   (workspaces.json, única fuente de verdad), permite retomar un proyecto
#   (ver .atlas/ATLAS.md) o quitarlo del registro. Disponible también en la
#   vista CLI (atlas-ai project list/resume), de modo que el usuario no vuelve
#   a cargar nada. No existe projects.json ni atlas.json.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import code, counts_str, edit_btn, edit_tpl, empty, esc, filter_input
from atlas_ai.views.webui.registry import view


@view("projects", "Proyectos", "projects", "Proyectos",
      "Proyectos registrados (retomar sin recargar)", order=55)
def render(state: dict[str, Any]) -> str:
    plist = state.get("projects") or []

    def rows() -> str:
        if not plist:
            return empty("Sin proyectos registrados. Registra un workspace y Atlas creará "
                         "`.atlas/` dentro + la ficha en el registro.")
        trs = "".join(
            f"""<tr><td><b>{esc(p['name'])}</b></td><td>{code(p.get('path'))}</td>
            <td>{code(str(p.get('atlas_dir', '')))}</td>
            <td class="mono">{esc(counts_str(p.get('counts')))}</td>
            <td>{esc(p.get('scanned_at') or '-')}</td>
            <td><div class="row-actions">
              <button class="primary sm" data-resume="{esc(p['name'])}">Retomar</button>
              {edit_btn('edit-project', p['name'])}
              <button class="danger sm" data-job="project-remove" data-name="{esc(p['name'])}">Quitar</button>
            </div></td></tr>"""
            for p in plist
        )
        return (f'<table id="tbl-projects"><tr><th>Proyecto</th><th>Ruta</th><th>Carpeta .atlas</th>'
                f'<th>Catálogo</th><th>Escaneado</th><th>Acciones</th></tr>{trs}</table>')

    return f"""
<div class="card"><h3>Registro maestro de proyectos</h3>
  <p class="sub">Al registrarse un workspace, Atlas crea <code>.atlas/ATLAS.md</code> dentro del
  proyecto y guarda la ficha en el registro único <code>{esc('~/.atlasai/workspace/workspaces.json')}</code>
  (el mismo de Workspaces). No se genera <code>projects.json</code> ni <code>atlas.json</code>.
  Desde aquí se retoman sin re-escaneo.</p>
  <div style="margin:14px 0 10px">{filter_input('#tbl-projects', 'Filtrar por nombre o ruta…')}</div>
  <div class="wrap-gap">{rows()}</div></div>
{edit_tpl('edit-project', 'Guardar cambios', [
    {"name": "new_name", "label": "Nombre", "type": "text", "placeholder": "nombre del proyecto"},
], note="Renombra el proyecto (comparte registro con Workspaces).")}
"""