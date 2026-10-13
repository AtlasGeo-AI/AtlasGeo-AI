# ==============================================================================
# SCRIPT_ID: qgis_snippet_set_vector_labels
# DESCRIPTION: Pone o quita etiquetas a una capa vectorial (campo o expresion, con halo opcional).
# INPUTS: {"layer_id": "str", "field": "str campo o expresion", "expression": "bool", "size": "float", "color": "str #rrggbb", "halo": "bool", "enabled": "bool"}
# OUTPUTS: {"_result": "dict status/layer/labels/field o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
from qgis.core import (
    QgsPalLayerSettings,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtGui import QColor

P: dict  # noqa: F842 - inyectado por el servidor
lid, fld, is_expr = P["layer_id"], P["field"], P["expression"]
size, col, halo, on = P["size"], P["color"], P["halo"], P["enabled"]
lyr = QgsProject.instance().mapLayer(lid)  # noqa: F821
if not isinstance(lyr, QgsVectorLayer):
    _result = {"error": "la capa no es un vector"}
elif not on:
    lyr.setLabelsEnabled(False)
    lyr.triggerRepaint()
    _result = {"status": "ok", "layer": lyr.name(), "labels": False}
elif not fld:
    _result = {"error": "indica `field` (campo o expresion)", "fields": lyr.fields().names()}
elif not is_expr and fld not in lyr.fields().names():
    _result = {"error": "el campo no existe (si es una expresion usa expression=true)", "fields": lyr.fields().names()}
else:
    st = QgsPalLayerSettings()
    st.fieldName = fld
    st.isExpression = is_expr
    fmt = QgsTextFormat()
    fmt.setSize(size)
    fmt.setColor(QColor(col))
    if halo:
        b = QgsTextBufferSettings()
        b.setEnabled(True)
        b.setSize(1.0)
        b.setColor(QColor("white"))
        fmt.setBuffer(b)
    st.setFormat(fmt)
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(st))
    lyr.setLabelsEnabled(True)
    lyr.triggerRepaint()
    _result = {"status": "ok", "layer": lyr.name(), "labels": True, "field": fld}
