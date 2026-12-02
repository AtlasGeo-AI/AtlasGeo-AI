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
  <h4>Tu usuario del Code Editor</h4>
  <p class="sub">Con él AtlasGeo lista todos tus repositorios y lo que contienen. Las tools reutilizables de AtlasGeo-AI
     van en tu repositorio llamado <code>AtlasGeo-AI</code> (créalo una vez en el Code Editor: <em>Scripts › NEW ›
     Repository</em>); tus análisis, en tus otros repositorios, en la carpeta que elijas. Nunca sobrescribe.</p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    <input id="gee-repo" placeholder="users/usuario" style="flex:1;min-width:240px">
    <button class="btn" id="gee-repo-save">Guardar usuario</button>
  </div>
  <div id="gee-repo-status" class="sub" style="margin-top:6px"></div>
  <h4>Repositorios compartidos contigo</h4>
  <p class="sub">Google no deja listar los repositorios que otros te compartieron: registra aquí la ruta exacta de cada
     uno (la que ves en el Code Editor bajo <em>Reader</em> o <em>Writer</em>, o su enlace <code>accept_repo</code>) con
     el mismo modo que te dieron. AtlasGeo los rastrea y usa sus scripts y tools; solo guarda en los de escritura.</p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
    <input id="gee-shared-repo" placeholder="users/colega/repositorio" style="flex:1;min-width:240px">
    <select id="gee-shared-mode"><option value="read">Lectura</option><option value="write">Escritura</option></select>
    <button class="btn" id="gee-shared-add">Registrar</button>
  </div>
  <div id="gee-shared-list" class="sub" style="margin-top:6px"></div>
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
.gee-activebox{display:flex;align-items:center;justify-content:space-between;gap:6px;min-height:26px;padding:2px 8px;
  border:1px solid var(--line,#30363d);border-radius:6px;overflow:hidden}
.gee-activebox b{overflow:hidden;font-size:12px;min-width:0}
.gee-act-row{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gee-mapwrap{position:relative}
.gee-mappanel{position:absolute;top:10px;right:10px;z-index:900;display:flex;flex-direction:column;align-items:flex-end;
  gap:6px;pointer-events:none}
.gee-mappanel>*{pointer-events:auto}
.gee-north{width:30px;height:42px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.5))}
.gee-north text{font:700 12px system-ui,sans-serif;fill:#fff;stroke:#000;stroke-width:.6px;paint-order:stroke}
.gee-north .dk{fill:#1f2328}.gee-north .lt{fill:#fff;stroke:#1f2328;stroke-width:1}
.gee-mpbox{width:210px;display:flex;flex-direction:column;gap:5px;padding:8px;border-radius:8px;
  background:var(--card,rgba(13,17,23,.88));border:1px solid var(--line,#30363d);box-shadow:0 2px 10px rgba(0,0,0,.35);
  backdrop-filter:blur(4px)}
.gee-mpbox label{display:flex;flex-direction:column;gap:2px;font-size:11px;opacity:.85}
.gee-mpbox select,.gee-mpbox input{width:100%;font-size:12px;padding:3px 6px;min-height:0}
.gee-mpbox .btn.sm{font-size:11px;padding:3px 6px}
.ml-panel{width:250px;max-height:50vh;overflow:auto;gap:4px}
.ml-inspect,.ml-inspect .leaflet-interactive{cursor:crosshair!important}
.ml-inspector{font-size:12px;line-height:1.45}.ml-inspector>div{margin-top:6px}
#gee-inspect.on{outline:2px solid var(--accent,#58a6ff)}
.ml-pixel,.ml-pixel img{image-rendering:pixelated;image-rendering:crisp-edges}
.ml-row{border-bottom:1px solid var(--line,#30363d);padding-bottom:3px}
.ml-row:last-child{border-bottom:0}
.ml-head{display:flex;align-items:center;gap:2px;font-size:11px}
.ml-head input[type=checkbox]{width:auto;margin:0 3px 0 0}
.ml-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ml-b{border:0;background:none;color:inherit;cursor:pointer;font-size:11px;padding:1px 3px;border-radius:4px;opacity:.8}
.ml-b:hover{background:var(--card-low,rgba(127,127,127,.2));opacity:1}
.ml-b:disabled{opacity:.25;cursor:default}
.ml-b.on{color:var(--accent,#58a6ff)}
.ml-style{display:flex;flex-direction:column;gap:4px;padding:4px 2px 2px 18px}
.ml-style label{display:flex;flex-direction:row;align-items:center;justify-content:space-between;gap:6px;font-size:11px}
.ml-style label>input,.ml-style label>select{width:120px;font-size:11px;padding:1px 4px;min-height:0}
.ml-style input[type=color]{height:20px;padding:0 2px}
.ml-style input[type=range]{padding:0}
.ml-bands{display:flex;align-items:center;gap:4px;font-size:11px}
.ml-bands select{width:auto;font-size:11px;padding:1px 2px;min-height:0}
.ml-ramp{height:8px;border-radius:3px}
.ml-minmax{display:flex;gap:4px}
.ml-minmax input{width:50%;font-size:11px;padding:1px 4px;min-height:0}
.ml-minmax span{font-size:11px}
.ml-acts{display:flex;gap:4px;justify-content:flex-end}
.ml-acts .btn.sm{font-size:10px;padding:2px 6px}
.ml-legend{display:flex;flex-direction:column;gap:1px;font-size:10px;max-height:120px;overflow:auto}
.ml-legend span{display:flex;align-items:center;gap:4px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.ml-legend i{width:10px;height:10px;border-radius:2px;flex-shrink:0}
.gee-mpbtns{display:flex;gap:4px}
.gee-mpbtns .btn.sm{font-size:11px;padding:3px 8px;background:var(--card,rgba(13,17,23,.88));box-shadow:0 1px 6px rgba(0,0,0,.35)}
.gee-mpbtns .btn.on{border-color:var(--accent,#58a6ff);color:var(--accent,#58a6ff)}
#gee-mp-sum{display:inline-block;max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:bottom}
.gee-mptitle{font-size:12px}
.gee-mpnote{font-size:10px;opacity:.7}
.gee-mpacts{display:flex;gap:4px;justify-content:flex-end}
.gee-item{display:flex;align-items:center;gap:8px;padding:4px 8px;border-radius:8px;cursor:pointer;font-size:13px}
.gee-item:hover{background:var(--card-low,rgba(127,127,127,.12))}
.gee-item.sel{background:var(--accent,#58a6ff);color:#fff}
.gee-item.dim{cursor:default;opacity:.6}
.gee-item .ic{width:16px;text-align:center;opacity:.8}
.gee-repo>summary{padding:3px 8px;border-radius:8px;font-size:13px;font-weight:600}
.gee-repo>summary:hover{background:var(--card-low,rgba(127,127,127,.12))}
.gee-repo>summary .sub{margin:0;font-weight:400}
details.fold.gee-repo[open]>summary{margin-bottom:0}
.gee-dir>summary{font-weight:500}
.gee-item .ic.tag{width:auto;min-width:30px;flex-shrink:0;font-size:9px;font-weight:700;padding:1px 4px;border-radius:4px;
  border:1px solid var(--line,rgba(127,127,127,.35));opacity:.75}
.gee-repo>.gee-dir,.gee-repo>.gee-item,.gee-repo>.empty{margin-left:10px}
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
.ce{display:flex;position:relative;overflow:hidden;padding:0;border:1px solid var(--line);border-radius:4px;
  background:var(--card)}
.ce-gutter{margin:0;padding:8px 8px 8px 6px;min-width:2.6em;text-align:right;color:var(--muted,#8b949e);
  user-select:none;overflow:hidden;border-right:1px solid var(--line);background:rgba(127,127,127,.06);font:inherit}
.ce-body{position:relative;flex:1;min-width:0}
.ce-hl,.ce-input{position:absolute;inset:0;margin:0;padding:8px 10px;border:0;border-radius:0;box-sizing:border-box;
  font:inherit;tab-size:2;white-space:pre;letter-spacing:normal;width:100%;height:100%}
.ce-hl{overflow:hidden;pointer-events:none;color:var(--ink)}
.ce-input{overflow:auto;resize:none;outline:none;background:transparent;color:transparent;caret-color:var(--ink)}
.ce-input::selection{background:rgba(88,166,255,.3)}
.ce-keyword{color:#708;font-weight:600}.ce-string{color:#a11}.ce-number{color:#164}
.ce-comment{color:#a50;font-style:italic}.ce-builtin{color:#05a}
:root[data-theme="dark"] .ce-keyword{color:#c586c0}:root[data-theme="dark"] .ce-string{color:#ce9178}
:root[data-theme="dark"] .ce-number{color:#b5cea8}:root[data-theme="dark"] .ce-comment{color:#6a9955}
:root[data-theme="dark"] .ce-builtin{color:#4fc1ff}
.gee-runout{margin:0;flex:1;min-height:0;overflow:auto;font:11px/1.4 ui-monospace,Consolas,monospace;
  background:var(--bg2,rgba(127,127,127,.08));border-radius:6px;padding:6px 8px;white-space:pre-wrap}
#gee-map{height:640px;border-radius:0}
.gee-ide3{display:grid;grid-template-columns:minmax(270px,320px) minmax(0,1fr) minmax(250px,320px);gap:12px;
  align-items:stretch;margin:0 -16px}
.gee-ide3>.card{margin:0;min-width:0}
.gee-c3 .gee-tabs .btn{padding-left:9px;padding-right:9px}
.gee-c3{height:450px;overflow:auto;display:flex;flex-direction:column}
.gee-map-card{grid-column:1/-1;padding:0;overflow:hidden}
.gee-mapinfo{padding:8px 12px}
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
    <div>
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
    <input id="gee-script-name" placeholder="repo/carpeta/nombre">
  </div>
  <div class="gee-actions">
    <button class="btn sm primary" id="gee-run" title="Corre el código sobre el área activa del workspace del visor y muestra cada resultado de EXPORT en el mapa (vista previa temporal: no se descarga nada)">▶ Run</button>
    <button class="btn sm" id="gee-script-save" title="Guarda el script en tu repositorio del Code Editor (repo/carpeta/nombre); si ya existe lo reemplaza, como Save en GEE. Atajo: Ctrl+S">Guardar</button>
    <button class="btn sm" id="gee-run-export" title="Corre el código y descarga lo que deja en EXPORT a outputs/gee del workspace (si no cabe, a tu Google Drive)">⬇ Exportar</button>
    <button class="btn sm" id="gee-copy">Copiar</button>
    <span class="sp"></span>
    <button class="btn sm" id="gee-script-clear" title="Vacía el editor">Limpiar</button>
  </div>
  <textarea id="gee-code-pre" class="gee-editor" spellcheck="false"
    placeholder="Abre un script de tu Code Editor o una receta. Estándar: var aoi = AOI; PARAMS (fechas, nubes...) y EXPORT."></textarea>
</div>

<div class="card gee-c3" style="margin-top:0">
  <div class="gee-path" style="margin-bottom:8px">
    <div class="gee-tabs" style="flex:1">
      <button class="btn sm" data-gee-xtab="console" title="Lo que imprime el script al pulsar Run en el editor">Consola</button>
      <button class="btn sm" data-gee-xtab="tasks">Tareas</button>
      <button class="btn sm" data-gee-xtab="drive">Drive</button>
    </div>
    <button class="btn sm" id="gee-exports-refresh" title="Actualizar">↻</button>
  </div>
  <div id="gee-exports"><div class="empty">Cargando…</div></div>
  <pre id="gee-run-out" class="gee-runout" hidden>Pulsa ▶ Run en el editor: aquí sale lo que imprime el script.</pre>
</div>

<div class="card gee-map-card" style="margin-top:0">
  <div class="gee-mapwrap">
    <div id="gee-map"></div>
    <div class="gee-mappanel">
      <svg class="gee-north" viewBox="0 0 40 56" aria-label="Norte"><text x="20" y="13" text-anchor="middle">N</text>
        <path d="M20 17 L29 50 L20 43 Z" class="dk"/><path d="M20 17 L11 50 L20 43 Z" class="lt"/></svg>
      <div class="gee-mpbtns">
        <button class="btn sm" id="gee-mp-toggle" title="Workspace, área y asset activo">⚙ <span id="gee-mp-sum">Workspace</span></button>
        <button class="btn sm" id="gee-db-open" title="Agregar una capa de un workspace (vector o raster) o de una base de datos">＋ Capa</button>
        <button class="btn sm" id="gee-inspect" title="Inspector: clic en el mapa para ver el valor de cada capa visible en ese punto">ⓘ</button>
      </div>
      <div class="gee-mpbox hidden" id="gee-mp-box">
        <label>Workspace *<select id="gee-ws-target"><option value="">Ninguno</option></select></label>
        <label>Área<input id="gee-aoi-name" value="aoi_dibujada"></label>
        <label>Activo (LLM)<span class="gee-activebox"><b id="gee-asset-active">ninguno</b>
          <button class="btn sm hidden" id="gee-asset-unuse" title="Quita lo activo: la capa, el asset y el área">✕</button></span></label>
        <input type="hidden" id="gee-asset">
      </div>
      <div class="gee-mpbox hidden" id="gee-db-pop">
        <b class="gee-mptitle">Agregar capa</b>
        <label>Origen<select id="gee-db-src"></select></label>
        <label>Capa<select id="gee-db-table"></select></label>
        <label id="gee-db-where-box">Filtro (opcional)<input id="gee-db-where" placeholder="campo = 'valor'"></label>
        <span class="gee-mpnote" id="gee-db-note"></span>
        <div class="gee-mpacts"><button class="btn sm ghost" id="gee-db-cancel">Cancelar</button>
          <button class="btn sm" id="gee-db-add">Agregar</button></div>
      </div>
      <div class="gee-mpbox ml-panel hidden" id="gee-layers"></div>
    </div>
  </div>
  <div class="gee-mapinfo sub"><span id="gee-asset-layer-info"></span>
    <div id="gee-region-info">Aún no hay área activa.</div></div>
</div>
</div>
"""
