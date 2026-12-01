# ==============================================================================
# SCRIPT_ID: qgis_snippet_add_qgis_map_grid
# DESCRIPTION: Agrega (o reemplaza, si ya hay una con el mismo nombre) una grilla de coordenadas o una graticula al
#   marco de mapa de un layout existente, con coordenadas en el borde y el marco elegido. Letra, ancho del marco y
#   separacion de las coordenadas estan pensados para A4 y se escalan a la hoja real (page_factor).
# INPUTS: {"layout_name": "str", "interval": "float", "grid_type": "str measured|graticule", "grid_name": "str", "map_item": "str", "style": "str lines|crosses|frame_only", "annotations": "bool", "frame_style": "str exterior_ticks|interior_ticks|interior_exterior_ticks|zebra|line_border|none", "font_size": "float|None pt"}
# OUTPUTS: {"_result": "dict status/layout/grid/grid_type/interval/lines o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del marco de mapa (measured) o EPSG:4326 (graticule)
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` y las funciones de _layout_common, y lo ejecuta en QGIS.
import math

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsLayoutItemMapGrid

P: dict  # noqa: F842 - inyectado por el servidor
MAX_LINES_PER_AXIS = 100
GRID_FONT_PT = 7.0
G = QgsLayoutItemMapGrid
STYLES = {"lines": G.GridStyle.Solid, "crosses": G.GridStyle.Cross, "frame_only": G.GridStyle.FrameAnnotationsOnly}
FRAMES = {"exterior_ticks": G.FrameStyle.ExteriorTicks, "interior_ticks": G.FrameStyle.InteriorTicks,
          "interior_exterior_ticks": G.FrameStyle.InteriorExteriorTicks, "zebra": G.FrameStyle.Zebra,
          "line_border": G.FrameStyle.LineBorder, "none": G.FrameStyle.NoFrame}

name, kind, iv = P["layout_name"], P["grid_type"], float(P["interval"])
lay = find_layout(name)  # noqa: F821
mp = layout_map(lay, P["map_item"]) if lay is not None else None  # noqa: F821
if lay is None:
    _result = {"error": f"no existe el layout '{name}' (crealo con create_qgis_layout)"}
elif mp is None:
    _result = {"error": "el layout no tiene ese marco de mapa", "map_items": map_ids(lay)}  # noqa: F821
else:
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    ext = mp.extent()
    if kind == "graticule":
        ext = QgsCoordinateTransform(mp.crs(), wgs84, QgsProject.instance()).transformBoundingBox(ext)  # noqa: F821
    lines = max(math.ceil(ext.width() / iv), math.ceil(ext.height() / iv))
    if kind == "measured" and mp.crs().isGeographic():
        _result = {"error": "el mapa esta en coordenadas geograficas: usa grid_type='graticule' (intervalo en grados)"}
    elif lines > MAX_LINES_PER_AXIS:
        unit = "grados" if kind == "graticule" else "unidades del mapa"
        _result = {"error": f"con un intervalo de {iv} {unit} salen {lines} lineas por eje: usa uno mayor "
                            f"(el mapa mide {ext.width():.4g} x {ext.height():.4g} {unit})"}
    else:
        grid_name = P["grid_name"] or ("Graticula" if kind == "graticule" else "Grilla")
        grids = mp.grids()
        for old in [g for g in grids.asList() if g.name() == grid_name]:
            grids.removeGrid(old.id())
        grid = QgsLayoutItemMapGrid(grid_name, mp)
        grid.setUnits(G.GridUnit.MapUnit)
        if kind == "graticule":
            grid.setCrs(wgs84)
            whole_minutes = abs(iv * 60 - round(iv * 60)) < 1e-9
            grid.setAnnotationFormat(G.AnnotationFormat.DegreeMinute if whole_minutes
                                     else G.AnnotationFormat.DegreeMinuteSecond)
        else:
            grid.setAnnotationFormat(G.AnnotationFormat.Decimal)
        grid.setAnnotationPrecision(0)
        grid.setIntervalX(iv)
        grid.setIntervalY(iv)
        grid.setStyle(STYLES[P["style"]])
        grid.setFrameStyle(FRAMES[P["frame_style"]])
        grid.setAnnotationEnabled(bool(P["annotations"]))
        f = page_factor(lay)  # noqa: F821
        grid.setFrameWidth(grid.frameWidth() * f)
        grid.setFramePenSize(grid.framePenSize() * f)
        line = grid.lineSymbol().clone()
        line.setWidth(line.width() * f)
        grid.setLineSymbol(line)
        grid.setAnnotationFrameDistance(grid.annotationFrameDistance() * f)
        grid.setAnnotationTextFormat(text_format(GRID_FONT_PT * f if P["font_size"] is None else P["font_size"]))  # noqa: F821
        for side in (G.BorderSide.Left, G.BorderSide.Right):
            grid.setAnnotationDirection(G.AnnotationDirection.Vertical, side)
        for side in (G.BorderSide.Left, G.BorderSide.Right, G.BorderSide.Top, G.BorderSide.Bottom):
            grid.setAnnotationPosition(G.AnnotationPosition.OutsideMapFrame, side)
        grids.addGrid(grid)
        mp.updateBoundingRect()
        mp.refresh()
        _result = {"status": "ok", "layout": name, "map_item": mp.id(), "grid": grid_name, "grid_type": kind,
                   "interval": iv, "lines_per_axis": lines}
