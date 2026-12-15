"""Vista "Tools AtlasGeo-AI" de la WebUI (grupo Sistema): una tarjeta por programa (QGIS, ArcGIS Pro, Metashape,
RustGIS) con una fila por tool (nombre, grupo, detalles en una ventana y quitar) e importar una tool desde un
.py en tres pasos: archivo, datos de prueba (archivo o capa de una base registrada) y probar y guardar. Datos
de /api/atlas-tools; la logica vive en initAtlasTools (static/js/app.js). Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui.registry import view


@view("atlastools", "Tools AtlasGeo-AI", "projects", "Tools AtlasGeo-AI",
      "Procesos reutilizables de cada programa", order=96)
def render(state: dict[str, Any]) -> str:
    return """
<div class="at" id="atlastools-root">
  <header class="at-head">
    <div>
      <p>Procesos guardados con sus parametros para repetirlos sin volver a programarlos. Cada programa los muestra en
        su caja <b>AtlasGeo-AI</b> y Atlas los usa antes de escribir codigo nuevo.</p>
    </div>
    <div class="at-actions">
      <label class="at-search"><span class="material-symbols-outlined" aria-hidden="true">search</span>
        <input id="at-q" type="search" placeholder="Buscar tool o grupo" aria-label="Buscar tool o grupo"></label>
      <button class="icon-btn" id="at-refresh" title="Actualizar" aria-label="Actualizar">
        <span class="material-symbols-outlined">refresh</span></button>
      <button class="primary" id="at-import"><span class="material-symbols-outlined">upload_file</span>Importar tool</button>
    </div>
  </header>
  <div class="at-grid" id="at-grid"><div class="at-skel"></div><div class="at-skel"></div></div>
</div>
"""
