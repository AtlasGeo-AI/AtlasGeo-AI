# ==============================================================================
# SCRIPT_ID: views_webui_workspaces
# DESCRIPTION: Vista Workspaces de la WebUI: cargar/escanean carpetas de
#   proyecto y listarlas con su catálogo. Al registrarla, AtlasGeo crea .atlasgeo/
#   dentro del proyecto y lo indexa en el registro de workspaces. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
from typing import Any

from atlasgeo_ai.views.webui.helpers import code, counts_str, edit_btn, edit_tpl, empty, esc, filter_input
from atlasgeo_ai.views.webui.registry import view


# Ciudades de referencia por zona UTM WGS84 (solo como pista visual; cualquier zona 1-60 N/S es válida).
_UTM_REF: dict[str, str] = {
    "11N": "Los Ángeles", "14N": "Ciudad de México", "17N": "Miami · Quito norte", "18N": "Nueva York · Bogotá",
    "19N": "Caracas", "29N": "Lisboa · Dakar", "30N": "Madrid · Londres", "31N": "París · Lagos",
    "32N": "Berlín · Zúrich", "33N": "Roma · Varsovia", "35N": "Atenas · Kiev", "36N": "El Cairo · Estambul",
    "37N": "Riad · Moscú", "39N": "Teherán", "43N": "Nueva Delhi", "44N": "Bombay oeste", "47N": "Bangkok",
    "48N": "Chengdú · Hanói", "49N": "Cantón · Singapur", "50N": "Pekín · Manila", "51N": "Shanghái · Seúl",
    "52N": "Harbin", "54N": "Tokio", "17S": "Guayaquil · Lima oeste", "18S": "Lima · Cusco", "19S": "Santiago · La Paz",
    "20S": "Santa Cruz (Bolivia)", "21S": "Buenos Aires · Asunción", "22S": "Río de Janeiro", "23S": "São Paulo",
    "34S": "Ciudad del Cabo", "35S": "Johannesburgo", "36S": "Nairobi sur", "55S": "Melbourne", "56S": "Sídney",
    "60S": "Auckland",
}


def _utm_datalist() -> str:
    """Lista completa de zonas UTM WGS84 (1-60, norte y sur), con su rango de longitud y una ciudad de referencia."""
    opts = []
    for hemi, base, nombre in (("S", 32700, "Sur"), ("N", 32600, "Norte")):
        for z in range(1, 61):
            lon0 = -180 + (z - 1) * 6
            ref = _UTM_REF.get(f"{z}{hemi}")
            ref_txt = f" · {ref}" if ref else ""
            opts.append(
                f'<option value="{z}{hemi}">UTM {z} {nombre} · {lon0}° a {lon0 + 6}°{ref_txt} · EPSG:{base + z}</option>'
            )
    return f'<datalist id="utm-zones">{"".join(opts)}</datalist>'


