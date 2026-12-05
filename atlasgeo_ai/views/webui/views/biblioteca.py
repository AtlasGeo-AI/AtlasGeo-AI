# ==============================================================================
# SCRIPT_ID: views_webui_biblioteca
# DESCRIPTION: Vistas "Biblioteca global" y "Workflows" de la WebUI (grupo Datos). Biblioteca: registrar carpetas
#   de datos que usa cualquier workspace (rasters, nubes, fotos de dron, scripts, documentos) con un alias y su
#   sistema de coordenadas (EPSG:4326 o zona UTM), reescanearlas, ver su catalogo y quitarlas (sin borrar
#   archivos). Workflows: registrar recetas (Batch Process de Metashape, modelos de QGIS) independientes de la
#   Biblioteca, ver sus pasos y quitarlas. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry, views.workspaces (zonas UTM)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.gateway.workflow_fields import WORKFLOW_FILE_FILTER
from atlasgeo_ai.tools.workflows import SOFTWARE_NAMES
from atlasgeo_ai.views.webui.helpers import code, counts_str, empty, esc, filter_input
from atlasgeo_ai.views.webui.registry import view
from atlasgeo_ai.views.webui.views.workspaces import UTM_DATALIST

_UTM_OPTIONS = UTM_DATALIST.removeprefix('<datalist id="utm-zones">').removesuffix("</datalist>")
CRS_DATALIST = ('<datalist id="bib-crs"><option value="EPSG:4326">WGS 84 · coordenadas geográficas (lat/lon)'
                f"</option>{_UTM_OPTIONS}</datalist>")
_OMIT_LABEL = {"bases_datos": "bases de datos", "vectores": "vectores", "proyectos": "proyectos",
               "workflows": "workflows"}


def _omitidos(it: dict[str, Any]) -> str:
    om = it.get("omitidos") or {}
    if not om:
        return ""
    txt = ", ".join(f"{v} {_OMIT_LABEL.get(k, k)}" for k, v in om.items())
    return (f'<br><small style="color:var(--muted)" title="Las bases de datos y vectores van en Bases de datos; los '
            f'workflows en Workflows; los proyectos no se registran">omitidos: {esc(txt)}</small>')


def _scripts_button(it: dict[str, Any]) -> str:
    """Marca la carpeta donde se guardan los scripts que el usuario pide guardar (una subcarpeta por servidor)."""
    name = esc(it["nombre"])
    if it.get("carpeta_scripts"):
        return (f'<button class="ghost sm" data-job="scripts-biblioteca" data-name="{name}" data-off="1" '
                f'title="Aqui se guardan tus scripts. Clic para dejar de usarla (no borra nada)">'
                f'<span class="material-symbols-outlined">check</span> Carpeta de scripts</button>')
    return (f'<button class="ghost sm" data-job="scripts-biblioteca" data-name="{name}" '
            f'title="Los scripts que pidas guardar iran aqui, en una subcarpeta por servidor">Usar para scripts</button>')


def _rows(items: list[dict[str, Any]]) -> str:
    if not items:
        return empty("La Biblioteca esta vacia. Agrega una carpeta con el nombre del lugar o proyecto.")
    trs = "".join(
        f"""<tr><td><b>{esc(it['nombre'])}</b>{'' if it.get('conectada', True) else
            ' <span class="st-warn">no disponible</span>'}</td>
        <td>{code(it.get('path'))}</td>
        <td>{esc(it.get('crs') or '—')}{'' if not it.get('crs_distintos') else
            f' <span class="st-warn" title="archivos en otro CRS">{it["crs_distintos"]} distinto(s)</span>'}</td>
        <td class="mono">{esc(counts_str(it.get('counts')))}{_omitidos(it)}</td>
        <td>{esc(it.get('scanned_at') or '-')}</td>
        <td><div class="row-actions">
          <button class="ghost sm" data-job="rescan-biblioteca" data-name="{esc(it['nombre'])}">Rescanear</button>
          <button class="ghost sm" data-catalog="{esc(it['nombre'])}" data-catalog-src="biblioteca">Catálogo</button>
          {_scripts_button(it)}
          <button class="danger sm" data-job="remove-biblioteca" data-name="{esc(it['nombre'])}"
            title="Solo la quita del registro: tus archivos no se borran">Quitar</button>
        </div></td></tr>"""
        for it in items
    )
    return (f'<table id="tbl-biblioteca"><tr><th>Carpeta</th><th>Ruta</th><th>Sistema</th><th>Contenido</th>'
            f'<th>Escaneada</th><th>Acciones</th></tr>{trs}</table>')


@view("biblioteca", "Biblioteca", "biblioteca", "Biblioteca global",
      "Datos que comparten todos tus workspaces: rasters, nubes de puntos, fotos de dron y documentos", order=55)
