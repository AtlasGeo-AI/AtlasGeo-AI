# ==============================================================================
# SCRIPT_ID: qgis_snippet_create_qgis_layout
# DESCRIPTION: Crea (o reutiliza) un layout de impresion EDITABLE en el proyecto abierto, con su marco de mapa y un
#   titulo opcional, y lo abre en el disenador de QGIS.
# INPUTS: {"layout_name": "str", "layer_ids": "list[str]", "paper": "str", "landscape": "bool", "scale": "float|None", "title": "str"}
# OUTPUTS: {"_result": "dict status/layout/reused/map_item/page_mm/scale o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del proyecto
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` y las funciones de _layout_common, y lo ejecuta en QGIS.
from qgis.core import QgsLayoutItemMap, QgsLayoutItemPage, QgsPrintLayout

P: dict  # noqa: F842 - inyectado por el servidor
MAP_ITEM_ID = "Mapa principal"

name, ttl = P["layout_name"], P["title"]
prj = QgsProject.instance()  # noqa: F821
layers, missing = resolve_layers(P["layer_ids"])  # noqa: F821
existing = find_layout(name)  # noqa: F821
if iface is None:  # noqa: F821
    _result = {"error": "un layout editable necesita QGIS abierto (sin ventana no hay proyecto donde guardarlo); "
                        "para un PDF/PNG directo usa export_qgis_layout"}
elif missing:
    _result = {"error": f"capas no encontradas: {missing} (usa los ids de get_project_context)"}
elif existing is not None:
    mp = layout_map(existing)  # noqa: F821
    iface.openLayoutDesigner(existing)  # noqa: F821
    _result = {"status": "ok", "layout": name, "reused": True, "map_item": mp.id() if mp else None,
               "page_mm": [round(v, 1) for v in page_size_mm(existing)]}  # noqa: F821
elif not layers:
    _result = {"error": "no hay capas que dibujar (indica layer_ids o activa alguna capa)"}
else:
    lay = QgsPrintLayout(prj)
    lay.initializeDefaults()
    lay.setName(name)
    orientation = QgsLayoutItemPage.Orientation.Landscape if P["landscape"] else QgsLayoutItemPage.Orientation.Portrait
    if not lay.pageCollection().page(0).setPageSize(P["paper"], orientation):
        _result = {"error": f"tamano de papel desconocido: {P['paper']} (A4, A3, A2, A1, A0, Letter, Legal...)"}
    else:
        pw, ph = page_size_mm(lay)  # noqa: F821
        m, top = layout_margin(lay), map_top(lay, bool(ttl))  # noqa: F821
        mp = QgsLayoutItemMap(lay)
        mp.setId(MAP_ITEM_ID)
        mp.setFrameEnabled(True)
        scale_frame_stroke(mp, page_factor(lay))  # noqa: F821
        lay.addLayoutItem(mp)
        place(mp, m, top, pw - 2 * m, ph - top - m)  # noqa: F821
        if P["layer_ids"]:
            mp.setLayers(layers)
            mp.setKeepLayerSet(True)
        mp.setCrs(prj.crs())
        mp.zoomToExtent(layers_extent(layers) if P["layer_ids"] else canvas.extent())  # noqa: F821
        if P["scale"]:
            mp.setScale(float(P["scale"]))
        if ttl:
            add_title(lay, ttl)  # noqa: F821
        prj.layoutManager().addLayout(lay)
        iface.openLayoutDesigner(lay)  # noqa: F821
        _result = {"status": "ok", "layout": name, "reused": False, "map_item": mp.id(),
                   "page_mm": [round(pw, 1), round(ph, 1)], "scale": round(mp.scale())}
