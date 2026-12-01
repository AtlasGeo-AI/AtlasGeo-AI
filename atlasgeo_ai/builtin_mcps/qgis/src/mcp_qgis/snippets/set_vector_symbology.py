# ==============================================================================
# SCRIPT_ID: qgis_snippet_set_vector_symbology
# DESCRIPTION: Simbologia de una capa vectorial: simbolo unico, categorias por campo, rangos graduados de un campo
#   numerico o un estilo .qml existente.
# INPUTS: {"layer_id": "str", "mode": "str single|categorized|graduated", "field": "str", "color": "str", "outline_color": "str", "width": "float mm", "opacity": "float 0-1", "color_ramp": "str", "classes": "int", "method": "str", "value_colors": "dict valor->color", "qml_path": "str"}
# OUTPUTS: {"_result": "dict status/layer/mode/classes o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
import os

from qgis.core import (
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsClassificationEqualInterval,
    QgsClassificationJenks,
    QgsClassificationPrettyBreaks,
    QgsClassificationQuantile,
    QgsClassificationStandardDeviation,
    QgsGraduatedSymbolRenderer,
    QgsRendererCategory,
    QgsSingleSymbolRenderer,
    QgsStyle,
    QgsSymbol,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

P: dict  # noqa: F842 - inyectado por el servidor
MAX_CATEGORIES = 100
METHODS = {"quantile": QgsClassificationQuantile, "jenks": QgsClassificationJenks,
           "equal": QgsClassificationEqualInterval, "pretty": QgsClassificationPrettyBreaks,
           "stddev": QgsClassificationStandardDeviation}

lyr = QgsProject.instance().mapLayer(P["layer_id"])  # noqa: F821
mode, fld, qml = P["mode"], P["field"], P["qml_path"]
colors = [P["color"], P["outline_color"], *(P["value_colors"] or {}).values()]
bad_colors = [c for c in colors if c and not QColor(c).isValid()]


def make_symbol(color):
    """Simbolo por defecto del tipo de geometria con color, borde (o grosor de linea) y opacidad."""
    sym = QgsSymbol.defaultSymbol(lyr.geometryType())
    if color:
        sym.setColor(QColor(color))
    sym.setOpacity(float(P["opacity"]))
    layer = sym.symbolLayer(0)
    if lyr.geometryType() == Qgis.GeometryType.Line:
        sym.setWidth(float(P["width"]))
    elif hasattr(layer, "setStrokeColor"):
        layer.setStrokeColor(QColor(P["outline_color"]))
        layer.setStrokeWidth(float(P["width"]))
    return sym


def ramp_or_error():
    ramp = QgsStyle.defaultStyle().colorRamp(P["color_ramp"])
    if ramp is None:
        return None, {"error": f"la rampa de color '{P['color_ramp']}' no existe",
                      "disponibles": sorted(QgsStyle.defaultStyle().colorRampNames())[:40]}
    return ramp, None


if not isinstance(lyr, QgsVectorLayer):
    _result = {"error": "la capa no existe o no es un vector (usa el id de get_project_context)"}
elif qml:
    if not os.path.isfile(qml):
        _result = {"error": f"no existe el estilo {qml}"}
    else:
        msg, ok = lyr.loadNamedStyle(qml)
        lyr.triggerRepaint()
        _result = {"status": "ok", "layer": lyr.name(), "mode": "qml", "qml_path": qml} if ok else {"error": msg}
elif bad_colors:
    _result = {"error": f"colores no validos: {bad_colors} (usa #rrggbb o un nombre como 'red')"}
elif mode == "single":
    lyr.setRenderer(QgsSingleSymbolRenderer(make_symbol(P["color"])))
    _result = {"status": "ok", "layer": lyr.name(), "mode": mode}
elif fld not in lyr.fields().names():
    _result = {"error": "indica en `field` un campo de la capa", "fields": lyr.fields().names()}
elif mode == "categorized":
    values = sorted(lyr.uniqueValues(lyr.fields().indexOf(fld)), key=lambda v: (v is None, str(v)))
    ramp, _result = ramp_or_error()
    if ramp is not None and len(values) > MAX_CATEGORIES:
        _result = {"error": f"el campo tiene {len(values)} valores distintos (maximo {MAX_CATEGORIES}): "
                            "usa mode='graduated' si es numerico o elige otro campo"}
    elif ramp is not None:
        fixed = {str(k): v for k, v in (P["value_colors"] or {}).items()}
        cats = []
        for i, val in enumerate(values):
            color = fixed.get(str(val)) or ramp.color(i / max(1, len(values) - 1)).name()
            cats.append(QgsRendererCategory(val, make_symbol(color), str(val)))
        lyr.setRenderer(QgsCategorizedSymbolRenderer(fld, cats))
        _result = {"status": "ok", "layer": lyr.name(), "mode": mode, "field": fld, "classes": len(cats),
                   "unmatched_colors": sorted(set(fixed) - {str(v) for v in values})}
elif not lyr.fields().field(fld).isNumeric():
    _result = {"error": f"el campo '{fld}' no es numerico: para texto usa mode='categorized'"}
else:
    ramp, _result = ramp_or_error()
    if ramp is not None:
        rend = QgsGraduatedSymbolRenderer(fld)
        rend.setSourceSymbol(make_symbol(P["color"]))
        rend.setClassificationMethod(METHODS[P["method"]]())
        rend.updateClasses(lyr, int(P["classes"]))
        rend.updateColorRamp(ramp)
        lyr.setRenderer(rend)
        _result = {"status": "ok", "layer": lyr.name(), "mode": mode, "field": fld, "method": P["method"],
                   "classes": [{"label": r.label(), "lower": r.lowerValue(), "upper": r.upperValue()}
                               for r in rend.ranges()]}
if isinstance(_result, dict) and _result.get("status") == "ok":
    lyr.triggerRepaint()
    if iface is not None:  # noqa: F821 - None sin ventana
        iface.layerTreeView().refreshLayerSymbology(lyr.id())  # noqa: F821