def render(state: dict[str, Any]) -> str:
    items = state.get("biblioteca") or []
    return f"""
<div class="card">
  <div class="card-head"><h3>Agregar carpeta</h3></div>
  <form data-kind="add-biblioteca">
    <div class="upload-layout">
      <div class="upload-side">
        <p class="sub">Registra una carpeta con datos que quieras usar desde <b>cualquier</b> workspace: rasters
          (satelitales, DEM), nubes de puntos, fotos de dron, scripts y documentos. AtlasGeo anota tipo, CRS, extensión
          y resolución para encontrarlos por lugar. Nada se copia ni se modifica. Las bases de datos y vectores van en
          <b>Bases de datos</b> y las recetas en <b>Workflows</b>.</p>
        <div><label class="field-label" for="bib-name">Alias en la Biblioteca</label>
          <input id="bib-name" name="name" placeholder="se rellena con el nombre de la carpeta" maxlength="60">
          <small style="color:var(--muted)">Es solo una etiqueta para ti y el LLM (no renombra la carpeta).</small></div>
        <div><label class="field-label" for="bib-crs-in">Sistema de coordenadas <b>(obligatorio)</b></label>
          <input id="bib-crs-in" name="crs" list="bib-crs" required
                 placeholder="EPSG:4326  ·  o zona UTM: 18S, 17S, 32718…"></div>
        {CRS_DATALIST}
      </div>
      <div class="upload-main">
        <div class="dropzone drop-wide" data-pick="#bib-path" data-pick-name="#bib-name"
             data-pick-label="Elegir carpeta de datos">
          <span class="material-symbols-outlined drop-ico">local_library</span>
          <div class="big">Elegir carpeta de datos</div>
          <small>no puede estar dentro de un workspace (lo de un workspace solo se usa ahí)</small>
        </div>
        <input type="hidden" name="path" id="bib-path">
        <button class="primary">Agregar a la Biblioteca</button>
      </div>
    </div>
  </form>
</div>

<div class="card"><h3>Carpetas de la Biblioteca</h3>
  <p class="sub" style="margin-top:6px">Para el LLM son de <b>solo lectura</b>: usa estos archivos como entrada y
    guarda los productos en el workspace. Si un archivo del workspace se llama igual, gana el del workspace.
    <b>Usar para scripts</b> marca la carpeta donde se guardan los scripts que le pidas guardar al LLM.</p>
  <div style="margin:14px 0 10px">{filter_input('#tbl-biblioteca', 'Filtrar por nombre o ruta…')}</div>
  <div class="wrap-gap">{_rows(items)}</div></div>
"""


def _wf_warning(it: dict[str, Any]) -> str:
    """Icono de aviso solo si algo falla (archivo no encontrado, problemas en la receta o fuera de su carpeta)."""
    notes = (["Archivo no encontrado"] if it.get("estado") == "no_encontrado" else []) + list(it.get("problemas") or [])
    if it.get("mal_ubicado"):
        notes.append(it["mal_ubicado"])
    if not notes:
        return ""
    return (f'<span class="material-symbols-outlined st-warn wf-warn" title="{esc(" · ".join(notes))}">'
            "warning</span>")


def _wf_edit_button(it: dict[str, Any]) -> str:
    if it.get("software") != "atlas":
        return ""
    return (f'<button class="ghost sm" data-wfe-open="{esc(it["nombre"])}" '
            'title="Editar la receta en el editor visual">Editar</button>')


def _wf_rows(items: list[dict[str, Any]]) -> str:
    if not items:
        return empty("Sin workflows. Registra un Batch Process de Metashape, un modelo de QGIS, una caja de ArcGIS Pro, "
                     "un modelo de ENVI o una receta de AtlasGeo.")
    rows = []
    for it in items:
        software = it.get("software") or ""
        pasos = len(it.get("pasos") or [])
        rows.append(f"""<div class="wf-row">
      <div class="wf-row-name"><b title="{esc(it.get('path') or '')}">{esc(it['nombre'])}</b>{_wf_warning(it)}</div>
      <span class="wf-badge">{esc(SOFTWARE_NAMES.get(software, software))}</span>
      <span class="wf-row-meta">v{it.get('version', 1)} · {pasos} paso{'' if pasos == 1 else 's'}</span>
      <div class="row-actions">
        {_wf_edit_button(it)}<button class="ghost sm" data-job="open-workflow" data-name="{esc(it['nombre'])}"
          title="Abrir el archivo para editarlo">Abrir</button>
        <button class="ghost sm" data-job="open-workflow-folder" data-name="{esc(it['nombre'])}"
          title="Mostrar el archivo en su carpeta">Carpeta</button>
        <button class="ghost sm" data-job="validate-workflow" data-name="{esc(it['nombre'])}"
          title="Revisa los pasos (orden, dependencias) antes de ejecutar">Validar</button>
        <button class="danger sm" data-job="remove-workflow" data-name="{esc(it['nombre'])}"
          title="Solo lo quita del registro: el archivo no se borra">Quitar</button></div>
    </div>""")
    return f'<div class="wf-list">{"".join(rows)}</div>'