UTM_DATALIST = _utm_datalist()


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

    def auto_cell(w: dict) -> str:
        a = w.get("automatizacion") or {}
        if not a:
            return '<span style="color:var(--muted)">—</span>'
        errores = "resuelve solo" if a.get("errores") == "resolver" else "pide confirmación"
        vig = '<span class="st-ok">vigilante</span>' if a.get("vigilante") else '<span style="color:var(--muted)">sin vigilante</span>'
        return f"<small>{esc(errores)} · {vig}</small>"

    def rows() -> str:
        if not wss:
            return empty("Sin workspaces cargados. Crea uno nuevo, mapea una carpeta o carga un workspace.")
        trs = "".join(
            f"""<tr><td><b>{esc(w['name'])}</b></td><td>{code(w.get('path'))}</td>
            <td class="mono">{esc(counts_str(w.get('counts')))}</td>
            <td>{esc(w.get('utm_zone') or '—')}</td>
            <td>{auto_cell(w)}</td>
            <td>{esc(w.get('scanned_at') or '-')}</td>
            <td>{active_cell(w)}</td>
            <td><div class="row-actions">
              <button class="primary sm" data-resume="{esc(w['name'])}" title="Retomar sin re-escanear">Retomar</button>
              <button class="ghost sm" data-job="rescan-workspace" data-name="{esc(w['name'])}">Rescanear</button>
              <button class="ghost sm" data-catalog="{esc(w['name'])}">Catálogo</button>
              {edit_btn('edit-workspace', w['name'])}
              <button class="danger sm" data-job="remove-workspace" data-name="{esc(w['name'])}">Eliminar</button>
            </div></td></tr>"""
            for w in wss
        )
        return (f'<table id="tbl-workspaces"><tr><th>Workspace</th><th>Ruta</th><th>Catálogo</th><th>UTM</th>'
                f'<th>Automatización</th><th>Escaneado</th><th>Estado</th><th>Acciones</th></tr>{trs}</table>')

    def automation_tpl() -> str:
        """Ventana emergente (botón Automatización). Cada opción trae la configuración actual de su workspace
        (`data-fill`): al elegirlo se rellenan los campos."""
        opts = "".join(
            f'<option value="{esc(w["name"])}" data-fill="{esc(json.dumps(w.get("automatizacion") or {}))}">'
            f'{esc(w["name"])}</option>' for w in wss)
        return f"""
<template id="tpl-automation">
  <form data-kind="set-automation" class="edit-form">
    <label class="edit-field"><span>Workspace</span><select name="name" required>{opts}</select></label>
    <label class="edit-field"><span>Si un proceso falla</span>
      <select name="errores">
        <option value="confirmar">Pedir confirmación antes de reintentar</option>
        <option value="resolver">El LLM corrige y continúa solo (máx. 3 intentos)</option>
      </select></label>
    <label class="edit-field"><span>Atlas modo vigilante</span>
      <span><input type="checkbox" name="vigilante" value="1"> despierta al LLM solo ante un error o al terminar</span>
    </label>
    <button class="primary">Guardar</button>
  </form>
</template>"""

    actives = state.get("active_workspaces") or []
    if actives:
        tags = " ".join(f"<code>{esc(a)}</code>" for a in actives)
        banner = (f'<p class="sub" style="margin-top:6px">Workspaces <b>activos</b> (foco global): '
                  f'{tags}. Cada LLM trabaja con su propio foco (ATLASGEO_WORKSPACE) o con estos '
                  f'salvo que indiques otro explícitamente.</p>')
    else:
        banner = ('<p class="sub" style="margin-top:6px">Activa uno o varios workspaces para que '
                  'el LLM se centre solo en ellos (ahorra tokens).</p>')

    automation_btn = (
        '<div class="row-actions" style="justify-content:flex-end;margin-bottom:12px">'
        '<button class="ghost" data-modal-tpl="tpl-automation" data-modal-title="Automatización del workspace">'
        '<span class="material-symbols-outlined">tune</span> Automatización</button></div>' if wss else "")

    return f"""
{automation_btn}
<div class="grid-2">
<div class="card">
  <div class="card-head"><h3>Crear espacio de trabajo</h3></div>
  <form data-kind="add-workspace" data-create-workspace="1">
    <div><label class="field-label" for="ws-create-name">Nombre del workspace</label>
      <input id="ws-create-name" name="name" placeholder="nombre (ej. catastro_pasco)" required></div>
    <div><label class="field-label" for="ws-create-utm">Zona UTM de trabajo <b>(obligatoria)</b></label>
      <input id="ws-create-utm" name="utm_zone" list="utm-zones" placeholder="ej. 18S  ·  50N  ·  o escribe tu ciudad (Lima, Madrid…)" required></div>
    {UTM_DATALIST}
    <div class="dropzone drop-wide" data-pick="#ws-create-path" data-pick-label="Elegir carpeta (dónde guardarla)">
      <span class="material-symbols-outlined drop-ico">create_new_folder</span>
      <div class="big">Elegir carpeta (dónde guardarla)</div>
    </div>
    <input type="hidden" name="path" id="ws-create-path">
    <input type="hidden" name="create" value="1">
    <button class="primary">Crear espacio de trabajo</button>
  </form>
</div>

<div class="card">
  <div class="card-head"><h3>Registrar carpeta existente</h3></div>
  <div><label class="field-label" for="ws-map-utm">Zona UTM de trabajo <b>(obligatoria)</b></label>
    <input id="ws-map-utm" list="utm-zones" placeholder="ej. 18S  ·  50N  ·  o escribe tu ciudad (Lima, Madrid…)" required></div>
  <div class="dropzone drop-wide" data-pick-map data-pick-label="Buscar carpeta y mapear">
    <span class="material-symbols-outlined drop-ico">folder_open</span>
    <div class="big">Buscar carpeta y mapear</div>
  </div>
</div>
</div>

<div class="card"><h3>Mis espacios de trabajo</h3>
  {banner}
  <div style="margin:14px 0 10px">{filter_input('#tbl-workspaces', 'Filtrar por nombre o ruta…')}</div>
  <div class="wrap-gap">{rows()}</div></div>
{automation_tpl()}
{edit_tpl('edit-workspace', 'Guardar cambios', [
    {"name": "new_name", "label": "Nombre", "type": "text", "placeholder": "nombre del workspace"},
    {"name": "utm_zone", "label": "Zona UTM (opcional)", "type": "text", "placeholder": "18S, 50N o EPSG:32650"},
], note="Renombra el workspace y/o define su zona UTM de trabajo. La ruta y el catálogo se mantienen.")}
"""