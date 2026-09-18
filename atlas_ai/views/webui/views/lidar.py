# ==============================================================================
# SCRIPT_ID: views_webui_lidar
# DESCRIPTION: Vista LiDAR de la WebUI: permite elegir un archivo .las/.laz ya
#   presente en un workspace (o cualquier ruta accesible) y correr las
#   operaciones del servidor MCP de LiDAR (info, clasificar suelo, filtrar
#   puntos, densidad, generar DEM) como Jobs deterministas (sin LLM). La
#   lógica core vive en atlas_ai/builtin_mcps/lidar/server.py (funciones
#   planas _xxx_impl) y se ejecuta vía atlas_ai/tools/console.py (h_lidar_*),
#   nunca a través del protocolo MCP (la WebUI y el gateway son procesos
#   separados, ver obsidian/AtlasAI/Memoria/errores_frecuentes.md).
# INPUTS: {"state": "dict"}
# OUTPUTS: {"str": "html del fragmento"}
# DEPENDENCIES: [views.webui.helpers, registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlas_ai.tools.lidar_files import list_lidar_files
from atlas_ai.views.webui.helpers import empty, esc
from atlas_ai.views.webui.registry import view


def _human(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(n // 1024, 1)} KB"


def _files_table() -> str:
    files = list_lidar_files()
    if not files:
        return empty("Aún no hay nubes de puntos en tus workspaces. Sube un .las/.laz aquí abajo.")
    rows = "".join(
        f"<tr><td>{esc(f['name'])}</td><td>{esc(f['workspace'])}</td><td>{_human(f['size'])}</td>"
        f"<td><button type='button' class='btn' data-lidar-use='{esc(f['path'])}'>Usar</button></td></tr>"
        for f in files
    )
    return (
        "<table><thead><tr><th>Archivo</th><th>Workspace</th><th>Tamaño</th><th></th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _upload_box(state: dict[str, Any]) -> str:
    ws = state.get("workspaces") or []
    if not ws:
        return "<p class='sub'>Crea o mapea un workspace en la pestaña Workspaces para poder subir archivos.</p>"
    active = state.get("active_workspace") or ""
    opts = "".join(
        f"<option value='{esc(w['name'])}'{' selected' if w['name'] == active else ''}>{esc(w['name'])}</option>"
        for w in ws
    )
    return (
        "<div style='display:flex;gap:10px;align-items:center;margin-top:10px'>"
        f"<select id='drop-workspace'>{opts}</select>"
        "<button type='button' class='ghost' id='lidar-upload-btn'>Subir LAS/LAZ…</button>"
        "<input type='file' id='lidar-upload-input' accept='.las,.laz' multiple hidden></div>"
        "<div id='upload-body' style='margin-top:8px'></div>"
        "<div class='upload-progress hidden' id='upload-bar'><div class='bar'></div></div>"
    )


@view("lidar", "LiDAR", "sensors", "LiDAR",
      "Nubes de puntos LAS/LAZ", order=47)
def render(state: dict[str, Any]) -> str:
    return f"""
<div class="card">
  <h3>Nubes de puntos de tus workspaces</h3>
  <p class="sub">Los .las/.laz que subas quedan dentro del workspace elegido y catalogados. Pulsa <b>Usar</b> para trabajar con uno: se rellena la ruta en todas las operaciones y se genera la previsualización. Los productos (suelo, DEM, CHM, recortes) se guardan junto al original y el catálogo se actualiza solo.</p>
  {_files_table()}
  {_upload_box(state)}
</div>

<div class="card">
  <h3>Archivo LAS/LAZ</h3>
  <p class="sub">Elige un archivo <code>.las</code>/<code>.laz</code> ya subido a un workspace
     (pestaña <b>Archivos</b> o <b>Workspaces</b>) o escribe su ruta absoluta. La ruta se
     reutiliza en todas las operaciones de abajo. Por seguridad, el archivo debe estar
     dentro de un workspace registrado.</p>
  <div style="display:flex;gap:10px;align-items:center">
    <input id="lidar-path" class="sync-path" placeholder="ruta a un archivo .las/.laz" style="flex:1">
    <button type="button" class="ghost" data-pick-file="#lidar-path"
            data-pick-label="Elegir archivo LAS/LAZ"
            data-pick-filter="Nubes de puntos LAS/LAZ|*.las;*.laz|Todos los archivos|*.*">
      Elegir archivo…
    </button>
  </div>
</div>

<div class="card" id="lidar-preview-card">
  <h3>Previsualización de clasificación</h3>
  <p class="sub">Vista 2D (X/Y normalizado) de una muestra aleatoria de la nube (máx. 30 000 puntos),
     coloreada por clase ASPRS. Se genera automáticamente al elegir un archivo arriba. Marca/desmarca
     clases para verlas resaltadas y usa <b>Aplicar filtro</b> para conservar solo las clases marcadas
     (sin escribir números de clasificación a mano).</p>
  <canvas id="lidar-preview-canvas" class="lidar-canvas" width="640" height="420" hidden></canvas>
  <div id="lidar-preview-empty" class="empty">Elige un archivo .las/.laz arriba para ver la previsualización.</div>
  <div id="lidar-class-checks" class="lidar-class-checks"></div>
  <div style="display:flex;gap:10px;align-items:center;margin-top:10px">
    <input id="lidar-filter-output" placeholder="ruta de salida del filtro (opcional, por defecto *_filtered.las)" style="flex:1">
    <button type="button" id="lidar-apply-checks" class="primary" disabled>Aplicar filtro (clases marcadas)</button>
  </div>
</div>

<div class="grid">
  <div class="card"><h3>Inspeccionar (las_info)</h3>
    <p class="sub">Lee metadatos: número de puntos, histograma de clases ASPRS, bounding box
       y CRS/EPSG. Primer paso recomendado antes de cualquier otra operación.</p>
    <form data-kind="lidar-info">
      <input type="hidden" name="path" class="sync-path">
      <button class="primary wide">Inspeccionar archivo</button>
    </form>
  </div>

  <div class="card"><h3>Clasificar suelo (classify_ground)</h3>
    <p class="sub">Motor automático: usa PDAL (<code>filters.smrf</code>/<code>filters.pmf</code>, filtro
       real) si está instalado, o degrada a la heurística de grilla + umbral local de <code>laspy</code>
       (NO es SMRF/PMF). Para nubes grandes prefiere PDAL automáticamente si está disponible. Marca
       clase 2 (ground) y escribe un LAS nuevo.</p>
    <form data-kind="lidar-classify-ground">
      <input type="hidden" name="path" class="sync-path">
      <div class="half-grid">
        <select name="engine">
          <option value="auto">Motor: automático (recomendado)</option>
          <option value="pdal">Forzar PDAL (SMRF/PMF)</option>
          <option value="laspy">Forzar laspy (heurística)</option>
        </select>
        <select name="pdal_method">
          <option value="smrf">PDAL: filters.smrf</option>
          <option value="pmf">PDAL: filters.pmf</option>
        </select>
      </div>
      <div class="half-grid">
        <input name="cell_size" placeholder="tamaño de celda (m), def. 1.0">
        <input name="height_threshold" placeholder="umbral de altura (m), def. 0.5 (solo laspy)">
      </div>
      <input name="output_path" placeholder="ruta de salida (opcional, por defecto *_ground.las)">
      <button class="primary wide">Clasificar suelo</button>
    </form>
  </div>

  <div class="card"><h3>Filtrar puntos (filter_points)</h3>
    <p class="sub">Elimina puntos no deseados por clasificación, rango de elevación y/o outliers
       estadísticos (SOR aproximado por grilla). Nunca sobrescribe el archivo original. Para elegir
       clases de forma visual (recomendado) usa los checkboxes de <b>Previsualización de clasificación</b>
       arriba en vez de escribir números aquí.</p>
    <form data-kind="lidar-filter-points">
      <input type="hidden" name="path" class="sync-path">
      <div class="half-grid">
        <input name="keep_classifications" placeholder="conservar SOLO estas clases (ej. 2)">
        <input name="remove_classifications" placeholder="eliminar estas clases (ej. 7,18)">
      </div>
      <div class="half-grid">
        <input name="min_z" placeholder="Z mínimo (opcional)">
        <input name="max_z" placeholder="Z máximo (opcional)">
      </div>
      <label style="display:flex;align-items:center;gap:8px;margin:8px 0;font-size:13px">
        <input type="checkbox" name="statistical_outlier_removal" value="1" style="width:auto">
        <span>Filtro de outliers estadístico (SOR)</span>
      </label>
      <div class="half-grid">
        <input name="sor_k" placeholder="k vecinos, def. 8">
        <input name="sor_std_ratio" placeholder="std_ratio, def. 2.0">
      </div>
      <input name="output_path" placeholder="ruta de salida (opcional, por defecto *_filtered.las)">
      <button class="primary wide">Filtrar puntos</button>
    </form>
  </div>

  <div class="card"><h3>Densidad de puntos (point_density)</h3>
    <p class="sub">Calcula puntos/m² en una grilla: útil para detectar huecos de cobertura antes
       de clasificar el suelo o generar un DEM.</p>
    <form data-kind="lidar-point-density">
      <input type="hidden" name="path" class="sync-path">
      <input name="cell_size" placeholder="tamaño de celda (m), def. 1.0">
      <button class="primary wide">Calcular densidad</button>
    </form>
  </div>

  <div class="card"><h3>Generar DEM (generate_dem)</h3>
    <p class="sub">Genera un GeoTIFF (DTM/DSM) por interpolación simple de grilla (binning).
       Requiere <code>rasterio</code>. DTM usa solo puntos clase 2 (suelo, corre
       <b>Clasificar suelo</b> antes); DSM usa todos los puntos.</p>
    <form data-kind="lidar-generate-dem">
      <input type="hidden" name="path" class="sync-path">
      <div class="half-grid">
        <select name="surface">
          <option value="dtm">DTM (suelo)</option>
          <option value="dsm">DSM (superficie)</option>
        </select>
        <input name="resolution" placeholder="resolución (m), def. 1.0">
      </div>
      <input name="output_path" placeholder="ruta de salida .tif (opcional)">
      <button class="primary wide">Generar DEM</button>
    </form>
  </div>

  <div class="card"><h3>Altura del dosel (CHM)</h3>
    <p class="sub">Modelo de altura del dosel = DSM - DTM sobre una grilla común, con % de cobertura
       vegetal. Requiere suelo clasificado (usa <b>Clasificar suelo</b> antes).</p>
    <form data-kind="lidar-chm">
      <input type="hidden" name="path" class="sync-path">
      <div class="half-grid">
        <input name="resolution" placeholder="resolución (m), def. 1.0">
        <input name="vegetation_threshold" placeholder="umbral vegetación (m), def. 2.0">
      </div>
      <input name="output_path" placeholder="ruta de salida .tif (opcional, por defecto *_chm.tif)">
      <button class="primary wide">Generar CHM</button>
    </form>
  </div>

  <div class="card"><h3>Recortar nube (clip_points)</h3>
    <p class="sub">Recorta por rectángulo en el CRS de la nube: <code>minx,miny,maxx,maxy</code>.
       Escribe un LAS nuevo junto al original (nunca lo sobrescribe).</p>
    <form data-kind="lidar-clip-points">
      <input type="hidden" name="path" class="sync-path">
      <input name="bbox" placeholder="minx,miny,maxx,maxy" required>
      <input name="output_path" placeholder="ruta de salida (opcional, por defecto *_clip.las)">
      <button class="primary wide">Recortar</button>
    </form>
  </div>
</div>
"""
