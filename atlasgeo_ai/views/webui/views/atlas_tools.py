"""Vista "Tools AtlasGeo-AI" de la WebUI (grupo Sistema): una tarjeta por programa (QGIS, ArcGIS Pro, Metashape,
RustGIS) con una fila por tool (nombre, grupo, detalles en una ventana y quitar) e importar una tool desde un
.py en tres pasos: archivo, datos de prueba (archivo o capa de una base registrada) y probar y guardar. Datos
de /api/atlas-tools; la logica vive en initAtlasTools (static/js/app.js). Sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("atlastools", "Tools AtlasGeo-AI", "projects", "Tools AtlasGeo-AI",
      "Procesos reutilizables de cada programa", order=96)
def render(state: dict[str, Any]) -> str:
    return templates.render_template("views/atlas_tools.html", state=state)