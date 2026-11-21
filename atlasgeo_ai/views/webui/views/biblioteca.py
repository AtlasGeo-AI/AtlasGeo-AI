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
    guarda los productos en el workspace. Si un archivo del workspace se llama igual, gana el del workspace.</p>
  <div style="margin:14px 0 10px">{filter_input('#tbl-biblioteca', 'Filtrar por nombre o ruta…')}</div>
  <div class="wrap-gap">{_rows(items)}</div></div>
"""


_WF_STATE = {"ok": ("st-ok", "al día"), "actualizado": ("st-ok", "actualizado (se releyó)"),
             "no_encontrado": ("st-warn", "archivo no encontrado")}


def _wf_rows(items: list[dict[str, Any]]) -> str:
    if not items:
        return empty("Sin workflows. Registra un Batch Process de Metashape, un modelo de QGIS, una caja de ArcGIS Pro, "
                     "un modelo de ENVI o una receta de AtlasGeo.")
    trs = []
    for it in items:
        cls, label = _WF_STATE.get(it.get("estado"), ("", it.get("estado") or ""))
        pasos = " → ".join(it.get("pasos") or []) or "(pasos no legibles: se ejecuta igual)"
        trs.append(f"""<tr><td><b>{esc(it['nombre'])}</b></td><td>{esc(it.get('software'))} · v{it.get('version', 1)}</td>
        <td><span class="{cls}">{esc(label)}</span></td><td><small>{esc(pasos)}</small></td><td>{code(it.get('path'))}</td>
        <td><div class="row-actions">
          <button class="ghost sm" data-job="validate-workflow" data-name="{esc(it['nombre'])}"
            title="Revisa los pasos (orden, dependencias) antes de ejecutar">Validar</button>
          <button class="danger sm" data-job="remove-workflow" data-name="{esc(it['nombre'])}"
            title="Solo lo quita del registro: el archivo no se borra">Quitar</button></div></td></tr>""")
    return (f'<table id="tbl-workflows"><tr><th>Workflow</th><th>Programa</th><th>Estado</th><th>Pasos</th>'
            f'<th>Archivo</th><th></th></tr>{"".join(trs)}</table>')


@view("workflows", "Workflows", "workflows", "Workflows",
      "Tus recetas de procesamiento (Metashape, QGIS, ArcGIS Pro, ENVI) para que AtlasGeo las ejecute tal cual", order=56)
def render_workflows(state: dict[str, Any]) -> str:
    items = state.get("workflows") or []
    return f"""
<div class="card">
  <div class="card-head"><h3>Registrar workflow</h3></div>
  <form data-kind="add-workflow">
    <div class="upload-layout">
      <div class="upload-side">
        <p class="sub">Tus recetas, independientes de la Biblioteca y de los workspaces: el <b>Batch Process</b> de
          Metashape (<i>Workflow → Batch Process → Save</i>, <code>.xml</code>), un modelo de QGIS
          (<code>.model3</code>), una caja de ArcGIS Pro (<code>.atbx</code>/<code>.tbx</code>), un modelo de ENVI
          Modeler (<code>.model</code>) o una <b>receta de AtlasGeo</b> (<code>.atlas.json</code>: encadena
          herramientas de varios programas; pídele al LLM que guarde como receta algo que ya salió bien). El archivo
          se queda donde está: edítalo en su programa y AtlasGeo vuelve a leer sus pasos solo.</p>
        <div><label class="field-label" for="wf-name">Alias</label>
          <input id="wf-name" name="name" placeholder="ej. Dron RGB estándar (por defecto, el nombre del archivo)"
                 maxlength="60"></div>
      </div>
      <div class="upload-main">
        <div class="dropzone drop-wide" data-pick-file="#wf-path" data-pick-label="Elegir archivo del workflow"
             data-pick-filter="Workflows|*.xml;*.model3;*.atbx;*.tbx;*.model;*.atlas.json|Todos los archivos|*.*">
          <span class="material-symbols-outlined drop-ico">schema</span>
          <div class="big">Elegir archivo del workflow</div>
          <small>.xml (Metashape) · .model3 (QGIS) · .atbx/.tbx (ArcGIS Pro) · .model (ENVI) · .atlas.json (AtlasGeo)</small>
        </div>
        <input type="hidden" name="path" id="wf-path">
        <button class="primary">Registrar workflow</button>
      </div>
    </div>
  </form>
</div>

<div class="card"><h3>Mis workflows</h3>
  <p class="sub" style="margin-top:6px">El LLM los ve con <code>workflow_list</code> y debe usarlos tal cual, sin cambiar
    tus parámetros.</p>
  <div style="margin:14px 0 10px">{filter_input('#tbl-workflows', 'Filtrar por nombre, programa o paso…')}</div>
  <div class="wrap-gap">{_wf_rows(items)}</div></div>
"""
