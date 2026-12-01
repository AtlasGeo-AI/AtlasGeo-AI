# ==============================================================================
# SCRIPT_ID: qgis_snippet_layout_common
# DESCRIPTION: Funciones comunes de los snippets de layouts (buscar layout y marco de mapa, capas a dibujar, encuadre,
#   posicion en milimetros, leyenda, barra de escala y textos). Se antepone a cada snippet que lo pide.
#   Las medidas base estan pensadas para A4; `page_factor` las escala al lado corto de la hoja real.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: crs del proyecto
# ==============================================================================
# Fragmento FIJO: `snippet_runner.build_snippet(..., prelude=("_layout_common",))` lo antepone al snippet.
from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemScaleBar,
    QgsLayoutMeasurement,
    QgsLegendStyle,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsRectangle,
    QgsTextBufferSettings,
    QgsTextFormat,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont

A4_SHORT_SIDE_MM = 210.0
BASE_MARGIN_MM = 10.0
SCALEBAR_WIDTH_RANGE_MM = (50.0, 150.0)
SCALEBAR_BOX_MM = (60.0, 14.0)
TITLE_HEIGHT_MM = 12.0
TITLE_FONT_PT = 18.0
TITLE_RAISE_MM = 4.0
HALO_MM = 1.0
LEGEND_SIDES = (QgsLegendStyle.Side.Top, QgsLegendStyle.Side.Bottom, QgsLegendStyle.Side.Left,
                QgsLegendStyle.Side.Right)
LEGEND_STYLES = (QgsLegendStyle.Style.Title, QgsLegendStyle.Style.Group, QgsLegendStyle.Style.Subgroup,
                 QgsLegendStyle.Style.SymbolLabel)
_MM = Qgis.LayoutUnit.Millimeters


def find_layout(name):
    """Layout del proyecto con ese nombre (o None)."""
    return QgsProject.instance().layoutManager().layoutByName(name)  # noqa: F821


def layout_map(layout, map_id=""):
    """Marco de mapa del layout: el de id `map_id` o, sin id, el primero."""
    maps = [it for it in layout.items() if isinstance(it, QgsLayoutItemMap)]
    if map_id:
        maps = [m for m in maps if m.id() == map_id]
    return maps[0] if maps else None


def map_ids(layout):
    return [it.id() for it in layout.items() if isinstance(it, QgsLayoutItemMap)]


def page_size_mm(layout):
    size = layout.pageCollection().page(0).pageSize()
    return size.width(), size.height()


def page_factor(layout):
    """Cuanto mas grande (o chica) es la hoja que un A4, por su lado corto: 1 en A4, ~4 en A0, ~0.7 en A5."""
    return min(page_size_mm(layout)) / A4_SHORT_SIDE_MM


def layout_margin(layout):
    return BASE_MARGIN_MM * page_factor(layout)


def scaled_format(fmt, factor):
    """Copia del formato de texto con su tamano multiplicado por `factor`."""
    fmt.setSize(fmt.size() * factor)
    return fmt


def scale_frame_stroke(item, factor):
    """Grosor del marco del elemento multiplicado por `factor`."""
    stroke = item.frameStrokeWidth()
    item.setFrameStrokeWidth(QgsLayoutMeasurement(stroke.length() * factor, stroke.units()))


def place(item, x, y, width=None, height=None):
    """Mueve (y si se indica, redimensiona) un elemento del layout, en milimetros."""
    item.attemptMove(QgsLayoutPoint(float(x), float(y), _MM))
    if width and height:
        item.attemptResize(QgsLayoutSize(float(width), float(height), _MM))


def resolve_layers(ids):
    """Capas por id, o las visibles del proyecto sin ids. Devuelve (capas, ids que no existen)."""
    prj = QgsProject.instance()  # noqa: F821
    if ids:
        found = [(i, prj.mapLayer(i)) for i in ids]
        return [lyr for _, lyr in found if lyr is not None], [i for i, lyr in found if lyr is None]
    root = prj.layerTreeRoot()
    return [n.layer() for n in root.findLayers() if n.isVisible() and n.layer() is not None], []


