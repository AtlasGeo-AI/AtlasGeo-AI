"""Capas del proyecto: cargar (archivo o PostGIS), leer entidades y la seleccion, y quitarlas del proyecto."""

import os

from qgis.core import QgsFeatureRequest, QgsProject, QgsRasterLayer, QgsVectorLayer

from ..qt_compat import enum_member
from ..serialize import feature_attributes
from .processing import ATLASGEO_TEMP_PROPERTY

MAX_FEATURES_PER_CALL = 500
MAX_WKT_CHARS = 20000
WKT_PRECISION = 6
RASTER_EXTS = {".tif", ".tiff", ".asc", ".img", ".vrt", ".dat", ".jp2", ".nc", ".hgt", ".bil", ".envi"}
VECTOR_EXTS = {".shp", ".gpkg", ".geojson", ".json", ".kml", ".csv", ".sqlite", ".gml", ".dxf"}
SUBLAYER_SEP = "!!::!!"         # separador de QGIS en dataProvider().subLayers()


def _vector_layer(layer_id: str, not_vector: str):
    """(capa, None) si `layer_id` es una capa vectorial del proyecto; (None, error) si no."""
    layer = QgsProject.instance().mapLayer(layer_id)
    if not layer:
        return None, {"error": f"Layer not found: {layer_id}"}
    if not isinstance(layer, QgsVectorLayer):
        return None, {"error": not_vector}
    return layer, None


