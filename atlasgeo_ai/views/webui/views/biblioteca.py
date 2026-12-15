"""Vistas "Biblioteca global" y "Workflows" de la WebUI (grupo Datos). Biblioteca: registrar carpetas de datos
que usa cualquier workspace (rasters, nubes, fotos de dron, scripts, documentos) con un alias y su sistema de
coordenadas (EPSG:4326 o zona UTM), reescanearlas, ver su catalogo y quitarlas (sin borrar archivos).
Workflows: registrar recetas (Batch Process de Metashape, modelos de QGIS) independientes de la Biblioteca,
ver sus pasos y quitarlas. Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.gateway.workflow_fields import WORKFLOW_FILE_FILTER
from atlasgeo_ai.tools.workflows import SOFTWARE_NAMES
from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.helpers import code, counts_str, empty, esc, filter_input
from atlasgeo_ai.views.webui.registry import view
from atlasgeo_ai.views.webui.views.workflow_editor import _build_menus_and_toolbar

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


def _crs_datalist() -> str:
    """Lista completa de zonas UTM WGS84 (1-60, norte y sur), con su rango de longitud y una ciudad de referencia."""
    opts = ['<option value="EPSG:4326">WGS 84 · coordenadas geográficas (lat/lon)</option>']
    for hemi, base, nombre in (("S", 32700, "Sur"), ("N", 32600, "Norte")):
        for z in range(1, 61):
            lon0 = -180 + (z - 1) * 6
            ref = _UTM_REF.get(f"{z}{hemi}")
            ref_txt = f" · {ref}" if ref else ""
            opts.append(
                f'<option value="{z}{hemi}">UTM {z} {nombre} · {lon0}° a {lon0 + 6}°{ref_txt} · EPSG:{base + z}</option>'
            )
    return f'<datalist id="bib-crs">{"".join(opts)}</datalist>'


CRS_DATALIST = _crs_datalist()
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
    return templates.render_template("views/biblioteca.html", state=state, CRS_DATALIST=CRS_DATALIST, filter_input=filter_input, _rows=_rows, items=items, empty=empty, code=code, esc=esc)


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
    items = state.get("workflows") or []
    cfg = state.get("workflows_cfg") or {}
    wf_templates = _wf_templates(items, cfg)
    menus_and_toolbar = _build_menus_and_toolbar()
    return templates.render_template(
        "views/workflow_editor.html",
        state=state,
        menus=menus_and_toolbar["menus"],
        toolbar=menus_and_toolbar["toolbar"],
        wf_templates=wf_templates,
    )