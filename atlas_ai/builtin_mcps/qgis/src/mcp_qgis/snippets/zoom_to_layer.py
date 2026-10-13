# ==============================================================================
# SCRIPT_ID: qgis_snippet_zoom_to_layer
# DESCRIPTION: Centra el lienzo de QGIS en una capa (la herramienta zoom_to_layer).
# INPUTS: {"layer_id": "str id de la capa (get_project_context)"}
# OUTPUTS: {"_result": "dict status/layer o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del proyecto
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
P: dict  # noqa: F842 - inyectado por el servidor

lyr = QgsProject.instance().mapLayer(P["layer_id"])  # noqa: F821 - QgsProject/canvas los da el plugin
if lyr is None:
    _result = {"error": "capa no encontrada"}
else:
    canvas.setExtent(canvas.mapSettings().layerExtentToOutputExtent(lyr, lyr.extent()))  # noqa: F821
    canvas.refresh()  # noqa: F821
    _result = {"status": "ok", "layer": lyr.name()}
