# ==============================================================================
# SCRIPT_ID: qgis_snippet_estimate_clip
# DESCRIPTION: Estima cuantos GB tendria el raster que produce gdal:cliprasterbymasklayer con CROP_TO_CUTLINE
#   (extension de la mascara en el CRS del raster / tamano de pixel x bandas x 4 bytes). No escribe nada.
# INPUTS: {"input": "str id de capa o ruta raster", "mask": "str id de capa o ruta vectorial"}
# OUTPUTS: {"_result": "dict estimate {width, height, gb} o None si no se pudo estimar"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: el del raster de entrada
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
P: dict  # noqa: F842 - inyectado por el servidor

from qgis.core import QgsCoordinateTransform, QgsProject, QgsRasterLayer, QgsVectorLayer  # noqa: E402


def _layer(ref, raster):
    lyr = QgsProject.instance().mapLayer(ref)
    if lyr is not None:
        return lyr
    lyr = QgsRasterLayer(ref, "r") if raster else QgsVectorLayer(ref, "v", "ogr")
    return lyr if lyr.isValid() else None


_r = _layer(P["input"], True)
_m = _layer(P["mask"], False)
_result = {"estimate": None}
if _r is not None and _m is not None and _r.rasterUnitsPerPixelX() and _r.rasterUnitsPerPixelY():
    _ext = _m.extent()
    if _m.crs() != _r.crs():
        _ext = QgsCoordinateTransform(_m.crs(), _r.crs(), QgsProject.instance()).transformBoundingBox(_ext)
    _w = int(_ext.width() / _r.rasterUnitsPerPixelX()) + 1
    _h = int(_ext.height() / _r.rasterUnitsPerPixelY()) + 1
    _gb = _w * _h * max(1, _r.bandCount()) * 4 / 1024 ** 3
    _result = {"estimate": {"width": _w, "height": _h, "gb": _gb}}
