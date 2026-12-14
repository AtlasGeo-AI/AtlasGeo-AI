# ==============================================================================
# SCRIPT_ID: qgis_snippet_set_raster_style
# DESCRIPTION: Simbologia de un raster: composicion RGB, gris o pseudocolor con estiramiento 2-98 %.
# INPUTS: {"layer_id": "str", "mode": "rgb|gray|pseudocolor", "bands": "list[int]", "min_value": "float|None", "max_value": "float|None", "color_ramp": "str", "sample_size": "int (def. 250000)"}
# OUTPUTS: {"_result": "dict status/layer/mode/bands o error"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
from qgis.core import (
    QgsColorRampShader,
    QgsContrastEnhancement,
    QgsMultiBandColorRenderer,
    QgsRasterBandStats,
    QgsRasterLayer,
    QgsRasterShader,
    QgsSingleBandGrayRenderer,
    QgsSingleBandPseudoColorRenderer,
    QgsStyle,
)

P: dict  # inyectado por el servidor
lid, mode, bands = P["layer_id"], P["mode"], list(P["bands"] or [])
lo, hi, ramp = P["min_value"], P["max_value"], P["color_ramp"]
lyr = QgsProject.instance().mapLayer(lid)
if not isinstance(lyr, QgsRasterLayer):
    _result = {"error": "la capa no es un raster"}
else:
    prov = lyr.dataProvider()
    sample = int(P.get("sample_size") or 250000)  # acotado: 0 seria pixel a pixel y congela QGIS

    def rng(b):
        if lo is not None and hi is not None:
            return float(lo), float(hi)
        try:
            a, z = prov.cumulativeCut(b, 0.02, 0.98, lyr.extent(), sample)
            return a, z
        except Exception:  # noqa: BLE001 - API de QGIS que cambia entre versiones: se usa la alternativa
            st = prov.bandStatistics(b, QgsRasterBandStats.Min | QgsRasterBandStats.Max, lyr.extent(), sample)
            return st.minimumValue, st.maximumValue

    def ce(b):
        a, z = rng(b)
        c = QgsContrastEnhancement(prov.dataType(b))
        c.setContrastEnhancementAlgorithm(QgsContrastEnhancement.StretchToMinimumMaximum)
        c.setMinimumValue(a)
        c.setMaximumValue(z)
        return c

    n = lyr.bandCount()
    if mode == "rgb":
        r, g, b = (bands + [1, 2, 3])[:3] if len(bands) < 3 else bands[:3]
        rend = QgsMultiBandColorRenderer(prov, r, g, b)
        rend.setRedContrastEnhancement(ce(r))
        rend.setGreenContrastEnhancement(ce(g))
        rend.setBlueContrastEnhancement(ce(b))
    elif mode == "gray":
        b = bands[0] if bands else 1
        rend = QgsSingleBandGrayRenderer(prov, b)
        rend.setContrastEnhancement(ce(b))
    else:
        b = bands[0] if bands else 1
        a, z = rng(b)
        color_ramp = QgsStyle.defaultStyle().colorRamp(ramp)
        if color_ramp is None:
            rend = None
            _result = {"error": f"la rampa de color '{ramp}' no existe", "disponibles": sorted(QgsStyle.defaultStyle().colorRampNames())[:40]}
        else:
            shader = QgsColorRampShader(a, z, color_ramp)
            shader.classifyColorRamp(5, b)
            rs = QgsRasterShader()
            rs.setRasterShaderFunction(shader)
            rend = QgsSingleBandPseudoColorRenderer(prov, b, rs)
    if rend is not None:
        lyr.setRenderer(rend)
        lyr.triggerRepaint()
        _result = {"status": "ok", "layer": lyr.name(), "mode": mode, "bands": n}
