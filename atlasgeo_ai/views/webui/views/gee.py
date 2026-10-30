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


@view("gee", "Google Earth Engine", "sensors", "Procesar en Google Earth Engine",
      "Dibuja tu area, deja tu asset activo y pidele el calculo al LLM; guarda y edita el codigo",
      order=46)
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
</style>

<div class="card"><h3>Conexión con Google Earth Engine</h3>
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
</div>

<div class="card" style="margin-top:14px"><h3>Exportaciones a Drive</h3>
  <p class="sub">Las exportaciones siguen corriendo en Google aunque el LLM ya haya terminado. Aquí ves su estado
     (se actualiza solo mientras haya alguna en curso). Al completarse, el archivo aparece en tu Google Drive.
     <button class="btn sm" id="gee-exports-refresh">Actualizar</button></p>
  <div id="gee-exports"><div class="empty">Cargando…</div></div>
</div>

<div class="card" style="margin-top:14px"><h3>Área de interés</h3>
  <p class="sub">Elige un workspace y dibuja un rectángulo o polígono (se guarda ahí), o elige un archivo de polígonos de tu workspace. Pídele el cálculo al LLM
     por texto (<i>«calcula el NDVI de mi área»</i>): AtlasGeo le entrega el área y el asset que dejes activos aquí.</p>
  <div class="gee-row" style="margin-bottom:8px">
    <div style="flex:2"><label class="sub">1. Workspace donde se guarda el área</label>
      <select id="gee-ws-target" style="width:100%"><option value="">— elige un workspace —</option></select></div>
    <div style="flex:2"><label class="sub">Nombre del área dibujada</label>
      <input id="gee-aoi-name" value="aoi_dibujada" style="width:100%"></div>
  </div>
  <div id="gee-draw-hint" class="sub hidden" style="margin-bottom:8px"></div>
  <div id="gee-map"></div>
  <div class="gee-row" style="margin-top:10px">
    <div style="flex:2"><label class="sub">Archivo del workspace (SHP, GPKG, KML, KMZ, GeoJSON)</label>
      <select id="gee-ws-files" style="width:100%"><option value="">— elige un archivo —</option></select></div>
    <div style="flex:2"><label class="sub">Asset propio de GEE (opcional)</label>
      <input id="gee-asset" placeholder="projects/mi-proyecto/assets/mi_imagen" style="width:100%"></div>
    <div style="flex:0"><button class="btn sm" id="gee-asset-save">Usar asset</button></div>
  </div>
  <div id="gee-ws-hint" class="sub hidden" style="margin-top:6px"></div>
  <div id="gee-region-info" class="sub" style="margin-top:8px">Aún no hay área activa.</div>
  <div style="margin-top:6px"><button class="btn sm hidden" id="gee-aoi-clear">Quitar área activa</button></div>
</div>

<div class="card" style="margin-top:14px"><h3>Mis assets de Earth Engine</h3>
  <p class="sub">Imágenes, colecciones y tablas de tu proyecto/cuenta de Google. «Usar» lo deja como asset activo
     para el LLM. Los scripts del Code Editor no se pueden leer desde aquí (Google no los expone por API):
     pega o sube el código abajo y queda en «Mis scripts».
     <button class="btn sm" id="gee-assets-refresh">Actualizar</button></p>
  <div id="gee-assets"><div class="empty">Cargando…</div></div>
</div>

<div class="card" style="margin-top:14px">
  <h3>Código</h3>
  <p class="sub">Aquí aparece el código que escribe el LLM (JS del Code Editor o Python con <code>earthengine-api</code>).
     Puedes editarlo, subir el tuyo, guardarlo o borrarlo; se guarda en tu perfil y se indexa en tu grafo.
     AtlasGeo no ejecuta este texto.</p>
  <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0">
    <label class="sub" title="Lenguaje en el que AtlasGeo conserva el código que genera el LLM">Guardar código en
      <select id="gee-lang"><option value="py">Python</option><option value="js">JavaScript</option>
        <option value="both">Ambos</option></select></label>
    <button class="btn sm" data-gee-tab="js">JavaScript</button>
    <button class="btn sm" data-gee-tab="py">Python</button>
    <input id="gee-script-name" placeholder="nombre del script" style="width:200px">
    <span style="flex:1"></span>
    <label class="btn sm" style="cursor:pointer">Subir<input type="file" id="gee-script-file" accept=".js,.py,.txt" class="hidden"></label>
    <button class="btn sm" id="gee-script-save">Guardar</button>
    <button class="btn sm" id="gee-script-delete">Eliminar</button>
    <button class="btn sm" id="gee-script-clear" title="Vacía el editor (no borra lo guardado en tu perfil)">Limpiar</button>
    <button class="btn sm" id="gee-copy">Copiar</button>
    <button class="btn sm" id="gee-save-code">Descargar</button>
  </div>
  <textarea id="gee-code-pre" class="gee-editor" spellcheck="false"
    placeholder="Aún no hay código. Pídele al LLM un análisis, o sube un script."></textarea>
  <p class="sub" id="gee-code-hint"></p>
</div>

<div class="card" style="margin-top:14px"><h3>Mis scripts</h3>
  <p class="sub">JS y Python guardados en <code>~/.atlasgeo/generated_scripts/gee</code>.
     <button class="btn sm" id="gee-scripts-refresh">Actualizar</button></p>
  <div id="gee-scripts"><div class="empty">Cargando…</div></div>
</div>
"""
