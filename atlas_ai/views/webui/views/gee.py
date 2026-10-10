# ==============================================================================
# SCRIPT_ID: views_webui_gee
# DESCRIPTION: Vista GEE de la WebUI: conectar con Google Earth Engine (la primera vez abre la
#   pagina de inicio de sesion de Google), elegir la region (rectangulo o poligonos del usuario),
#   ver el resultado en un mapa ANTES de descargar, ver/copiar/guardar el codigo y reutilizar
#   analisis guardados. Sin LLM.
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.views.webui.registry import view


@view("gee", "Google Earth Engine", "sensors", "Procesar en Google Earth Engine",
      "Calcula en la nube de Google, mira el resultado y descarga solo lo que apruebes", order=46)
def render(state: dict[str, Any]) -> str:
    return """
<div class="grid">
  <div class="card"><h3>1. Conexión</h3>
    <div id="gee-status" class="sub">Consultando estado…</div>
    <div style="margin:10px 0">
      <button class="btn" id="gee-login">Conectar con Google</button>
      <button class="btn sm" id="gee-relogin" title="Cambiar de cuenta">Cambiar de cuenta</button>
      <button class="btn sm" id="gee-logout">Cerrar sesión</button>
    </div>
    <p class="sub">La primera vez se abre la página de Google en tu navegador: elige tu cuenta y acepta los permisos.
       Atlas no ve tu contraseña; el token queda en tu equipo.</p>
    <label style="font-size:11px;color:var(--dim);text-transform:uppercase;letter-spacing:.5px">ID del proyecto de Google Cloud</label>
    <div style="display:flex;gap:8px;margin-top:6px">
      <input id="gee-project" placeholder="ej. mi-proyecto-gee" style="flex:1">
      <button class="btn" id="gee-save-project">Guardar y verificar</button>
    </div>
    <p class="sub">Es el <b>ID</b> (no el nombre) de un proyecto registrado para Earth Engine con uso no comercial.</p>
  </div>

  <div class="card"><h3>2. Procesar en GEE</h3>
    <div id="gee-guard" class="sub hidden"></div>
    <label class="sub">Región de trabajo</label>
    <div style="margin-bottom:6px">
      <label><input type="radio" name="gee-reg" value="bbox" checked> Rectángulo (lon/lat)</label>
      <label style="margin-left:14px"><input type="radio" name="gee-reg" value="file"> Mis polígonos (archivo)</label>
    </div>
    <div id="gee-reg-bbox">
      <input id="gee-bbox" placeholder="oeste, sur, este, norte  ej. -75.55, -10.62, -75.50, -10.57" style="width:100%">
    </div>
    <div id="gee-reg-file" class="hidden">
      <input type="file" id="gee-file" multiple accept=".shp,.dbf,.shx,.prj,.cpg,.geojson,.json,.gpkg,.kml,.zip">
      <div style="display:flex;gap:8px;margin-top:6px">
        <input id="gee-filter" placeholder="Filtro: texto que contenga el polígono (ej. Chontabamba)" style="flex:1">
        <button class="btn sm" id="gee-upload">Cargar</button>
      </div>
      <select id="gee-saved-regions" style="width:100%;margin-top:6px"><option value="">— o elige un archivo ya cargado —</option></select>
      <div id="gee-region-info" class="sub" style="margin-top:6px"></div>
    </div>

    <div style="display:flex;gap:8px;margin-top:10px">
      <div style="flex:1"><label class="sub">Qué calcular</label>
        <select id="gee-mode" style="width:100%">
          <option value="composite">Mosaico sin nubes / índice (GeoTIFF)</option>
          <option value="timeseries">Serie de tiempo (tabla)</option>
        </select></div>
      <div style="flex:1"><label class="sub">Sensor</label>
        <select id="gee-sensor" style="width:100%">
          <option value="sentinel2">Sentinel-2 (10 m)</option>
          <option value="landsat9">Landsat 9 (30 m)</option>
          <option value="landsat8">Landsat 8 (30 m)</option>
          <option value="modis-vi">MODIS índices (250 m)</option>
          <option value="sentinel1">Sentinel-1 radar (10 m)</option>
        </select></div>
    </div>
    <label class="sub">…o usa un asset tuyo de GEE (imagen o colección ya subida a tu cuenta)</label>
    <input id="gee-asset" placeholder="projects/mi-proyecto/assets/mi_imagen  (opcional)" style="width:100%">
    <div style="display:flex;gap:8px;margin-top:6px">
      <div style="flex:1"><label class="sub">Desde</label><input id="gee-d0" type="date" style="width:100%"></div>
      <div style="flex:1"><label class="sub">Hasta</label><input id="gee-d1" type="date" style="width:100%"></div>
    </div>
    <div style="display:flex;gap:8px">
      <div style="flex:1"><label class="sub">Índice</label>
        <select id="gee-index" style="width:100%">
          <option value="ndvi">NDVI</option><option value="ndwi">NDWI</option><option value="mndwi">MNDWI</option>
          <option value="ndmi">NDMI</option><option value="nbr">NBR</option><option value="savi">SAVI</option>
          <option value="evi">EVI</option><option value="">Bandas (azul, verde, rojo, NIR)</option>
        </select></div>
      <div style="flex:1"><label class="sub">Nubes máx. (%)</label><input id="gee-cloud" type="number" value="30" min="0" max="100" style="width:100%"></div>
      <div style="flex:1"><label class="sub">Escala (m, 0 = nativa)</label><input id="gee-scale" type="number" value="0" min="0" style="width:100%"></div>
    </div>
    <label style="display:block;margin-top:6px"><input type="checkbox" id="gee-drive"> Exportar a mi Google Drive (áreas grandes; la descarga directa admite ~32 MB)</label>
    <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn" id="gee-preview">Vista previa (sin descargar)</button>
      <button class="btn" id="gee-run">Descargar / procesar</button>
      <button class="btn sm" id="gee-code">Solo ver el código</button>
    </div>
  </div>
</div>

<div class="card" id="gee-out-card" style="margin-top:14px">
  <h3>Resultado</h3>
  <div id="gee-result"><p class="sub">Elige la región y pulsa «Vista previa»: verás el resultado sobre el mapa, sus estadísticas y el
     código, sin descargar nada.</p></div>
  <div id="gee-map" class="hidden" style="height:380px;border-radius:8px;margin-top:10px"></div>
  <div id="gee-code-box" class="hidden" style="margin-top:12px">
    <div style="display:flex;gap:8px;align-items:center">
      <button class="btn sm" data-gee-tab="js">JavaScript (Code Editor)</button>
      <button class="btn sm" data-gee-tab="py">Python</button>
      <span style="flex:1"></span>
      <button class="btn sm" id="gee-copy">Copiar</button>
      <button class="btn sm" id="gee-save-code">Guardar archivo</button>
    </div>
    <pre id="gee-code-pre" style="max-height:320px;overflow:auto;margin-top:8px;font-size:12px"></pre>
    <p class="sub" id="gee-code-hint"></p>
  </div>
  <div id="gee-llm-box" class="hidden" style="margin-top:12px">
    <label class="sub">Para continuar con el LLM (cópialo en tu cliente):</label>
    <textarea id="gee-llm" rows="3" style="width:100%" readonly></textarea>
  </div>
</div>

<div class="card" style="margin-top:14px"><h3>3. Mis análisis guardados</h3>
  <p class="sub">Cada vista previa o descarga se guarda como receta (parámetros, región y código) en
     <code>~/.atlasai/gee/recipes</code>: otro día la cargas y la repites sin programar de nuevo.</p>
  <div id="gee-recipes"><div class="empty">Cargando…</div></div>
</div>
"""
