"""Guarda en PNG lo que se ve ahora en el lienzo de QGIS. Parametros (P): {"path": "str ruta .png de salida"}.
Resultado: {"_result": "dict status/path/exists"}."""

# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
import os

P: dict  # inyectado por el servidor
p = P["path"]
os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
canvas.saveAsImage(p)  # canvas lo da el plugin
_result = {"status": "ok", "path": p, "exists": os.path.isfile(p)}
