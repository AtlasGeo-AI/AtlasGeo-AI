# ==============================================================================
# SCRIPT_ID: views_webui_workspaces
# DESCRIPTION: Vista Workspaces de la WebUI: cargar/escanean carpetas de
#   proyecto y listarlas con su catálogo. Al registrarla, Atlas crea .atlas/
#   dentro del proyecto y lo indexa en el registro de workspaces. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.helpers import code, counts_str, edit_btn, edit_tpl, empty, esc, filter_input
from atlas_ai.views.webui.registry import view


@view("workspaces", "Workspaces", "workspaces", "Workspaces",
      "Crea tu espacio de trabajo, mapea carpetas y gestiona proyectos", order=50)
def render(state: dict[str, Any]) -> str:
    wss = state.get("workspaces") or []

    def active_cell(w: dict) -> str:
        if w.get("active"):
            return ('<div class="row-actions"><span class="tag active">Activo</span>'
                    f'<button class="ghost sm" data-job="set-active-workspace" data-workspace="{esc(w["name"])}" '
                    'data-active="0" title="Quitarlo de los activos (el LLM no lo usará por defecto)">'
                    'Quitar activo</button></div>')
        return (f'<div class="row-actions"><button class="ghost sm" '
                f'data-job="set-active-workspace" data-workspace="{esc(w["name"])}" '
                f'data-active="1">Activar</button></div>')

    def rows() -> str:
        if not wss:
            return empty("Sin workspaces cargados. Crea uno nuevo, mapea una carpeta o carga un workspace.")
        trs = "".join(
            f"""<tr><td><b>{esc(w['name'])}</b></td><td>{code(w.get('path'))}</td>
            <td class="mono">{esc(counts_str(w.get('counts')))}</td>
            <td>{esc(w.get('scanned_at') or '-')}</td>
            <td>{active_cell(w)}</td>
            <td><div class="row-actions">
              <button class="ghost sm" data-job="rescan-workspace" data-name="{esc(w['name'])}">Rescanear</button>
              <button class="ghost sm" data-catalog="{esc(w['name'])}">Catálogo</button>
              {edit_btn('edit-workspace', w['name'])}
              <button class="danger sm" data-job="remove-workspace" data-name="{esc(w['name'])}">Eliminar</button>
            </div></td></tr>"""
            for w in wss
        )
        return (f'<table id="tbl-workspaces"><tr><th>Workspace</th><th>Ruta</th><th>Catálogo</th>'
                f'<th>Escaneado</th><th>Estado</th><th>Acciones</th></tr>{trs}</table>')

    actives = state.get("active_workspaces") or []
    if actives:
        tags = " ".join(f"<code>{esc(a)}</code>" for a in actives)
        banner = (f'<p class="sub" style="margin-top:6px">Workspaces <b>activos</b> (foco global): '
                  f'{tags}. Cada LLM trabaja con su propio foco (ATLAS_WORKSPACE) o con estos '
                  f'salvo que indiques otro explícitamente.</p>')
    else:
        banner = ('<p class="sub" style="margin-top:6px">Activa uno o varios workspaces para que '
                  'el LLM se centre solo en ellos (ahorra tokens).</p>')

    return f"""
<div class="grid">
  <div class="card"><h3>Crear espacio de trabajo</h3>
    <p class="sub">Crea una carpeta NUEVA para tu proyecto en tu computador (donde quieras
      guardarla). Atlas genera su mapeo <code>.atlas/</code> dentro y la registra.</p>
    <form data-kind="add-workspace" data-create-workspace="1">
      <input name="name" placeholder="nombre (ej. catastro_pasco)" required>
      <div class="dropzone" data-pick="#ws-create-path" data-pick-label="Elegir carpeta (dónde guardarla)">
        <div class="big">Elegir carpeta</div>
        <small>haz clic para buscar dónde guardarla en tu computador</small>
      </div>
      <input type="hidden" name="path" id="ws-create-path">
      <button class="primary">Crear espacio de trabajo</button>
      <input type="hidden" name="create" value="1">
    </form>
  </div>

  <div class="card"><h3>Registrar espacio de trabajo</h3>
    <p class="sub">¿Ya tienes tu carpeta de workspace (te la compartieron o ya existe)?
      Haz clic, busca la carpeta y Atlas la mapea en su lugar + <code>.atlas/</code>.</p>
    <div class="dropzone" data-pick-map data-pick-label="Buscar carpeta y mapear">
      <div class="big">Elegir carpeta</div>
      <small>haz clic para buscar tu carpeta de workspace</small>
    </div>
  </div>

  <div class="card"><h3>Cargar workspace sin mapeo</h3>
    <p class="sub">Si tu workspace aún no tiene sus archivos mapeados, Atlas crea el mapeo
      <code>.atlas/</code> ahí mismo dentro de su carpeta y luego lo registra en tu perfil.
      El nombre del workspace se toma de la carpeta elegida.</p>
    <form data-kind="add-workspace">
      <div class="dropzone" data-pick="#ws-load-path" data-pick-label="Elegir carpeta (su carpeta)">
        <div class="big">Elegir carpeta</div>
        <small>haz clic para buscar la carpeta del workspace (su nombre será el del workspace)</small>
      </div>
      <input type="hidden" name="path" id="ws-load-path">
      <button class="primary">Cargar y mapear</button>
    </form>
  </div>
</div>
<div class="card" style="margin-top:16px"><h3>Mis espacios de trabajo</h3>
  {banner}
  <div style="margin:14px 0 10px">{filter_input('#tbl-workspaces', 'Filtrar por nombre o ruta…')}</div>
  <div class="wrap-gap">{rows()}</div></div>
{edit_tpl('edit-workspace', 'Guardar cambios', [
    {"name": "new_name", "label": "Nombre", "type": "text", "placeholder": "nombre del workspace"},
], note="Renombra el workspace en el registro. La ruta y el catálogo se mantienen.")}
"""