def layers_extent(layers):
    """Extension combinada de las capas, en el CRS del proyecto, con un 5 % de aire."""
    prj = QgsProject.instance()  # noqa: F821
    ext = QgsRectangle()
    for lyr in layers:
        ext.combineExtentWith(QgsCoordinateTransform(lyr.crs(), prj.crs(), prj).transformBoundingBox(lyr.extent()))
    ext.scale(1.05)
    return ext


def text_format(size, color="#000000", bold=False, halo=False, factor=1.0):
    fmt = QgsTextFormat()
    font = QFont("Arial")
    font.setBold(bool(bold))
    fmt.setFont(font)
    fmt.setSize(float(size))
    fmt.setColor(QColor(color))
    if halo:
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(HALO_MM * factor)
        buf.setColor(QColor("white"))
        fmt.setBuffer(buf)
    return fmt


def add_label(layout, text, x, y, width, height, size=18.0, color="#000000", bold=False, halo=False, factor=1.0,
              align=Qt.AlignmentFlag.AlignHCenter):
    label = QgsLayoutItemLabel(layout)
    label.setText(text)
    label.setTextFormat(text_format(size, color, bold, halo, factor))
    label.setHAlign(align)
    layout.addLayoutItem(label)
    place(label, x, y, width, height)
    return label


def map_top(layout, has_title):
    """Borde superior del marco de mapa: el margen, mas la franja del titulo si lo hay."""
    return layout_margin(layout) + (TITLE_HEIGHT_MM * page_factor(layout) if has_title else 0.0)


def add_title(layout, text):
    """Titulo centrado en la franja superior, con letra escalada a la hoja."""
    f, m = page_factor(layout), layout_margin(layout)
    pw = page_size_mm(layout)[0]
    return add_label(layout, text, m, m - TITLE_RAISE_MM * f, pw - 2 * m, TITLE_HEIGHT_MM * f,
                     size=TITLE_FONT_PT * f, bold=True)


def scalebar_corner(layout):
    """Posicion por defecto de la barra de escala: esquina inferior derecha dentro del margen."""
    f, m = page_factor(layout), layout_margin(layout)
    pw, ph = page_size_mm(layout)
    return pw - m - SCALEBAR_BOX_MM[0] * f, ph - m - SCALEBAR_BOX_MM[1] * f


def add_legend(layout, map_item, layers, x, y, factor=1.0):
    """Leyenda enlazada al mapa que muestra solo `layers`, con letras y simbolos escalados por `factor`."""
    legend = QgsLayoutItemLegend(layout)
    legend.setLinkedMap(map_item)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.clear()
    for lyr in layers:
        root.addLayer(lyr)
    legend.setBackgroundEnabled(True)
    legend.setSymbolWidth(legend.symbolWidth() * factor)
    legend.setSymbolHeight(legend.symbolHeight() * factor)
    legend.setBoxSpace(legend.boxSpace() * factor)
    for kind in LEGEND_STYLES:
        style = legend.style(kind)
        style.setTextFormat(scaled_format(style.textFormat(), factor))
        for side in LEGEND_SIDES:
            style.setMargin(side, style.margin(side) * factor)
        legend.setStyle(kind, style)
    layout.addLayoutItem(legend)
    legend.adjustBoxSize()
    place(legend, x, y)
    return legend


def add_scalebar(layout, map_item, x, y, factor=1.0):
    """Barra de escala enlazada al mapa; alto, letra y ancho permitido escalados por `factor`."""
    bar = QgsLayoutItemScaleBar(layout)
    bar.setLinkedMap(map_item)
    bar.setStyle("Single Box")
    bar.setHeight(bar.height() * factor)
    bar.setTextFormat(scaled_format(bar.textFormat(), factor))
    bar.setMinimumBarWidth(SCALEBAR_WIDTH_RANGE_MM[0] * factor)
    bar.setMaximumBarWidth(SCALEBAR_WIDTH_RANGE_MM[1] * factor)
    bar.applyDefaultSize(bar.guessUnits())  # km en mapas grandes, m en planos de detalle
    layout.addLayoutItem(bar)
    place(bar, x, y)
    return bar


def map_layers(map_item):
    """Capas que dibuja el marco: las fijadas en el o, si sigue al proyecto, las visibles."""
    return list(map_item.layers()) or resolve_layers([])[0]

