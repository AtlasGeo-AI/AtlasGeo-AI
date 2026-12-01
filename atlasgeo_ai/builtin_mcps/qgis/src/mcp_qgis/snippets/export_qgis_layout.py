# ==============================================================================
# SCRIPT_ID: qgis_snippet_export_qgis_layout
# DESCRIPTION: Exporta a PDF o imagen un layout existente del proyecto (`layout_name`) o, sin el, arma un mapa
#   impreso rapido (titulo, mapa, leyenda, barra de escala) y lo exporta.
# INPUTS: {"path": "str", "layout_name": "str", "title": "str", "layer_ids": "list[str]", "paper": "str", "landscape": "bool", "dpi": "int", "scale": "float|None", "legend": "bool", "scalebar": "bool"}
# OUTPUTS: {"_result": "dict status/path/exists/layout/layers/scale/paper o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del proyecto
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` y las funciones de _layout_common, y lo ejecuta en QGIS.
import os

from qgis.core import QgsLayoutExporter, QgsLayoutItemMap, QgsLayoutItemPage, QgsPrintLayout

P: dict  # noqa: F842 - inyectado por el servidor
QUICK_LAYOUT_NAME = "atlasgeo_layout"

p, ttl, ids, paper, saved_name = P["path"], P["title"], P["layer_ids"], P["paper"], P["layout_name"]
prj = QgsProject.instance()  # noqa: F821
ext_ok = os.path.splitext(p)[1].lower() in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
lay, mp, layers, err, err_extra = None, None, [], None, {}


def quick_layout():
    """Layout temporal (no se agrega al proyecto) con titulo, mapa, leyenda y barra de escala."""
    found, missing = resolve_layers(ids)  # noqa: F821
    if missing or not found:
        return None, None, found, "no hay capas que dibujar (revisa layer_ids o activa alguna capa)"
    new = QgsPrintLayout(prj)
    new.initializeDefaults()
    new.setName(QUICK_LAYOUT_NAME)
    orientation = QgsLayoutItemPage.Orientation.Landscape if P["landscape"] else QgsLayoutItemPage.Orientation.Portrait
    if not new.pageCollection().page(0).setPageSize(paper, orientation):
        return None, None, found, f"tamano de papel desconocido: {paper}"
    pw, ph = page_size_mm(new)  # noqa: F821
    f, m, top = page_factor(new), layout_margin(new), map_top(new, bool(ttl))  # noqa: F821
    frame = QgsLayoutItemMap(new)
    frame.setFrameEnabled(True)
    scale_frame_stroke(frame, f)  # noqa: F821
    frame.setLayers(found)
    frame.setCrs(prj.crs())
    new.addLayoutItem(frame)
    place(frame, m, top, pw - 2 * m, ph - top - m)  # noqa: F821
    frame.zoomToExtent(layers_extent(found) if ids or canvas is None else canvas.extent())  # noqa: F821
    if P["scale"]:
        frame.setScale(float(P["scale"]))
    if ttl:
        add_title(new, ttl)  # noqa: F821
    if P["legend"]:
        add_legend(new, frame, found, m + 3 * f, top + 3 * f, f)  # noqa: F821
    if P["scalebar"]:
        add_scalebar(new, frame, *scalebar_corner(new), f)  # noqa: F821
    return new, frame, found, None


if not ext_ok:
    err = "usa una ruta .pdf, .png o .jpg"
elif saved_name:
    lay = find_layout(saved_name)  # noqa: F821
    if lay is None:
        err = f"no existe el layout '{saved_name}'"
        err_extra = {"layouts": [lo.name() for lo in prj.layoutManager().printLayouts()]}
    else:
        mp = layout_map(lay)  # noqa: F821
        layers = map_layers(mp) if mp is not None else []  # noqa: F821
else:
    lay, mp, layers, err = quick_layout()

if err:
    _result = {"error": err, **err_extra}
else:
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    ex = QgsLayoutExporter(lay)
    if p.lower().endswith(".pdf"):
        r = ex.exportToPdf(p, QgsLayoutExporter.PdfExportSettings())
    else:
        st = QgsLayoutExporter.ImageExportSettings()
        st.dpi = int(P["dpi"])
        r = ex.exportToImage(p, st)
    ok = r == QgsLayoutExporter.ExportResult.Success
    _result = {
        "status": "ok" if ok else "error", "path": p, "exists": os.path.isfile(p), "layout": lay.name(),
        "layers": [layer.name() for layer in layers], "scale": round(mp.scale()) if mp is not None else None,
        "paper": None if saved_name else paper,
    }
    if not ok:
        _result["error"] = "no se pudo exportar el layout (codigo %s)" % r
