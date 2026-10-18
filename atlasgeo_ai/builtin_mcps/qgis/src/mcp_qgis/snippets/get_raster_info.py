# ==============================================================================
# SCRIPT_ID: qgis_snippet_get_raster_info
# DESCRIPTION: Tamano, bandas, CRS, resolucion, NoData y estadisticas por banda de un raster cargado.
# INPUTS: {"layer_id": "str", "sample_size": "int (pixeles de muestra para las estadisticas, def. 250000)"}
# OUTPUTS: {"_result": "dict con name/width/height/bands/crs/pixel/extent/source/band_stats"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
from qgis.core import QgsRasterBandStats, QgsRasterLayer

P: dict  # noqa: F842 - inyectado por el servidor
lyr = QgsProject.instance().mapLayer(P["layer_id"])  # noqa: F821
if not isinstance(lyr, QgsRasterLayer):
    _result = {"error": "la capa no es un raster"}
else:
    prov = lyr.dataProvider()
    sample = int(P.get("sample_size") or 250000)  # acotado: 0 seria pixel a pixel y congela QGIS
    bands = []
    for b in range(1, min(lyr.bandCount(), 12) + 1):
        st = prov.bandStatistics(b, QgsRasterBandStats.All, lyr.extent(), sample)
        bands.append({
            "band": b, "min": st.minimumValue, "max": st.maximumValue, "mean": st.mean, "std": st.stdDev,
            "nodata": prov.sourceNoDataValue(b) if prov.sourceHasNoDataValue(b) else None,
        })
    e = lyr.extent()
    _result = {
        "name": lyr.name(), "width": lyr.width(), "height": lyr.height(), "bands": lyr.bandCount(),
        "crs": lyr.crs().authid(), "pixel_x": lyr.rasterUnitsPerPixelX(), "pixel_y": lyr.rasterUnitsPerPixelY(),
        "extent": [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()], "source": lyr.source(),
        "band_stats": bands, "stats_sample_size": sample,
    }
