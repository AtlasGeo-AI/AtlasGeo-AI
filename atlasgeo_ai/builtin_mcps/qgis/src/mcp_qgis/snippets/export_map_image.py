# ==============================================================================
# SCRIPT_ID: qgis_snippet_export_map_image
# DESCRIPTION: Guarda en PNG lo que se ve ahora en el lienzo de QGIS.
# INPUTS: {"path": "str ruta .png de salida"}
# OUTPUTS: {"_result": "dict status/path/exists"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del proyecto
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
import os

P: dict  # noqa: F842 - inyectado por el servidor
p = P["path"]
os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
canvas.saveAsImage(p)  # noqa: F821 - canvas lo da el plugin
_result = {"status": "ok", "path": p, "exists": os.path.isfile(p)}
