# ==============================================================================
# SCRIPT_ID: qgis_snippet_layer_crs
# DESCRIPTION: Dice si una capa (id del proyecto o ruta) esta en un CRS geografico (grados). Solo lectura.
# INPUTS: {"layer": "str id de capa o ruta"}
# OUTPUTS: {"_result": "dict {authid, geographic} o {} si no se encontro la capa"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: n/a
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
P: dict  # noqa: F842 - inyectado por el servidor

from qgis.core import QgsProject, QgsVectorLayer  # noqa: E402

_lyr = QgsProject.instance().mapLayer(P["layer"])
if _lyr is None:
    _tmp = QgsVectorLayer(P["layer"], "tmp", "ogr")
    _lyr = _tmp if _tmp.isValid() else None
_result = {} if _lyr is None else {"authid": _lyr.crs().authid(), "geographic": bool(_lyr.crs().isGeographic())}
