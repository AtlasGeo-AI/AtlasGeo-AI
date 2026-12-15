"""Vista GEE de la WebUI: conectar con Google Earth Engine (la primera vez abre la pagina de inicio de sesion de
Google), elegir el area de interes dibujandola en un mapa o eligiendo un archivo del workspace, asset propio y
codigo JavaScript editable (se guarda; no se ejecuta en AtlasGeo). El calculo lo pide el LLM por texto. Sin
LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view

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
  <h4>Cliente JavaScript</h4>
  <p class="sub">El código de Earth Engine se escribe en JavaScript, como en el Code Editor. Para ejecutarlo hace falta
     Node.js y el paquete npm <code>@google/earthengine</code> (se descarga de internet, una sola vez).</p>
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
    <input id="gee-script-name" placeholder="repo/carpeta/nombre">
  </div>
  <div class="gee-actions">
    <button class="btn sm primary" id="gee-run" title="Corre el código sobre el área activa del workspace del visor y muestra cada resultado de EXPORT en el mapa (vista previa temporal: no se descarga nada)">▶ Run</button>
    <button class="btn sm" id="gee-script-save" title="Guarda el script en tu repositorio del Code Editor (repo/carpeta/nombre); si ya existe lo reemplaza, como Save en GEE. Atajo: Ctrl+S">Guardar</button>
    <button class="btn sm" id="gee-run-export" title="Corre el código y descarga lo que deja en EXPORT a outputs/gee del workspace (si no cabe, a tu Google Drive)">⬇ Descargar</button>
    <button class="btn sm" id="gee-run-drive" title="Corre el código y exporta lo que deja en EXPORT a tu Google Drive, en Mi unidad/AtlasGeo-AI/GEE/&lt;nombre&gt;/ (tarea de Google: se ve en Exportaciones)">☁ Exportar</button>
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
