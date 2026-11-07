# ==============================================================================
# SCRIPT_ID: views_webui_gee
# DESCRIPTION: Vista GEE de la WebUI: conectar con Google Earth Engine (la primera vez abre la
#   pagina de inicio de sesion de Google), elegir el area de interes dibujandola en un mapa o
#   eligiendo un archivo del workspace, asset propio y codigo JS/Python
#   editable (se guarda; no se ejecuta en AtlasGeo). El calculo lo pide el LLM por texto. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view


CONNECTION_CSS = """
<style>
#view .hidden{display:none !important}
.gee-conn{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.gee-steps{display:flex;gap:6px;flex:1;min-width:280px}
.gee-step{flex:1;display:flex;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--border,#30363d);
  border-radius:10px;font-size:12px;color:var(--dim)}
.gee-step b{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;
  background:var(--border,#30363d);color:var(--fg,#fff);font-size:11px}
.gee-step.done{color:var(--fg,inherit);border-color:var(--ok,#3fb950)}
.gee-step.done b{background:var(--ok,#3fb950);color:#fff}
.gee-step.now{border-color:var(--accent,#58a6ff);color:var(--fg,inherit)}
.gee-step.now b{background:var(--accent,#58a6ff);color:#fff}
#gee-config-card h4{margin:16px 0 6px;font-size:13px}
</style>
"""

# Cuenta de Google, proyecto, cliente JS y repositorio. Vive en la pestaña Sistema > Configuracion (antes era una
# ventana emergente de esta vista). Los IDs son los de siempre: initGee() los engancha donde esten.
CONNECTION_CARD = """
<div class="card" id="gee-config-card">
  <h4>Cuenta de Google y proyecto</h4>

  <div class="gee-conn">
    <div class="gee-steps" id="gee-steps">
      <div class="gee-step" data-step="login"><b>1</b>Cuenta de Google</div>
      <div class="gee-step" data-step="project"><b>2</b>Proyecto</div>
      <div class="gee-step" data-step="verified"><b>3</b>Verificado</div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn" id="gee-login">Conectar con Google</button>
      <button class="btn sm" id="gee-relogin" title="Cambiar de cuenta">Cambiar de cuenta</button>
      <button class="btn sm" id="gee-logout">Cerrar sesión</button>
    </div>
  </div>
  <div id="gee-status" class="sub" style="margin-top:8px">Consultando estado…</div>
  <div id="gee-project-row" style="margin-top:8px">
    <label class="sub">ID del proyecto de Google Cloud (el ID, no el nombre; registrado para Earth Engine, uso no comercial)</label>
    <div style="display:flex;gap:8px;margin-top:6px">
      <input id="gee-project" placeholder="ej. mi-proyecto-gee" style="flex:1">
      <button class="btn" id="gee-save-project">Guardar y verificar</button>
    </div>
  </div>
  <h4>Código JavaScript (opcional)</h4>
  <p class="sub">Para ejecutar JS del Code Editor hace falta Node.js y el paquete npm <code>@google/earthengine</code>
     (se descarga de internet, una sola vez). Python no lo necesita.</p>
  <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
    <button class="btn" id="gee-install-js">Instalar cliente JS</button>
    <span id="gee-js-status" class="sub">Consultando…</span>
  </div>
  <h4>Repositorio del Code Editor</h4>
  <p class="sub">Para subir y ver scripts JS en tu Code Editor. Pega el enlace <code>accept_repo</code> o
     <code>users/usuario/repo</code>. Lo que subes va a la carpeta <code>atlasgeo/</code> y nunca sobrescribe.</p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    <input id="gee-repo" placeholder="users/usuario/repositorio" style="flex:1;min-width:240px">
    <button class="btn" id="gee-repo-save">Guardar repositorio</button>
  </div>
  <div id="gee-repo-status" class="sub" style="margin-top:6px"></div>
</div>
"""


