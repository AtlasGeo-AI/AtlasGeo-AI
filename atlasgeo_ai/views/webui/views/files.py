# ==============================================================================
# SCRIPT_ID: views_webui_files
# DESCRIPTION: Vista Archivos de la WebUI:
#   - Soltar archivos/carpetas dentro de un workspace ya creado (drag&drop).
#   - Buscar en los workspaces registrados y abrir en el sistema (os.startfile).
#   La creación de workspaces (plantilla) y el mapeo de carpetas viven en la
#   vista Workspaces. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.helpers import esc
from atlasgeo_ai.views.webui.registry import view


def _files_ws_options(state: dict[str, Any]) -> str:
    ws = state.get("workspaces") or []
    active = state.get("active_workspace") or ""
    opts = "".join(
        f"<option value='{esc(w['name'])}' " + ("selected" if w["name"] == active else "") +
        f">{esc(w['name'])}</option>" for w in ws)
    return f"<select id='files-workspace'><option value=''>Todos los workspaces</option>{opts}</select>"


def _drop_ws_options(state: dict[str, Any]) -> str:
    ws = state.get("workspaces") or []
    active = state.get("active_workspace") or ""
    if not ws:
        return ("<select id='drop-workspace'><option value=''>Sin workspaces</option></select>"
                "<p class='sub'>Crea o mapea un workspace en la pestaña Workspaces.</p>")
    opts = "".join(
        f"<option value='{esc(w['name'])}' " + ("selected" if w["name"] == active else "") +
        f">{esc(w['name'])}</option>" for w in ws)
    return f"<select id='drop-workspace'>{opts}</select>"


def active_note(active: str) -> str:
    if not active:
        return ""
    return (f"<p class='sub' style='margin-top:6px'>Workspace activo (foco del LLM): "
            f"<code>{esc(active)}</code>. Se preselecciona aquí.</p>")


@view("files", "Archivos", "workspaces", "Archivos",
      "Suelta archivos en tus workspaces y búscalos", order=45)
def render(state: dict[str, Any]) -> str:
    return f"""
<div class="card">
  <div class="card-head"><h3>Soltar archivos en un workspace</h3></div>
  <div class="upload-layout">
    <div class="upload-side">
      <label class="field-label" for="drop-workspace">Workspace destino</label>
      {_drop_ws_options(state)}
      <p class="sub">AtlasGeo copia los archivos dentro del workspace y re-escanea su catálogo (soporta
         subcarpetas). Los documentos (Word, PDF, Excel, PowerPoint, HTML) se convierten solos a
         Markdown, sin gastar tokens: normas y teoría van a Docs del cerebro y los procedimientos
         ejecutables se registran como skill.</p>
    </div>
    <div class="dropzone drop-wide" id="dropzone">
      <span class="material-symbols-outlined drop-ico">cloud_upload</span>
      <div class="big">Arrastra archivos o carpetas aquí</div>
      <small>o elige archivos sueltos / una carpeta completa (con subcarpetas)</small>
      <div class="drop-actions">
        <span class="drop-pick" id="pick-files-btn">Seleccionar archivos</span>
        <span class="drop-pick" id="pick-folder-btn">Seleccionar carpeta</span>
      </div>
    </div>
  </div>
  <input type="file" id="pick-files-input" multiple hidden>
  <input type="file" id="pick-folder-input" webkitdirectory hidden>
  <div id="upload-body"></div>
  <div class="upload-progress hidden" id="upload-bar"><div class="bar"></div></div>
</div>

<div class="card">
  <div class="card-head"><h3>Buscar archivos</h3></div>
  <p class="sub">Busca por nombre o ruta dentro de los workspaces registrados y ábrelos en el sistema operativo.</p>
  <div class="search-bar">{_files_ws_options(state)}<input id="files-search" placeholder="Término (ej. ndvi, graph, atlas)…"></div>
  <div class="scroll-y" id="files-results">
    <div class="empty">Escribe un término o elige un workspace para buscar.</div>
  </div>
</div>
"""
