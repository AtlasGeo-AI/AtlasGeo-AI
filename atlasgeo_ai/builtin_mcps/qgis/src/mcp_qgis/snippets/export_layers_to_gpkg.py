# ==============================================================================
# SCRIPT_ID: qgis_snippet_export_layers_to_gpkg
# DESCRIPTION: Escribe varias capas vectoriales (del proyecto o de archivos) como CAPAS de UN solo GeoPackage
#   (la herramienta export_layers_to_gpkg), en vez de un .gpkg por capa.
# INPUTS: {"gpkg_path": "str ruta .gpkg", "items": "list[{layer_id|path, name}]", "overwrite": "bool"}
# OUTPUTS: {"_result": "dict status/gpkg/layers/errors"}
# DEPENDENCIES: [pyqgis]
# EPSG_TARGET: el de cada capa (no reproyecta)
# ==============================================================================
# Fragmento FIJO: el servidor antepone `P = {...}` con los parametros y lo ejecuta en QGIS.
P: dict  # noqa: F842 - inyectado por el servidor

import os  # noqa: E402

from qgis.core import QgsProject, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402,F401

_gpkg = P["gpkg_path"]
_written, _errors = [], []
_action = getattr(QgsVectorFileWriter, "ActionOnExistingFile", QgsVectorFileWriter)
os.makedirs(os.path.dirname(_gpkg) or ".", exist_ok=True)
if P.get("overwrite") and os.path.exists(_gpkg):
    os.remove(_gpkg)

for _it in P["items"]:
    _name = str(_it.get("name") or "").strip()
    _lyr = QgsProject.instance().mapLayer(_it["layer_id"]) if _it.get("layer_id") else QgsVectorLayer(str(_it.get("path", "")), _name or "capa", "ogr")
    if _lyr is None or not isinstance(_lyr, QgsVectorLayer) or not _lyr.isValid():
        _errors.append({"item": _name or _it.get("layer_id") or _it.get("path"), "error": "capa vectorial no encontrada o invalida"})
        continue
    _name = _name or _lyr.name()
    _opt = QgsVectorFileWriter.SaveVectorOptions()
    _opt.driverName = "GPKG"
    _opt.layerName = _name
    _opt.actionOnExistingFile = _action.CreateOrOverwriteLayer if os.path.exists(_gpkg) else _action.CreateOrOverwriteFile
    _res = QgsVectorFileWriter.writeAsVectorFormatV3(_lyr, _gpkg, QgsProject.instance().transformContext(), _opt)
    if _res[0] == 0:  # NoError
        _written.append(_name)
    else:
        _errors.append({"item": _name, "error": str(_res[1])})

_result = {"status": "ok" if _written and not _errors else ("parcial" if _written else "error"),
           "gpkg": _gpkg, "layers": _written, "errors": _errors}
