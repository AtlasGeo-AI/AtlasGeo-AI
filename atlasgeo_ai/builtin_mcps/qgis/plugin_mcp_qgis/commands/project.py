"""Proyecto de QGIS: contexto de capas, guardar y borrar archivos de proyecto (.qgz / .qgs)."""

import os

from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer, QgsWkbTypes

from ..serialize import enum_value

PROJECT_EXTS = (".qgz", ".qgs")


def _layer_type(layer) -> str:
    if isinstance(layer, QgsVectorLayer):
        return "Vector"
    return "Raster" if isinstance(layer, QgsRasterLayer) else "Other"


class ProjectCommands:
    def get_project_context(self, **kwargs):
        """Capas cargadas con sus campos, CRS, extension y si son temporales."""
        context = []
        for layer in QgsProject.instance().mapLayers().values():
            is_vector = isinstance(layer, QgsVectorLayer)
            extent = layer.extent()
            entry = {
                "name": layer.name(),
                "id": layer.id(),
                "type": _layer_type(layer),
                "geometry": enum_value(layer.geometryType()) if is_vector else "N/A",
                "source": layer.source(),
                "fields": [f.name() for f in layer.fields()] if is_vector else [],
                "crs": layer.crs().authid(),
                # Una capa de memoria es el resultado temporal de un paso intermedio (ver remove_temporary_layers).
                "is_temporary": layer.providerType() == "memory",
                "extent": [extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()],
            }
            if is_vector:
                entry["geometry_type"] = QgsWkbTypes.geometryDisplayString(layer.geometryType())
                entry["feature_count"] = layer.featureCount()
            elif isinstance(layer, QgsRasterLayer):
                entry["size"] = [layer.width(), layer.height()]
                entry["bands"] = layer.bandCount()
            context.append(entry)
        return context

    def save_project(self, path: str = "", **kwargs) -> dict:
        """Guarda el proyecto en `path` (.qgz/.qgs) o, sin `path`, donde ya estaba guardado."""
        project = QgsProject.instance()
        if not path:
            path = project.fileName()
            if not path:
                return {"error": "The project has no path. Specify a path using the 'path' parameter."}

        # Solo archivos de proyecto: no se puede usar para sobrescribir un archivo cualquiera.
        ext = os.path.splitext(str(path))[1].lower()
        if ext not in PROJECT_EXTS:
            return {"error": f"save_project solo guarda proyectos .qgz o .qgs (recibido: '{ext}')"}

        directory = os.path.dirname(path)
        if directory and not os.path.exists(directory):
            try:
                os.makedirs(directory, exist_ok=True)
            except OSError as e:
                return {"error": f"Could not create directory: {e}"}

        if project.write(path):
            return {"status": "success", "path": path, "message": f"Project saved in {path}"}
        return {"error": f"QGIS could not save the project to {path}"}

    def delete_file(self, path: str, confirm: bool = False, **kwargs) -> dict:
        """Borra un archivo de proyecto (.qgz/.qgs). El servidor MCP pregunta al usuario; aqui se exige confirm=True."""
        if confirm is not True:
            return {"error": "delete_file requires confirm=true (explicit confirmation)"}
        ext = os.path.splitext(path)[1].lower()
        if ext not in PROJECT_EXTS:
            return {"error": f"Only QGIS project files (.qgz, .qgs) can be deleted. Received extension: '{ext}'"}
        if not os.path.exists(path):
            return {"error": f"The file does not exist: {path}"}
        try:
            os.remove(path)
            return {"status": "success", "message": f"Archivo eliminado: {path}"}
        except OSError as e:
            return {"error": f"Could not delete file: {e}"}