@view(
    "gee",
    "Google Earth Engine",
    "sensors",
    "Procesar en Google Earth Engine",
    "Dibuja tu area, deja tu asset activo y pidele el calculo al LLM; guarda y edita el codigo",
    order=46,
)
def render(state: dict[str, Any]) -> str:
    return """
<style>
#view .hidden{display:none !important}
.gee-conn{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.gee-steps{display:flex;gap:6px;flex:1;min-width:280px}
.gee-step{flex:1;display:flex;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--border,#30363d);
  border-radius:10px;font-size:12px;color:var(--dim)}
.gee-step b{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;
  background:var(--border,#30363d);color:var(--fg,#fff);font-size:11px}
.gee-step.done{color:var(--fg,inherit);border-color:var(--ok,#3fb950)}
.gee-step.done b{background:var(--ok,#3fb950);color:#fff}
.gee-step.now{border-color:var(--accent,#58a6ff);color:var(--fg,inherit)}
.gee-step.now b{background:var(--accent,#58a6ff);color:#fff}
#gee-map{height:560px;border-radius:8px}
.gee-editor{width:100%;min-height:260px;max-height:460px;font:12px/1.5 ui-monospace,Consolas,monospace;
  tab-size:2;white-space:pre;resize:vertical}
.gee-row{display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end}
.gee-row>div{flex:1;min-width:110px}

.gee-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.gee-bar-t{font-size:14px}
.gee-tabrow{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-right:-16px}
.gee-tabrow .gee-bar{margin-left:auto}
.gee-tabs{display:flex;gap:4px;flex:0 0 auto;flex-wrap:wrap}
.gee-tabs .btn{border-radius:8px 8px 0 0}
.gee-tabs .btn.on{border-color:var(--accent,#58a6ff);color:var(--accent,#58a6ff);font-weight:700}
.gee-path{display:flex;align-items:center;gap:8px;margin-bottom:4px}
.gee-path code{flex:1;font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gee-list{max-height:290px;overflow:auto}
.gee-more{width:100%;margin-top:6px}
.gee-activebox{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:38px;padding:4px 10px;
  border:1px solid var(--line,#30363d);border-radius:8px;overflow:hidden}
.gee-activebox b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.gee-item{display:flex;align-items:center;gap:8px;padding:4px 8px;border-radius:8px;cursor:pointer;font-size:13px}
.gee-item:hover{background:var(--card-low,rgba(127,127,127,.12))}
.gee-item.sel{background:var(--accent,#58a6ff);color:#fff}
.gee-item.dim{cursor:default;opacity:.6}
.gee-item .ic{width:16px;text-align:center;opacity:.8}
.gee-item .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gee-item .sub{font-size:11px}
.gee-item .x{visibility:hidden;border:0;background:none;color:inherit;cursor:pointer}
.gee-item:hover .x{visibility:visible}
.gee-pop{position:fixed;inset:0;z-index:60;display:grid;place-items:start center;padding:8vh 12px 12px;
  background:rgba(6,14,32,.6);backdrop-filter:blur(4px);overflow-y:auto}
.gee-pop>.card{width:min(680px,100%);margin:0}
.gee-pop h4{margin:16px 0 6px;font-size:13px}
.gee-ide{display:grid;grid-template-columns:minmax(260px,340px) 1fr;gap:14px;align-items:start}
@media(max-width:900px){.gee-ide{grid-template-columns:1fr}}
.gee-edhead{display:flex;gap:10px;align-items:center;margin-bottom:8px}
.gee-edhead h3{margin:0}
.gee-edhead input{flex:1;min-width:120px}
.gee-actions{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}
.gee-actions .sp{flex:1}
.gee-edfoot{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-top:6px}
.gee-edfoot select{font-size:12px;padding:2px 6px;display:inline-block;width:auto;margin-left:6px}
#gee-map{height:640px}
.gee-ide3{display:grid;grid-template-columns:minmax(270px,320px) minmax(0,1fr) minmax(250px,320px);gap:12px;
  align-items:stretch;margin:0 -16px}
.gee-ide3>.card{margin:0;min-width:0}
.gee-c3 .gee-tabs .btn{padding-left:9px;padding-right:9px}
.gee-c3{height:450px;overflow:auto;display:flex;flex-direction:column}
.gee-map-card{grid-column:1/-1}
.gee-editor{flex:1;min-height:150px;max-height:none;resize:none}
#gee-exports{flex:1;overflow:auto;font-size:12px}
@media(max-width:1200px){.gee-ide3{grid-template-columns:minmax(240px,300px) minmax(0,1fr)}.gee-c3:nth-child(3){grid-column:1/-1;height:auto;max-height:300px}}
@media(max-width:800px){.gee-ide3{grid-template-columns:1fr;margin:0}.gee-c3{height:auto;max-height:520px}}
</style>

<div class="gee-bar" id="gee-bar">
  <b class="gee-bar-t">Google Earth Engine</b>
  <span class="badge off" id="gee-pill">Sin conexión</span>
  <button class="btn sm" data-goto="config" title="Cuenta de Google, proyecto y repositorio">⚙ Configuración</button>
</div>


<div class="gee-ide3">
<div class="card gee-c3" style="margin-top:0">
  <div class="gee-tabs" style="margin-bottom:6px">
    <button class="btn sm" data-gee-left="scripts">Scripts</button>
    <button class="btn sm" data-gee-left="assets">Assets</button>
  </div>

  <div id="gee-left-assets">
    <div class="gee-tabs" style="margin-bottom:6px">
      <button class="btn sm" data-gee-side="ee">Earth Engine</button>
      <button class="btn sm" data-gee-side="local">Assets locales</button>
      <button class="btn sm" data-gee-side="upload">Subir</button>
    </div>
  <div id="gee-side-ee">
    <div class="gee-path"><code id="gee-assets-root" title="Ruta de tus assets">—</code>
      <button class="btn sm" id="gee-assets-refresh" title="Actualizar">↻</button></div>
    <input id="gee-ee-q" type="search" placeholder="Buscar asset…" style="width:100%;margin-bottom:4px">
    <div id="gee-assets" class="gee-list"><div class="empty">Cargando…</div></div>
  </div>
  <div id="gee-side-local" class="hidden">
    <div id="gee-ws-hint" class="sub hidden" style="margin-bottom:6px"></div>
    <select id="gee-local-ws" title="Workspace" style="width:100%;margin-bottom:4px"><option value="">Todos los workspaces</option></select>
    <input id="gee-local-q" type="search" placeholder="Buscar asset local…" style="width:100%;margin-bottom:4px">
    <div id="gee-ws-list" class="gee-list"><div class="empty">Cargando…</div></div>
  </div>
  <div id="gee-side-upload" class="hidden">
    <p class="sub" style="margin-top:0">Vectores: <code>.geojson</code> (tal cual), <code>.shp</code> (elige también su
       <code>.dbf</code>, <code>.shx</code> y <code>.prj</code>), <code>.gpkg</code>, <code>.kml</code>, <code>.csv</code> (lon/lat).
       Raster: <code>.tif</code> (necesita un bucket de Cloud Storage). Nunca sobrescribe un asset.</p>
    <div style="display:flex;flex-direction:column;gap:8px">
      <div class="dropzone" id="gee-asset-drop" style="padding:22px 14px">
        <span class="material-symbols-outlined drop-ico">upload_file</span>
        <div class="big">Arrastra tus archivos aquí</div>
        <small>o haz clic para buscarlos (varios a la vez)</small>
      </div>
      <input type="file" id="gee-asset-files" multiple hidden
             accept=".geojson,.json,.shp,.dbf,.shx,.prj,.cpg,.gpkg,.kml,.csv,.tif,.tiff">
      <div id="gee-asset-picked" class="sub"></div>
      <input id="gee-asset-name" placeholder="nombre del asset (opcional)">
      <input id="gee-asset-bucket" placeholder="bucket (solo .tif)">
      <div><button class="btn" id="gee-asset-send">Subir a Earth Engine</button></div>
    </div>
    <div id="gee-asset-msg" class="sub" style="margin-top:6px"></div>
  </div>
  </div>

  <div id="gee-left-scripts" class="hidden">
    <div class="gee-tabs" style="margin-bottom:6px">
      <button class="btn sm" data-gee-sside="local">Locales</button>
      <button class="btn sm" data-gee-sside="gee">GEE</button>
    </div>
    <div id="gee-sside-local">
      <div class="gee-path"><code>Tu perfil (JS y Python)</code>
        <button class="btn sm" id="gee-scripts-refresh" title="Actualizar">↻</button></div>
      <div id="gee-scripts" class="gee-list"><div class="empty">Cargando…</div></div>
    </div>
    <div id="gee-sside-gee" class="hidden">
      <div class="gee-path"><code id="gee-repo-name">Code Editor de Google</code>
        <button class="btn sm" id="gee-repo-refresh" title="Actualizar">↻</button></div>
      <div id="gee-repo-list" class="gee-list"><div class="empty">Configura tu repositorio en ⚙ Conexión.</div></div>
    </div>
  </div>
</div>

<div class="card gee-c3" style="margin-top:0">
  <div class="gee-edhead">
    <h3>Editor</h3>
    <div class="gee-tabs" style="flex:0 0 auto">
      <button class="btn sm" data-gee-tab="js">JavaScript</button>
      <button class="btn sm" data-gee-tab="py">Python</button>
    </div>
    <input id="gee-script-name" placeholder="nombre del script">
  </div>
  <div class="gee-actions">
    <button class="btn sm" id="gee-script-save">Guardar</button>
    <button class="btn sm" id="gee-script-push" title="Sube este JS a tu repositorio del Code Editor de Google">Subir al Code Editor</button>
    <button class="btn sm" id="gee-copy">Copiar</button>
    <span class="sp"></span>
    <button class="btn sm" id="gee-script-clear" title="Vacía el editor (no borra lo guardado en tu perfil)">Limpiar</button>
  </div>
  <textarea id="gee-code-pre" class="gee-editor" spellcheck="false"
    placeholder="Aún no hay código. Pídele al LLM un análisis, o abre un script."></textarea>
  <div class="gee-edfoot">
    <span class="sub" id="gee-code-hint"></span>
  </div>
</div>

<div class="card gee-c3" style="margin-top:0">
  <div class="gee-path" style="margin-bottom:8px">
    <div class="gee-tabs" style="flex:1">
      <button class="btn sm" data-gee-xtab="tasks">Tareas</button>
      <button class="btn sm" data-gee-xtab="drive">Drive</button>
    </div>
    <button class="btn sm" id="gee-exports-refresh" title="Actualizar">↻</button>
  </div>
  <div id="gee-exports"><div class="empty">Cargando…</div></div>
</div>

<div class="card gee-map-card" style="margin-top:0"><h3>Mapa</h3>
  <div class="gee-row" style="margin-bottom:8px">
    <div style="flex:2"><label class="sub">1. Workspace *</label>
      <select id="gee-ws-target" style="width:100%"><option value="">— elige —</option></select></div>
    <div style="flex:2"><label class="sub">Nombre del área</label>
      <input id="gee-aoi-name" value="aoi_dibujada" style="width:100%"></div>
    <div style="flex:2"><label class="sub">Asset activo (LLM)</label>
      <div class="gee-activebox"><b id="gee-asset-active">ninguno</b>
        <button class="btn sm hidden" id="gee-asset-unuse" title="Quita lo activo: la capa, el asset y el área">✕ Quitar</button></div>
      <input type="hidden" id="gee-asset"></div>
  </div>
  <div id="gee-draw-hint" class="sub hidden" style="margin-bottom:8px"></div>
    <div id="gee-map"></div>
  <div class="sub" style="margin-top:8px"><span id="gee-asset-layer-info"></span></div>
  <div id="gee-region-info" class="sub" style="margin-top:4px">Aún no hay área activa.</div>
</div>
</div>
"""