_WF_INTRO = """<p class="sub">Tus recetas, independientes de la Biblioteca y de los workspaces: el <b>Batch Process</b> de
  Metashape (<code>.xml</code>), un modelo de QGIS (<code>.model3</code>), una caja de ArcGIS Pro
  (<code>.atbx</code>/<code>.tbx</code>), un modelo de ENVI Modeler (<code>.model</code>) o una <b>receta de AtlasGeo</b>
  (<code>.atlas.json</code>: encadena herramientas de varios programas). Lo que guardes en tu carpeta de workflows se
  registra solo; al editarlo, AtlasGeo vuelve a leer sus pasos. El LLM los ve con <code>workflow_list</code> y los usa
  tal cual.</p>"""


def _wf_templates(items: list[dict[str, Any]], cfg: dict[str, Any]) -> str:
    """Ventanas que abre la cinta de la pestaña Workflows: mis workflows, registrar uno y la carpeta."""
    base = cfg.get("carpeta")
    folder = (f"Carpeta de workflows: {code(base)}" if base else
              '<span class="st-warn">Aún no hay carpeta de workflows</span>: configúrala (Inicio → Carpeta) para que '
              "el LLM pueda guardar sus recetas.")
    return f"""
<template id="tpl-wf-list">
  {_WF_INTRO}
  <p class="sub">{folder}</p>
  {_wf_rows(items)}
</template>
<template id="tpl-wf-register">
  <p class="sub">Elige el archivo: <code>.xml</code> (Metashape), <code>.model3</code> (QGIS), <code>.atbx</code>/<code>.tbx</code>
    (ArcGIS Pro), <code>.model</code> (ENVI) o <code>.atlas.json</code> (AtlasGeo).</p>
  <form data-kind="add-workflow" style="display:grid;gap:10px;margin-top:10px">
    <div class="dropzone drop-wide" data-pick-file="#wf-path" data-pick-label="Elegir archivo del workflow"
         data-pick-filter="{esc(WORKFLOW_FILE_FILTER)}">
      <span class="material-symbols-outlined drop-ico">schema</span>
      <div class="big">Elegir archivo del workflow</div><small>haz clic para buscar en tu computador</small>
    </div>
    <input type="hidden" name="path" id="wf-path">
    <div><label class="field-label" for="wf-name">Alias</label>
      <input id="wf-name" name="name" maxlength="60" placeholder="por defecto, el nombre del archivo"></div>
    <label><input type="checkbox" name="copiar" value="1"> copiar a mi carpeta de workflows</label>
    <button class="primary">Registrar workflow</button>
  </form>
</template>
<template id="tpl-wf-folder">
  <p class="sub">La carpeta principal de tus workflows. AtlasGeo crea dentro una subcarpeta por programa
    (<code>atlas</code>, <code>qgis</code>, <code>arcgis</code>, <code>metashape</code>, <code>envi</code>): lo que
    guardes ahí se registra solo y ahí guarda el LLM sus recetas.{f" Actual: {code(base)}" if base else ""}</p>
  <form data-kind="set-workflows-folder" style="margin-top:12px">
    <label class="field-label">Usar una carpeta que ya tengo</label>
    <div class="dropzone drop-wide" data-pick="#wf-dir-use" data-pick-label="Elegir carpeta">
      <span class="material-symbols-outlined drop-ico">folder_open</span>
      <div class="big">Elegir carpeta</div><small>haz clic para buscar en tu computador</small>
    </div>
    <input type="hidden" name="path" id="wf-dir-use">
    <button class="primary">Usar esta carpeta</button>
  </form>
  <form data-kind="set-workflows-folder" style="margin-top:18px">
    <label class="field-label">Crear una carpeta nueva</label>
    <div class="dropzone drop-wide" data-pick="#wf-dir-parent" data-pick-label="Elegir dónde crearla">
      <span class="material-symbols-outlined drop-ico">create_new_folder</span>
      <div class="big">Elegir dónde crearla</div><small>haz clic para buscar en tu computador</small>
    </div>
    <input type="hidden" name="path" id="wf-dir-parent">
    <input name="nombre" required maxlength="80" placeholder="Nombre de la carpeta, p. ej. Mis workflows">
    <button class="primary">Crear carpeta</button>
  </form>
</template>"""


@view("workflows", "Workflows", "workflows", "Workflows",
      "Arma, guarda y ejecuta tus recetas de procesamiento (AtlasGeo, Metashape, QGIS, ArcGIS Pro, ENVI)", order=56)
def render_workflows(state: dict[str, Any]) -> str:
    from atlasgeo_ai.views.webui.views.workflow_editor import editor_html

    return editor_html(_wf_templates(state.get("workflows") or [], state.get("workflows_cfg") or {}))