class LayerCommands:
    def load_layer_from_path(self, path: str, name: str = "Nueva Capa", **kwargs):
        """Carga un archivo vectorial o raster en el proyecto."""
        # `archivo.gpkg|layername=capa` es la sintaxis de QGIS/OGR para elegir una capa: el archivo es lo de antes del `|`.
        file_part = path.split("|", 1)[0]
        if not os.path.exists(file_part):
            return {"error": f"The path {file_part} does not exist"}

        ext = os.path.splitext(file_part)[1].lower()
        if ext in VECTOR_EXTS:
            layer = QgsVectorLayer(path, name, "ogr")
        elif ext in RASTER_EXTS:
            layer = QgsRasterLayer(path, name, "gdal")
        else:       # extension desconocida: se prueba raster y luego vector
            layer = QgsRasterLayer(path, name, "gdal")
            if not layer.isValid():
                layer = QgsVectorLayer(path, name, "ogr")
            if not layer.isValid():
                return {"error": "Format not supported"}

        if not layer.isValid():
            return {"error": "The layer is invalid or corrupt"}

        QgsProject.instance().addMapLayer(layer)
        out = {"status": "success", "layer_id": layer.id(), "name": layer.name()}
        # Un GeoPackage/SpatiaLite con varias capas carga solo la primera: se avisa de las demas.
        if "|" not in path and isinstance(layer, QgsVectorLayer):
            names = [s.split(SUBLAYER_SEP)[1] for s in layer.dataProvider().subLayers() if SUBLAYER_SEP in s]
            if len(names) > 1:
                out["warning"] = (
                    f"El archivo tiene {len(names)} capas y se cargo solo una. Capas: {names}. "
                    "Para otra usa la ruta con '|layername=<capa>'."
                )
                out["available_layers"] = names
        return out

    def load_postgis_layer(self, connection: str, schema: str, table: str, geom_column: str = "geom", name: str = "",
                           key_column: str = "", sql: str = "", **kwargs):
        """Carga una tabla PostGIS con una conexion PostgreSQL guardada en QGIS (la contrasena nunca sale de QGIS)."""
        from qgis.core import QgsDataSourceUri, QgsProviderRegistry

        meta = QgsProviderRegistry.instance().providerMetadata("postgres")
        if meta is None:
            return {"error": "El proveedor PostgreSQL de QGIS no esta disponible"}
        saved = meta.connections()
        if connection not in saved:
            return {"error": f"No hay una conexion PostgreSQL de QGIS llamada '{connection}'. Disponibles: {sorted(saved)}"}
        uri = QgsDataSourceUri(meta.createConnection(connection).uri())
        # Sin contrasena guardada QGIS abre un dialogo MODAL y todo el MCP queda colgado hasta el timeout: se corta antes.
        if not (uri.password() or uri.authConfigId() or uri.service()):
            return {"error": f"La conexion '{connection}' no guarda la contrasena ni usa autenticacion de QGIS: cargarla abriria un "
                             "dialogo de credenciales y bloquearia QGIS. En QGIS: Explorador > PostgreSQL > Editar conexion > "
                             "Guardar usuario/contrasena (o configura una autenticacion)."}
        uri.setDataSource(schema, table, geom_column, sql or "", key_column or "")
        layer = QgsVectorLayer(uri.uri(False), name or f"{schema}.{table}", "postgres")
        if not layer.isValid():
            return {"error": f"No se pudo cargar {schema}.{table} (revisa el nombre, la columna de geometria '{geom_column}' y "
                             f"si la tabla tiene clave primaria: si no, pasa key_column)"}
        QgsProject.instance().addMapLayer(layer)
        return {"status": "success", "layer_id": layer.id(), "name": layer.name(), "crs": layer.crs().authid(),
                "features": layer.featureCount()}

    def get_layer_features(self, layer_id: str, limit: int = 10, offset: int = 0, filter_expression: str = "",
                           include_geometry: bool = False, **kwargs) -> dict:
        """Entidades de una capa vectorial, paginadas (limit/offset) y filtrables con una expresion de QGIS."""
        layer, error = _vector_layer(layer_id, "get_layer_features only works with vector layers")
        if error:
            return error
        fields = [f.name() for f in layer.fields()]
        # Topes: un limit gigante o un WKT enorme no deben congelar QGIS ni inundar al LLM.
        limit = max(1, min(int(limit), MAX_FEATURES_PER_CALL))
        offset = max(0, int(offset))

        request = QgsFeatureRequest()
        if filter_expression:
            from qgis.core import QgsExpression

            expr = QgsExpression(filter_expression)
            if expr.hasParserError():
                return {"error": f"Expresion de filtro invalida: {expr.parserErrorString()}",
                        "filter_expression": filter_expression}
            request.setFilterExpression(filter_expression)
        if not include_geometry:
            request.setFlags(enum_member(QgsFeatureRequest, "Flag", "NoGeometry"))
        request.setLimit(offset + limit)

        features_out = []
        for index, feat in enumerate(layer.getFeatures(request)):
            if index < offset:
                continue
            feat_dict = {"id": feat.id(), "attributes": feature_attributes(feat, fields)}
            if include_geometry:
                geom = feat.geometry()
                if geom and not geom.isEmpty():
                    wkt = geom.asWkt(precision=WKT_PRECISION)
                    feat_dict["geometry_wkt"] = wkt[:MAX_WKT_CHARS]
                    if len(wkt) > MAX_WKT_CHARS:
                        feat_dict["geometry_truncated"] = True
            features_out.append(feat_dict)
            if len(features_out) >= limit:
                break

        return {"layer_id": layer_id, "layer_name": layer.name(), "total_features": layer.featureCount(),
                "returned": len(features_out), "offset": offset, "limit": limit, "fields": fields,
                "features": features_out}

    def get_selection(self, layer_id: str, **kwargs) -> dict:
        """Entidades que el usuario tiene seleccionadas en el mapa."""
        layer, error = _vector_layer(layer_id, "The selection only applies to vector layers")
        if error:
            return error
        fields = [f.name() for f in layer.fields()]
        features_out = []
        for feat in layer.selectedFeatures():
            feat_dict = {"id": feat.id(), "attributes": feature_attributes(feat, fields)}
            geom = feat.geometry()
            if geom and not geom.isEmpty():
                feat_dict["geometry_wkt"] = geom.asWkt(precision=WKT_PRECISION)
            features_out.append(feat_dict)
        return {"layer_id": layer_id, "layer_name": layer.name(), "selected_count": len(features_out),
                "fields": fields, "features": features_out}

    def remove_layer(self, layer_id: str, **kwargs) -> dict:
        """Quita una capa del proyecto por su id (no borra el archivo)."""
        project = QgsProject.instance()
        layer = project.mapLayer(layer_id)
        if not layer:
            return {"error": f"Layer not found: {layer_id}"}
        name = layer.name()
        project.removeMapLayer(layer_id)
        return {"status": "success", "message": f"Layer '{name}' removed from project (file on disk intact)"}

    def remove_temporary_layers(self, **kwargs) -> dict:
        """Quita del proyecto las capas temporales que AtlasGeo agrego (resultados de run_processing). Las capas de
        memoria que el usuario creo a mano se quedan. No toca archivos."""
        project = QgsProject.instance()
        temp = [lyr for lyr in project.mapLayers().values() if lyr.customProperty(ATLASGEO_TEMP_PROPERTY)]
        names = [lyr.name() for lyr in temp]
        for lyr in temp:
            project.removeMapLayer(lyr.id())
        return {"status": "success", "removed": len(names), "layers": names}
