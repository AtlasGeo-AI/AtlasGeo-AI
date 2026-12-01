# ==============================================================================
# SCRIPT_ID: qgis_snippet_add_qgis_layout_item
# DESCRIPTION: Agrega leyenda, flecha de norte, barra de escala, texto o tabla de atributos a un layout existente.
#   Sin posicion, cada elemento va a un lugar por defecto de la pagina; posiciones, tamanos y letras por defecto
#   estan pensados para A4 y se escalan a la hoja real (page_factor).
# INPUTS: {"layout_name": "str", "item_type": "str legend|north_arrow|scale_bar|text|table", "map_item": "str", "layer_id": "str", "text": "str", "font_size": "float|None pt", "color": "str", "halo": "bool", "max_rows": "int", "x": "float|None mm", "y": "float|None mm", "width": "float|None mm", "height": "float|None mm"}
# OUTPUTS: {"_result": "dict status/layout/item_type/item_id/position_mm o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` y las funciones de _layout_common, y lo ejecuta en QGIS.
from qgis.core import (
    Qgis,
    QgsLayoutFrame,
    QgsLayoutItemAttributeTable,
    QgsLayoutItemPicture,
    QgsSymbolLayerUtils,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

P: dict  # noqa: F842 - inyectado por el servidor
NORTH_ARROW_SVG = "arrows/NorthArrow_02.svg"
NORTH_ARROW_MM = (14.0, 20.0)
TEXT_HEIGHT_MM = 12.0
TEXT_FONT_PT = 18.0
TABLE_HEIGHT_MM = 50.0
ITEM_INSET_MM = 3.0
TOP_ROW_MM = 15.0

kind, name = P["item_type"], P["layout_name"]
lay = find_layout(name)  # noqa: F821
mp = layout_map(lay, P["map_item"]) if lay is not None else None  # noqa: F821
table_layer = QgsProject.instance().mapLayer(P["layer_id"]) if P["layer_id"] else None  # noqa: F821
if lay is None:
    names = [lo.name() for lo in QgsProject.instance().layoutManager().printLayouts()]  # noqa: F821
    _result = {"error": f"no existe el layout '{name}' (crealo con create_qgis_layout)", "layouts": names}
elif mp is None and kind != "text":
    _result = {"error": "el layout no tiene ese marco de mapa", "map_items": map_ids(lay)}  # noqa: F821
elif kind == "text" and not P["text"]:
    _result = {"error": "indica `text`"}
elif kind == "text" and not QColor(P["color"]).isValid():
    _result = {"error": f"color no valido: {P['color']}"}
elif kind == "table" and not isinstance(table_layer, QgsVectorLayer):
    _result = {"error": "para una tabla indica en `layer_id` una capa vectorial (id de get_project_context)"}
else:
    pw, ph = page_size_mm(lay)  # noqa: F821
    f, m = page_factor(lay), layout_margin(lay)  # noqa: F821
    inset, top_row = ITEM_INSET_MM * f, m + TOP_ROW_MM * f
    arrow_w, arrow_h = NORTH_ARROW_MM[0] * f, NORTH_ARROW_MM[1] * f
    text_h, table_h = TEXT_HEIGHT_MM * f, TABLE_HEIGHT_MM * f
    # Esquina superior izquierda y tamano por defecto de cada tipo (None = el tamano propio del elemento).
    defaults = {
        "legend": (m + inset, top_row, None, None),
        "scale_bar": (*scalebar_corner(lay), None, None),  # noqa: F821
        "north_arrow": (pw - m - arrow_w - inset, top_row, arrow_w, arrow_h),
        "text": (m, ph - m - text_h, scalebar_corner(lay)[0] - inset - m, text_h),  # noqa: F821 - a la izquierda de la escala
        "table": (m + inset, ph - m - table_h - inset, pw / 2 - m, table_h),
    }
    dx, dy, dw, dh = defaults[kind]
    x = dx if P["x"] is None else P["x"]
    y = dy if P["y"] is None else P["y"]
    w, h = P["width"] or dw, P["height"] or dh
    if kind == "legend":
        item = add_legend(lay, mp, map_layers(mp), x, y, f)  # noqa: F821
    elif kind == "scale_bar":
        item = add_scalebar(lay, mp, x, y, f)  # noqa: F821
    elif kind == "north_arrow":
        item = QgsLayoutItemPicture(lay)
        item.setPicturePath(QgsSymbolLayerUtils.svgSymbolNameToPath(
            NORTH_ARROW_SVG, QgsProject.instance().pathResolver()), Qgis.PictureFormat.SVG)  # noqa: F821
        item.setLinkedMap(mp)
        item.setNorthMode(QgsLayoutItemPicture.NorthMode.GridNorth)
        lay.addLayoutItem(item)
    elif kind == "text":
        size = TEXT_FONT_PT * f if P["font_size"] is None else P["font_size"]
        item = add_label(lay, P["text"], x, y, w, h, size=size, color=P["color"], halo=P["halo"], factor=f,  # noqa: F821
                         align=Qt.AlignmentFlag.AlignLeft)  # noqa: F821
    else:
        table = QgsLayoutItemAttributeTable.create(lay)
        table.setVectorLayer(table_layer)
        table.setMaximumNumberOfFeatures(int(P["max_rows"]))
        table.setHeaderTextFormat(scaled_format(table.headerTextFormat(), f))  # noqa: F821
        table.setContentTextFormat(scaled_format(table.contentTextFormat(), f))  # noqa: F821
        table.setCellMargin(table.cellMargin() * f)
        table.setGridStrokeWidth(table.gridStrokeWidth() * f)
        lay.addMultiFrame(table)
        item = QgsLayoutFrame(lay, table)
        table.addFrame(item)
    place(item, x, y, w, h)  # noqa: F821
    lay.refresh()
    pos = item.positionWithUnits()
    _result = {"status": "ok", "layout": name, "item_type": kind, "item_id": item.uuid(),
               "position_mm": [round(pos.x(), 1), round(pos.y(), 1)]}
