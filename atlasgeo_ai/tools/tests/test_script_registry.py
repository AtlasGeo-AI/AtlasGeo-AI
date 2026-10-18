# ==============================================================================
# SCRIPT_ID: tools_script_registry_estilo_tests
# DESCRIPTION: Solo se guardan scripts de procesamiento; los de estilo/simbologia/vista se descartan.
# INPUTS: {}
# OUTPUTS: {"asserts": "style_only_reason"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations


def test_scripts_de_estilo_no_se_guardan_pero_los_de_procesamiento_si():
    from atlasgeo_ai.tools.script_registry import style_only_reason

    estilo = "from qgis.core import QgsMarkerSymbol, QgsSingleSymbolRenderer\nlayer.setRenderer(QgsSingleSymbolRenderer(s))\n"
    mixto = "import processing\nprocessing.run('gdal:contour', {})\nlayer.setRenderer(r)\n"
    puro = "total = sum(x for x in range(10))\n"
    assert style_only_reason(estilo, "iiee_style", "Aplica simbología puntual")
    assert style_only_reason(mixto, "curvas_simbologia", "") is None
    assert style_only_reason(puro, "suma", "") is None
