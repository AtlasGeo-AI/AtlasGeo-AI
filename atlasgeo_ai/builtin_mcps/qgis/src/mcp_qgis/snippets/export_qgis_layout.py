# ==============================================================================
# SCRIPT_ID: qgis_snippet_export_qgis_layout
# DESCRIPTION: Mapa impreso (titulo, mapa, leyenda, barra de escala) exportado a PDF o imagen.
# INPUTS: {"path": "str", "title": "str", "layer_ids": "list[str]", "paper": "str", "landscape": "bool", "dpi": "int", "scale": "float|None", "legend": "bool", "scalebar": "bool"}
# OUTPUTS: {"_result": "dict status/path/exists/layers/scale/paper o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del proyecto
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
import os

from qgis.core import (
    QgsCoordinateTransform,
    QgsLayoutExporter,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemPage,
    QgsLayoutItemScaleBar,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsPrintLayout,
    QgsRectangle,
    QgsUnitTypes,
)
from qgis.PyQt.QtGui import QFont

P: dict  # noqa: F842 - inyectado por el servidor
p, ttl, ids, paper = P["path"], P["title"], P["layer_ids"], P["paper"]
land, dpi, scl = P["landscape"], P["dpi"], P["scale"]
want_leg, want_sb = P["legend"], P["scalebar"]
prj = QgsProject.instance()  # noqa: F821
if ids:
    layers = [prj.mapLayer(i) for i in ids]
else:
    layers = [n.layer() for n in prj.layerTreeRoot().findLayers() if n.isVisible() and n.layer() is not None]
ext_ok = os.path.splitext(p)[1].lower() in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
if any(layer is None for layer in layers) or not layers:
    _result = {"error": "no hay capas que dibujar (revisa layer_ids o activa alguna capa)"}
elif not ext_ok:
    _result = {"error": "usa una ruta .pdf, .png o .jpg"}
else:
    if ids:
        ext = QgsRectangle()
        for layer in layers:
            ext.combineExtentWith(QgsCoordinateTransform(layer.crs(), prj.crs(), prj).transformBoundingBox(layer.extent()))
        ext.scale(1.05)
    else:
        ext = canvas.extent()  # noqa: F821
    lay = QgsPrintLayout(prj)
    lay.initializeDefaults()
    lay.setName("atlasgeo_layout")
    page = lay.pageCollection().page(0)
    page.setPageSize(paper, QgsLayoutItemPage.Landscape if land else QgsLayoutItemPage.Portrait)
    pw, ph = page.pageSize().width(), page.pageSize().height()
    mm, top = 10.0, (22.0 if ttl else 10.0)
    mp = QgsLayoutItemMap(lay)
    mp.attemptMove(QgsLayoutPoint(mm, top, QgsUnitTypes.LayoutMillimeters))
    mp.attemptResize(QgsLayoutSize(pw - 2 * mm, ph - top - mm, QgsUnitTypes.LayoutMillimeters))
    mp.setFrameEnabled(True)
    mp.setLayers(layers)
    mp.setCrs(prj.crs())
    mp.zoomToExtent(ext)
    if scl:
        mp.setScale(float(scl))
    lay.addLayoutItem(mp)
    if ttl:
        lb = QgsLayoutItemLabel(lay)
        lb.setText(ttl)
        fnt = QFont("Arial", 18)
        fnt.setBold(True)
        lb.setFont(fnt)
        lb.attemptMove(QgsLayoutPoint(mm, 6.0, QgsUnitTypes.LayoutMillimeters))
        lb.attemptResize(QgsLayoutSize(pw - 2 * mm, 12.0, QgsUnitTypes.LayoutMillimeters))
        lay.addLayoutItem(lb)
    if want_leg:
        lg = QgsLayoutItemLegend(lay)
        lg.setLinkedMap(mp)
        lg.setAutoUpdateModel(False)
        root = lg.model().rootGroup()
        root.clear()
        for layer in layers:
            root.addLayer(layer)
        lg.setBackgroundEnabled(True)
        lg.adjustBoxSize()
        lg.attemptMove(QgsLayoutPoint(mm + 3, top + 3, QgsUnitTypes.LayoutMillimeters))
        lay.addLayoutItem(lg)
    if want_sb:
        sb = QgsLayoutItemScaleBar(lay)
        sb.setLinkedMap(mp)
        sb.setStyle("Single Box")
        sb.applyDefaultSize()
        sb.attemptMove(QgsLayoutPoint(pw - mm - 60, ph - mm - 14, QgsUnitTypes.LayoutMillimeters))
        lay.addLayoutItem(sb)
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    ex = QgsLayoutExporter(lay)
    if p.lower().endswith(".pdf"):
        r = ex.exportToPdf(p, QgsLayoutExporter.PdfExportSettings())
    else:
        st = QgsLayoutExporter.ImageExportSettings()
        st.dpi = dpi
        r = ex.exportToImage(p, st)
    ok = r == QgsLayoutExporter.Success
    _result = {
        "status": "ok" if ok else "error", "path": p, "exists": os.path.isfile(p),
        "layers": [layer.name() for layer in layers], "scale": round(mp.scale()), "paper": paper,
    }
    if not ok:
        _result["error"] = "no se pudo exportar el layout (codigo %s)" % r
