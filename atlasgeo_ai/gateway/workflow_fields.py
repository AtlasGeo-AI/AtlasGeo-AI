# ==============================================================================
# SCRIPT_ID: gateway_workflow_fields
# DESCRIPTION: Como muestra el editor visual de workflows cada campo de una tool (solo presentacion: ni la tool ni
#   la receta cambian). Oculta lo que la receta ya maneja o no debe ir en ella, pasa a "Avanzado" lo tecnico,
#   ofrece listas cerradas donde el esquema solo dice "texto" y decide a que se puede enlazar cada campo:
#   resultados de otra caja y entradas de la receta (datos), solo entradas (opciones cerradas) o nada (codigo).
# INPUTS: {"tool": "nombre de la tool", "schema": "inputSchema"}
# OUTPUTS: {"schema": "el mismo esquema con ui/link/enum/labels por campo"}
# DEPENDENCIES: [tools.recipes]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from atlasgeo_ai.gateway.workflow_field_titles import title_of
from atlasgeo_ai.tools.biblioteca import CATEGORIES as BIBLIOTECA_CATEGORIES
from atlasgeo_ai.tools.projects import CATEGORY_LABELS
from atlasgeo_ai.tools.recipes import CODE_TOOLS, CONFIRM_KEYS, SCRIPT_SUFFIX
from atlasgeo_ai.tools.workflow_formats import FILE_PATTERNS as WORKFLOW_FILE_PATTERNS

UI_HIDDEN, UI_ADVANCED, UI_CODE = "hidden", "advanced", "code"
LINK_ALL, LINK_INPUTS, LINK_NONE = "all", "inputs", "none"

# Lo pone la receta o la sesion, o no debe repetirse sin el usuario: workspace y sesion, el motivo de un codigo
# interno, editar/guardar el script (en una receta ya esta validado), reemplazar salidas (la receta lo da con
# confirm_overwrite al ejecutar) y las confirmaciones que solo da el usuario en el momento.
# `stac_url`: lo fija la coleccion elegida en el buscador (el catalogo donde esta); una receta escrita a mano puede
# seguir pasando otro catalogo.
HIDDEN_FIELDS = frozenset({
    "workspace", "session_pid", "reason", "edit", "save", "overwrite", "confirm_overwrite", "validate_only", "force",
    "confirm_geographic", "stac_url",
}) | CONFIRM_KEYS
# Tecnicos: con su valor por defecto casi siempre basta. Un campo obligatorio nunca va a Avanzado (with_field_ui).
ADVANCED_FIELDS = frozenset({
    "timeout", "load_outputs", "limit", "offset", "gui", "show", "odm_url", "sample_size", "max_points",
    "as_job", "detail", "chunk", "chunk_label", "new_chunk", "options", "map_frame", "map_name",
    "schema", "geom_column", "target_geom", "join_geom", "join_schema", "input_srid", "include_geometry",
    "key_column", "delimiter", "skip_rows", "save_alpha", "script_name", "extensions", "path_params",
})
_CODE_FIELD_TOOLS = frozenset(CODE_TOOLS) | {"gee_push_script"}

_METASHAPE_TARGET = {"enum": ["auto", "live", "headless"], "ui": UI_ADVANCED,
                     "labels": {"auto": "Automatico", "live": "Ventana abierta", "headless": "Sin ventana"}}
_METASHAPE_QUALITY = {"enum": ["low", "medium", "high", "ultra"]}
_METASHAPE_TOOLS = (
    "call_metashape_method", "metashape_calibrate_reflectance", "metashape_create_project", "metashape_detect_markers",
    "metashape_export_bands", "metashape_export_index", "metashape_import_markers", "metashape_import_raster",
    "metashape_project_info", "metashape_quality", "metashape_run_stage", "metashape_run_workflow", "process_photos",
    "run_metashape_code",
)

ARC_CLASSIFICATION = {"enum": ["natural_breaks", "quantile", "equal_interval", "geometrical_interval", "standard_deviation"],
                      "labels": {"natural_breaks": "Cortes naturales (Jenks)", "quantile": "Cuantiles",
                                 "equal_interval": "Intervalos iguales", "geometrical_interval": "Intervalo geométrico",
                                 "standard_deviation": "Desviación estándar"}}

# Opciones cerradas que el esquema de la tool solo declara como texto. Cada lista repite la validacion o la
# documentacion de su servidor (servidor entre parentesis); un test comprueba que cada valor siga apareciendo ahi.
FIELD_CHOICES: dict[str, dict[str, dict[str, Any]]] = {
    "gee_run_code": {"lang": {"enum": ["py", "js"], "labels": {"py": "Python", "js": "JavaScript"}}},     # (gee)
    "classify_ground": {"engine": {"enum": ["auto", "pdal", "laspy"]},                                     # (lidar)
                        "pdal_method": {"enum": ["smrf", "pmf", "csf"]}},
    "generate_dem": {"surface": {"enum": ["dtm", "dsm"], "labels": {"dtm": "Terreno (DTM)", "dsm": "Superficie (DSM)"}}},
    "set_raster_style": {"mode": {"enum": ["rgb", "gray", "pseudocolor"],                                 # (qgis)
                                  "labels": {"rgb": "Color (RGB)", "gray": "Gris", "pseudocolor": "Rampa de color"}}},
    **{tool: {"orientation": {"enum": ["landscape", "portrait"],
                              "labels": {"landscape": "Horizontal", "portrait": "Vertical"}}}
       for tool in ("export_qgis_layout", "create_qgis_layout")},
    "set_vector_symbology": {"mode": {"enum": ["single", "categorized", "graduated"],
                                      "labels": {"single": "Símbolo único", "categorized": "Por categorías",
                                                 "graduated": "Graduado (rangos)"}},
                             "method": {"enum": ["quantile", "jenks", "equal", "pretty", "stddev"],
                                        "labels": {"quantile": "Cuantiles", "jenks": "Cortes naturales (Jenks)",
                                                   "equal": "Intervalos iguales", "pretty": "Cortes redondeados",
                                                   "stddev": "Desviación estándar"}}},
    "set_layer_symbology": {"mode": {"enum": ["single", "unique_values", "graduated"],                    # (arcgispro)
                                     "labels": {"single": "Símbolo único", "unique_values": "Valores únicos",
                                                "graduated": "Colores graduados"}},
                            "method": ARC_CLASSIFICATION},
    "set_raster_symbology": {"mode": {"enum": ["stretch", "classify", "unique_values", "rgb"],
                                      "labels": {"stretch": "Estirado (una banda)", "classify": "Clasificado",
                                                 "unique_values": "Valores únicos", "rgb": "Composición RGB"}},
                             "method": ARC_CLASSIFICATION,
                             "stretch_type": {"enum": ["percent_clip", "minimum_maximum", "standard_deviation",
                                                       "histogram_equalize", "none"],
                                              "labels": {"percent_clip": "Recorte por porcentaje",
                                                         "minimum_maximum": "Mínimo-máximo",
                                                         "standard_deviation": "Desviación estándar",
                                                         "histogram_equalize": "Ecualizar histograma",
                                                         "none": "Sin estirar"}}},
    "add_qgis_layout_item": {"item_type": {"enum": ["legend", "north_arrow", "scale_bar", "text", "table"],
                                           "labels": {"legend": "Leyenda", "north_arrow": "Flecha de norte",
                                                      "scale_bar": "Barra de escala", "text": "Texto",
                                                      "table": "Tabla de atributos"}}},
    "add_qgis_map_grid": {"grid_type": {"enum": ["measured", "graticule"],
                                        "labels": {"measured": "Grilla (CRS del mapa)", "graticule": "Gratícula (grados)"}},
                          "style": {"enum": ["lines", "crosses", "frame_only"],
                                    "labels": {"lines": "Líneas", "crosses": "Cruces", "frame_only": "Solo el borde"}},
                          "frame_style": {"enum": ["exterior_ticks", "interior_ticks", "interior_exterior_ticks", "zebra",
                                                   "line_border", "none"],
                                          "labels": {"exterior_ticks": "Marcas exteriores", "interior_ticks": "Marcas interiores",
                                                     "interior_exterior_ticks": "Marcas interiores y exteriores",
                                                     "zebra": "Cebra", "line_border": "Línea", "none": "Sin marco"}}},
    "show_message": {"level": {"enum": ["info", "warning", "error", "success"]}},
    "apply_cloud_mask": {"mask_type": {"enum": ["auto", "scl", "qa_pixel", "fmask"]}},                     # (remote_sensing)
    "load_layers_in_arcgis": {"mode": {"enum": ["auto", "live", "project"]}},                              # (arcgispro)

    "add_map_surround": {"surround_type": {"enum": ["legend", "north_arrow", "scale_bar", "table"]}},
    "add_map_grid": {"grid_type": {"enum": ["measured", "graticule"]}},
    "spatial_join": {"relationship": {"enum": ["ST_Intersects", "ST_Contains", "ST_Within", "ST_Touches",  # (postgis)
                                               "ST_Crosses"]}},
    "metashape_run_stage": {"stage": {"enum": ["add_photos", "align", "optimize", "depth_maps", "point_cloud", "mesh",
                                               "texture", "tiled_model", "dem", "orthomosaic", "classify_ground",
                                               "export"]},
                            "quality": _METASHAPE_QUALITY},                                                # (metashape)
    "process_photos": {"quality": _METASHAPE_QUALITY},
    "metashape_import_raster": {"raster_type": {"enum": ["orthomosaic", "dem"]}},
}
for _tool in _METASHAPE_TOOLS:
    FIELD_CHOICES.setdefault(_tool, {})["target"] = _METASHAPE_TARGET


# `bbox`: el usuario carga su poligono (shp, kml, kmz, gpkg, gdb...) y la receta calcula el rectangulo en WGS84
# (tools/recipe_data.polygon_bboxes); escribir los 4 numeros sigue valiendo.
POLYGON_BBOX = {"polygon": True, "description": "Área de interés: carga tu polígono (shp, kml, kmz, gpkg, gdb, "
                "geojson) o el resultado de otra caja; se usa su rectángulo en longitud/latitud. También puedes "
                "escribir [lon_mín, lat_mín, lon_máx, lat_máx]."}


# Pistas por caja (ademas de las listas fijas): `input` = dato de entrada (archivo, base o resultado de otra caja),
# `suggest` = ruta de salida que la caja propone al crearse ({id} = el id de la caja), ui y ayuda.
# Archivos que no son capas: el campo es una ruta con el explorador filtrado por su tipo (`file` = filtro).
def file_filter(label: str, patterns: str) -> str:
    """Filtro del explorador de archivos: el tipo pedido y, como alternativa, todos los archivos."""
    return f"{label}|{patterns}|Todos los archivos|*.*"


def _file(title: str, label: str, patterns: str) -> dict[str, Any]:
    return {"file": file_filter(label, patterns), "title": title}


OUT_DIR = "${workspace.path}/outputs/{id}"
OUT_TIF = "${workspace.path}/outputs/{id}.tif"
OUT_PNG = "${workspace.path}/outputs/{id}.png"
OUT_PDF = "${workspace.path}/outputs/{id}.pdf"
OUT_GPKG = "${workspace.path}/outputs/{id}.gpkg"
_ADV = {"ui": UI_ADVANCED}
# biblioteca_find: tipo de dato como lista (categorias de la Biblioteca y los subtipos mas buscados) y carpeta con
# el buscador de carpetas registradas.
_BIBLIOTECA_TYPES = {**{c: CATEGORY_LABELS.get(c, c.replace("_", " ").capitalize()) for c in BIBLIOTECA_CATEGORIES},
                     "grupos_fotos": "Vuelos de dron (carpetas de fotos con GPS)",
                     "elevacion": "Modelos de elevación (DEM)", "foto_gps": "Fotos con GPS"}
BIBLIOTECA_FIND_HINTS = {
    "texto": {"title": "Buscar por nombre", "description": "Palabras del nombre o de la ruta (todas deben aparecer)."},
    "tipo": {"title": "Tipo de dato", "enum": list(_BIBLIOTECA_TYPES), "labels": _BIBLIOTECA_TYPES},
    "bbox": {"title": "Zona (solo lo que la toca)"},
    "carpeta": {"title": "Carpeta de la Biblioteca", "lookup": "biblioteca_folder",
                "description": "Vacío = buscar en todas las carpetas."},
}
# Archivos de workflow que se pueden elegir en la caja workflow_run (se traducen a su nombre registrado).
WORKFLOW_FILE_FILTER = file_filter("Workflows", WORKFLOW_FILE_PATTERNS)
# workflow_run: `software` = programas del workflow elegido para los que se muestra el campo (el editor lo detecta
# del workflow; sin workflow elegido no se muestra). Retomar (from_step) es de la corrida, no de la caja.
_WF_RECIPE_SOFTWARE = ["qgis", "arcgis", "envi", "atlas"]
WORKFLOW_RUN_HINTS = {
    "name": {"lookup": "workflow_name", "title": "Workflow", "file": WORKFLOW_FILE_FILTER},
    "from_step": {"ui": UI_HIDDEN},
    "parameters": {"software": _WF_RECIPE_SOFTWARE, "title": "Valores de las entradas"},
    "project": {"software": ["metashape"], "title": "Proyecto (.psx)"},
    "target": {"software": ["metashape"], "ui": UI_ADVANCED},
    "fixed_calibration": {"software": ["metashape"], "ui": UI_ADVANCED},
    "tool": {"software": ["arcgis"], "ui": UI_ADVANCED},
    "output_dir": {"software": ["envi"], "ui": UI_ADVANCED},
}
# Capa abierta en QGIS: se toma de la caja que la cargo o la creo (LINK_FROM).
QGIS_LAYER = {"title": "Capa", "description": "La capa en QGIS: une esta caja a la que la cargó o la creó "
              "(load_layer_from_path, load_layers, load_postgis_layer, run_processing) y se toma sola."}
# Valores que resuelve QGIS con su propio catalogo (no estan en el codigo del servidor): rampas del estilo por defecto
# y tamanos de hoja de QgsPageSizeRegistry.
QGIS_RAMPS = ["Viridis", "Spectral", "RdYlGn", "RdYlBu", "Magma", "Inferno", "Plasma", "Turbo", "Greys", "Blues",
              "Greens", "Reds", "YlGn", "YlOrRd", "BrBG", "RdBu"]
QGIS_PAPERS = ["A4", "A3", "A2", "A1", "A0", "Letter", "Legal"]
# ArcGIS Pro: las salidas van a un solo GeoPackage del workspace (arcpy lo crea si falta) y el CRS es el del workspace.
OUT_ARCGIS = "${workspace.path}/outputs/arcgis.gpkg/{id}"
WORKSPACE_EPSG = "${workspace.epsg}"
_EPSG = {"suggest": WORKSPACE_EPSG, "title": "Sistema de coordenadas (EPSG)",
         "description": "Por defecto el del workspace; también un código EPSG, p. ej. 4326."}
_COLOR = {"color": True}
ARC_LAYER = {"title": "Capa (nombre en el mapa)",
             "description": "El nombre con que la cargaste en ArcGIS (load_layers_in_arcgis, layer_names)."}
ARC_LAYOUT_TOOLS = ("add_map_surround", "add_layout_text", "add_map_grid", "export_layout")
# Cajas de ArcGIS que dejan un dataset y el campo de su resultado con su ruta.
ARC_OUTPUT_SOURCES = {tool: "result.output_0" for tool in (
    "buffer_features", "clip_features", "project_features", "copy_dataset", "create_feature_class", "run_arcpy_tool")}
# Valores que resuelve arcpy (documentados en cada tool, no listados en el codigo del servidor).
ARC_GEOMETRY = {"enum": ["POLYGON", "POLYLINE", "POINT", "MULTIPOINT", "MULTIPATCH"]}
ARC_TRANSFORM = {"enum": ["POLYORDER1", "POLYORDER2", "POLYORDER3", "SPLINE", "ADJUST"],
                 "labels": {"POLYORDER1": "Afín (orden 1)", "POLYORDER2": "Orden 2", "POLYORDER3": "Orden 3",
                            "SPLINE": "Spline", "ADJUST": "Ajuste"}}
ARC_LAYOUT_FORMAT = {"enum": ["PDF", "PNG", "JPEG", "TIFF"]}
ARC_PAGE_UNITS = {"enum": ["Centimeters", "Millimeters", "Inches", "Points"],
                  "labels": {"Centimeters": "Centímetros", "Millimeters": "Milímetros", "Inches": "Pulgadas",
                             "Points": "Puntos"}}
# LiDAR: la nube entra como dato y la salida se propone (nube .laz o raster .tif).
OUT_LAZ = "${workspace.path}/outputs/{id}.laz"
LAS_CLOUD = {"input": True, "title": "Nube de puntos (.las / .laz)", "sources": ["file", "result", "value"],
             "filter": file_filter("Nubes de puntos", "*.las;*.laz")}
_LAS_TO_LAS = ("classify_noise", "classify_ground", "classify_vegetation", "classify_ml", "filter_points", "clip_points")
_LAS_TO_TIF = ("generate_dem", "canopy_height_model")
ASPRS = {"lookup": "asprs_class"}
# Metashape: el proyecto (.psx) pasa de una caja a la siguiente; el CRS es el del workspace.
METASHAPE_GEOIDS = {"enum": ["EGM2008", "EGM96"]}
METASHAPE_PHOTO_HEIGHT = {"enum": ["auto", "elipsoidal", "nivel_mar"],
                          "labels": {"auto": "Automática", "elipsoidal": "Elipsoidal", "nivel_mar": "Sobre el nivel del mar"}}
METASHAPE_PROJECT_USERS = ("metashape_import_raster", "metashape_run_stage", "metashape_run_workflow",
                           "metashape_import_markers", "metashape_detect_markers", "metashape_quality",
                           "metashape_calibrate_reflectance", "metashape_export_index", "metashape_export_bands")
_PSX = {"title": "Proyecto (.psx)", "description": "Se toma de la caja de Metashape conectada antes."}
_PHOTO_OPTS = {"crs_epsg": {"suggest": WORKSPACE_EPSG, "title": "Sistema de coordenadas (EPSG)"},
               "geoide": METASHAPE_GEOIDS, "altura_fotos": METASHAPE_PHOTO_HEIGHT}
# Earth Engine: `region` ya recibe el poligono del usuario; el bbox extra solo confunde.
GEE_REGION_TOOLS = ("gee_search", "gee_preview", "gee_run_code", "gee_export", "gee_validate_output")
_GEE_REGION = {"bbox": {"ui": UI_HIDDEN},
               "region_filter": {"title": "Polígono a usar (si el archivo tiene varios)",
                                 "description": "Texto del polígono, p. ej. el nombre del distrito."}}
# Bases de datos: la base y su tabla se eligen de las registradas.
SPATIAL_DB = {"lookup": "spatial_db", "title": "Base de datos"}
SPATIAL_TABLE = {"lookup": "spatial_table", "lookup_from": "db", "title": "Tabla"}
POSTGIS_CONN = {"lookup": "postgis_conn", "title": "Conexión PostGIS"}
_SQL = {"title": "Consulta SQL"}
POSTGIS_SERVER_TOOLS = ("spatial_buffer_search", "find_nearest_neighbors", "spatial_join", "cluster_points_dbscan",
                        "validate_and_fix_geometries", "reproject_geometry_column", "create_spatial_index",
                        "get_layer_extent", "get_geojson_layer")
QGIS_LAYER_TOOLS = ("get_raster_info", "get_layer_features", "set_raster_style", "set_vector_labels",
                    "set_vector_symbology", "zoom_to_layer")
# Cajas que trabajan sobre un layout de QGIS creado por create_qgis_layout (se encadenan por `layout_name`).
QGIS_LAYOUT_TOOLS = ("add_qgis_layout_item", "add_qgis_map_grid")
# Cajas de QGIS que dejan una capa en el proyecto y el campo de su resultado con el id de esa capa.
QGIS_LAYER_SOURCES = {"load_layer_from_path": "layer_id", "load_postgis_layer": "layer_id",
                      "load_layers": "loaded.0.layer_id", "run_processing": "loaded_layers.0.layer_id"}
FIELD_HINTS: dict[str, dict[str, dict[str, Any]]] = {
    # QGIS
    **{tool: {"layer_id": QGIS_LAYER} for tool in QGIS_LAYER_TOOLS},
    "load_layer_from_path": {"path": {"input": True, "title": "Archivo"},
                             "name": {"suggest": "{id}", "title": "Nombre de la capa"}},
    "load_postgis_layer": {"connection": {"lookup": "postgis_conn", "title": "Conexión PostGIS"},
                           "table": {"lookup": "postgis_table", "lookup_from": "connection", "title": "Tabla"},
                           "schema": {"suggest": "public", "title": "Esquema"}, "geom_column": _ADV,
                           "key_column": _ADV, "sql": {**_ADV, "title": "Filtro SQL"}},
    "export_map_image": {"path": {"suggest": OUT_PNG, "title": "Guardar la imagen en"}},
    "export_qgis_layout": {"path": {"suggest": OUT_PDF, "title": "Guardar el mapa en (.pdf, .png, .jpg)"},
                           "dpi": _ADV, "layer_ids": {"title": "Capas a encuadrar"}, "paper": {"enum": QGIS_PAPERS}},
    "set_raster_style": {"layer_id": QGIS_LAYER, "color_ramp": {"enum": QGIS_RAMPS}},
    "set_vector_symbology": {"layer_id": QGIS_LAYER, "color_ramp": {"enum": QGIS_RAMPS},
                             "qml_path": {**_file("Estilo (.qml)", "Estilo de QGIS", "*.qml"), "ui": UI_ADVANCED},
                             "value_colors": {**_ADV, "title": "Colores por valor"}, "opacity": _ADV,
                             "outline_color": _ADV},
    "create_qgis_layout": {"paper": {"enum": QGIS_PAPERS}, "layer_ids": {"title": "Capas del mapa"}},
    "add_qgis_layout_item": {"layer_id": {**QGIS_LAYER, "title": "Capa de la tabla"}, "map_item": _ADV,
                             **{k: _ADV for k in ("x", "y", "width", "height", "max_rows", "halo")}},
    "add_qgis_map_grid": {"interval": {"title": "Separación de la grilla",
                                       "description": "En unidades del mapa (metros en UTM) o en grados si es gratícula."},
                          "grid_name": _ADV, "map_item": _ADV, "font_size": _ADV},
    "export_layers_to_gpkg": {"gpkg_path": {"suggest": OUT_GPKG, "title": "GeoPackage de salida"}},
    "save_project": {"path": {"output": True, "title": "Guardar como (opcional)",
                              "description": "Vacío = guarda encima del proyecto abierto. Para uno nuevo: "
                                             "${workspace.path}/proyecto.qgz."}},
    "qgis_run_model": {"model_path": _file("Modelo (.model3)", "Modelo de QGIS", "*.model3")},
    "get_layer_features": {"layer_id": QGIS_LAYER, "include_geometry": _ADV,
                           "filter_expression": {"title": "Filtro (expresión de QGIS)"}},
    # Earth Engine
    **{tool: dict(_GEE_REGION) for tool in GEE_REGION_TOOLS},
    "gee_download_export": {"output_dir": _ADV},
    "gee_validate_output": {**_GEE_REGION, "path": {"input": True, "title": "Resultado a revisar"}},
    "gee_export": {**_GEE_REGION, "name": {"title": "Nombre del archivo"}},
    # Bases de datos
    **{tool: {"db": SPATIAL_DB, "table": SPATIAL_TABLE} for tool in ("spatial_db_extent", "spatial_db_create_index")},
    "spatial_db_query": {"db": SPATIAL_DB, "sql": _SQL, "params": _ADV, "attach": _ADV},
    "spatial_db_write": {"db": SPATIAL_DB, "sql": _SQL},
    "db_create": {"format": {"enum": ["gpkg", "spatialite", "gdb"],
                             "labels": {"gpkg": "GeoPackage", "spatialite": "SpatiaLite", "gdb": "Geodatabase (.gdb)"}}},
    "db_save_layers": {"db": {"title": "Base de destino", "description": "Únela a una caja db_create y se toma sola."},
                       "layers": {"title": "Capas a guardar"}},
    "geometry_preflight": {"conn": POSTGIS_CONN, "db": SPATIAL_DB, "geom_column": _ADV, "tabla_completa": _ADV},
    "postgis_conn_query": {"conn": POSTGIS_CONN, "sql": _SQL},
    "db_migrate": {"source": {"lookup": "any_db", "title": "Base de origen"},
                   "target": {"lookup": "postgis_conn", "title": "Destino (conexión PostGIS o un .gpkg)"},
                   "dry_run": {"title": "Solo mostrar el plan (no escribe)"},
                   **{k: _ADV for k in ("where", "columns", "source_schema", "detalle_columnas", "limit_rows",
                                        "enable_rls", "install_postgis")}},
    **{tool: {"geom_column": _ADV, "input_srid": _ADV, "include_geometry": _ADV, "schema": _ADV}
       for tool in POSTGIS_SERVER_TOOLS},
    "biblioteca_find": BIBLIOTECA_FIND_HINTS,
    # Scripts, workflows y RustGIS
    "run_arcpy_code": {"mode": {"title": "Dónde ejecutar", "labels": {
                           "auto": "Automático (en ArcGIS Pro si está abierto)", "live": "En ArcGIS Pro abierto",
                           "headless": "Sin ventana"}},
                       "project": {**_file("Proyecto (.aprx, solo sin ventana)", "Proyecto de ArcGIS Pro", "*.aprx"),
                                   "ui": UI_ADVANCED},
                       "args": {"title": "Datos para el código (ARGS)"}},
    "run_generated_script": {"script_id": {"lookup": "generated_script", "title": "Script validado",
                                           "file": file_filter("Script de Python", f"*{SCRIPT_SUFFIX}")}, "env": _ADV,
                             "server": _ADV},
    "workflow_run": WORKFLOW_RUN_HINTS,
    "rustgis_read_features": {"layer": {"title": "Capa de RustGIS"}, "selected": _ADV},
    # Metashape
    **{tool: {"project": _PSX, "chunk": _ADV, "options": _ADV} for tool in METASHAPE_PROJECT_USERS},
    "metashape_create_project": {"path": {"suggest": "${workspace.path}/{id}.psx", "title": "Proyecto nuevo (.psx)"},
                                 "crs_epsg": _PHOTO_OPTS["crs_epsg"], "chunk_label": _ADV},
    "metashape_open_project": {"path": _file("Proyecto (.psx)", "Proyecto de Metashape", "*.psx")},
    "metashape_import_raster": {"path": {"input": True, "title": "Ráster a importar"}, "project": _PSX,
                                "chunk": _ADV, "options": _ADV, "crs_epsg": _PHOTO_OPTS["crs_epsg"], "chunk_label": _ADV},
    "metashape_run_stage": {"project": _PSX, "chunk": _ADV, "options": _ADV, **_PHOTO_OPTS,
                            "path": {"title": "Exportar a (solo en la etapa export)"}},
    "process_photos": {"output_dir": {"suggest": OUT_DIR}, "photos_dir": {"title": "Carpeta de fotos"}, **_PHOTO_OPTS},
    "metashape_run_workflow": {"workflow": _file("Batch Process (.xml) o su nombre", "Batch Process", "*.xml"), "project": _PSX,
                               "chunk": _ADV, "desde_paso": {"ui": UI_HIDDEN},
                               **{k: {"ui": UI_HIDDEN} for k in ("solo_validar", "forzar")}},
    "metashape_import_markers": {"path": _file("Puntos de control (CSV)", "Puntos de control", "*.csv;*.txt"), "project": _PSX,
                                 "chunk": _ADV, "crs_epsg": _PHOTO_OPTS["crs_epsg"],
                                 **{k: _ADV for k in ("columns", "delimiter", "skip_rows")}},
    "metashape_export_index": {"path": {"suggest": OUT_TIF}, "project": _PSX, "chunk": _ADV, "options": _ADV},
    "metashape_export_bands": {"path": {"suggest": OUT_TIF}, "project": _PSX, "chunk": _ADV, "options": _ADV},
    # ODM
    "start_reconstruction": {"images_dir": {"title": "Carpeta de fotos"}},
    "download_outputs": {"output_dir": {"suggest": OUT_DIR}},
    # ENVI
    "run_envi_task": {"output_dir": {"suggest": OUT_DIR}, "show": _ADV},
    "envi_run_model": {"model": _file("Modelo (.model)", "Modelo de ENVI", "*.model"), "output_dir": {"suggest": OUT_DIR},
                       "show": _ADV},
    "prepare_landsat_for_envi": {"mtl_path": _file("Metadatos de la escena (MTL)", "Metadatos Landsat", "*_MTL.txt;*_MTL.xml;*.txt;*.xml")},
    "envi_display": {"paths": {"title": "Rásters a mostrar"}},
    # LiDAR
    **{tool: {"input_path": LAS_CLOUD, "output_path": {"suggest": OUT_LAZ}} for tool in _LAS_TO_LAS},
    **{tool: {"input_path": LAS_CLOUD, "output_path": {"suggest": OUT_TIF}} for tool in _LAS_TO_TIF},
    "las_info": {"path": LAS_CLOUD},
    "point_density": {"path": LAS_CLOUD, "allow_geographic": _ADV},
    "classify_ground": {"input_path": LAS_CLOUD, "output_path": {"suggest": OUT_LAZ}, "allow_geographic": _ADV,
                        **{k: _ADV for k in ("pdal_slope", "pdal_window", "pdal_threshold", "pdal_scalar")}},
    "filter_points": {"input_path": LAS_CLOUD, "output_path": {"suggest": OUT_LAZ},
                      "keep_classifications": {**ASPRS, "title": "Clases a conservar"},
                      "remove_classifications": {**ASPRS, "title": "Clases a quitar"},
                      **{k: _ADV for k in ("sor_k", "sor_std_ratio")}},
    "clip_points": {"input_path": LAS_CLOUD, "output_path": {"suggest": OUT_LAZ},
                    "bbox": {"description": "Área: carga tu polígono (shp, kml, kmz, gpkg, gdb, geojson) o el "
                                            "resultado de otra caja; se usa su rectángulo en el CRS de la nube."}},
    "classify_ml": {"input_path": LAS_CLOUD, "output_path": {"suggest": OUT_LAZ},
                    "model": {"lookup": "lidar_model", "title": "Modelo entrenado"}, "save_model": _ADV},
    # ArcGIS Pro
    **{tool: {"in_path": {"input": True}, "out_path": {"suggest": OUT_ARCGIS}}
       for tool in ("buffer_features", "clip_features", "project_features", "copy_dataset")},
    "buffer_features": {"in_path": {"input": True}, "out_path": {"suggest": OUT_ARCGIS},
                        "distance": {"title": "Distancia", "description": "Con su unidad, p. ej. 500 Meters o 1 Kilometers."}},
    "clip_features": {"in_path": {"input": True}, "out_path": {"suggest": OUT_ARCGIS},
                      "clip_path": {"input": True, "title": "Recortar con"}},
    "project_features": {"in_path": {"input": True}, "out_path": {"suggest": OUT_ARCGIS}, "out_coor_system": _EPSG},
    "create_feature_class": {"out_path": {"suggest": OUT_ARCGIS}, "spatial_reference": _EPSG,
                             "geometry_type": ARC_GEOMETRY},
    "define_raster_projection": {"raster_path": {"input": True}, "spatial_reference": _EPSG},
    "georeference_raster": {"in_path": {"input": True}, "out_path": {"suggest": OUT_TIF}, "spatial_reference": _EPSG,
                            "transform_type": ARC_TRANSFORM},
    "load_layers_in_arcgis": {"data_paths": {"title": "Capas a cargar"}, "layer_names": {"title": "Nombres en el mapa"},
                              "project_path": _ADV, "map_name": _ADV, "open_in_pro": _ADV},
    "set_layer_symbology": {"layer": ARC_LAYER, "fill_color": {**_COLOR, "title": "Relleno"},
                            "outline_color": {**_COLOR, "title": "Borde"}, "map_name": _ADV,
                            "field_colors": {**_ADV, "title": "Colores por valor"}, "breaks": _ADV, "invert": _ADV},
    "set_raster_symbology": {"layer": ARC_LAYER, "map_name": _ADV, "min_percent": _ADV, "max_percent": _ADV,
                             "std_devs": _ADV, "breaks": _ADV, "invert": _ADV,
                             "value_colors": {**_ADV, "title": "Colores por valor"}},
    "set_layer_labels": {"layer": ARC_LAYER, "text_color": {**_COLOR, "title": "Color del texto"},
                         "halo_color": {**_COLOR, **_ADV}, "halo_size": _ADV, "map_name": _ADV},
    "zoom_to_layer_arcgis": {"layer": ARC_LAYER, "map_name": _ADV},
    "create_arcgis_layout": {"map_name": _ADV, "page_units": ARC_PAGE_UNITS},
    "add_map_surround": {"map_name": _ADV, "map_frame": _ADV, "x": _ADV, "y": _ADV, "width": _ADV, "height": _ADV},
    "add_layout_text": {"text_color": {**_COLOR, "title": "Color del texto"}, "halo_color": {**_COLOR, **_ADV},
                        "halo_size": _ADV, "x": _ADV, "y": _ADV},
    "add_map_grid": {"grid_name": _ADV, "map_frame": _ADV,
                     "grid_spacing": {"title": "Separación de la grilla", "description": "En unidades del mapa (metros en UTM)."}},
    "save_arcgis_project": {"project_path": {"suggest": "${workspace.path}/{id}.aprx", "title": "Guardar el proyecto en"}},
    "export_layout": {"project_path": _file("Proyecto (.aprx)", "Proyecto de ArcGIS", "*.aprx"), "out_path": {"suggest": OUT_PDF},
                      "out_format": ARC_LAYOUT_FORMAT},
    "repair_data_sources": {"project_path": _file("Proyecto (.aprx)", "Proyecto de ArcGIS", "*.aprx")},
    "arcgis_run_model": {"toolbox": _file("Caja de herramientas (.atbx / .tbx)", "Caja de ArcGIS", "*.atbx;*.tbx")},
    "run_arcpy_tool": {"path_params": _ADV, "extensions": _ADV},
    # remote_sensing
    "search_stac": {"assets": {"title": "Bandas que vas a usar",
                               "description": "Elige las bandas (red, nir, scl...): las cajas siguientes bajan solo "
                                              "esas. Vacío = todas."}},
    "download_scene": {"output_dir": {"suggest": OUT_DIR}, "max_gb": {"ui": UI_ADVANCED},
                       "assets": {"title": "Bandas a descargar",
                                  "description": "Las bandas que bajas, con su metadata. Vacío = la escena completa."}},
    "download_assets": {"output_dir": {"suggest": OUT_DIR}, "bbox_crs": {"ui": UI_HIDDEN}},
    "clip_raster": {"output_path": {"suggest": OUT_TIF}, "bbox_crs": {"ui": UI_HIDDEN}},
    "merge_rasters": {"output_path": {"suggest": OUT_TIF}},
    "apply_cloud_mask": {"output_path": {"suggest": OUT_TIF}, "mask_classes": {"ui": UI_ADVANCED},
                         "band_path": {"input": True},
                         "scl_path": {"input": True, "title": "Capa de calidad",
                                      "description": "SCL de Sentinel-2, QA_PIXEL de Landsat o Fmask de HLS: la "
                                                     "descargas junto con la banda."}},
}
# Resultados con un nombre que depende de la configuracion: una ruta por banda. El editor los nombra con las bandas
# de la busqueda STAC de la que toma los datos ({band} = red, qa_pixel...).
BAND_OUTPUTS: dict[str, str] = {"download_assets": "assets.{band}.output_path", "download_scene": "bands.{band}"}
# Cajas cuyo algoritmo decide sus salidas: una ruta por cada salida del algoritmo elegido ({name} = OUTPUT...).
ALGORITHM_OUTPUTS: dict[str, str] = {"run_processing": "output.{name}", "run_envi_task": "outputs.{name}"}
# Al unir una caja con la siguiente: que campo de la siguiente toma que resultado de la anterior.
# {caja destino: {caja origen: {campo destino: campo del resultado}}}
LINK_FROM: dict[str, dict[str, dict[str, str]]] = {
    **{tool: {src: {"layer_id": field} for src, field in QGIS_LAYER_SOURCES.items()} for tool in QGIS_LAYER_TOOLS},
    "create_qgis_layout": {src: {"layer_ids": field} for src, field in QGIS_LAYER_SOURCES.items()},
    **{tool: {src: {"layout_name": "=layout_name"} for src in ("create_qgis_layout", *QGIS_LAYOUT_TOOLS)}
       for tool in QGIS_LAYOUT_TOOLS},
    "export_qgis_layout": {**{src: {"layer_ids": field} for src, field in QGIS_LAYER_SOURCES.items()},
                           **{src: {"layout_name": "=layout_name"} for src in ("create_qgis_layout", *QGIS_LAYOUT_TOOLS)}},
    # Metashape: el proyecto de la caja anterior (de crear/abrir: su `path`; de las demas: su `project`).
    **{tool: {**{src: {"project": "=path"} for src in ("metashape_create_project", "metashape_open_project")},
              **{src: {"project": "=project"} for src in METASHAPE_PROJECT_USERS}}
       for tool in METASHAPE_PROJECT_USERS},
    # ODM: la tarea lanzada por start_reconstruction.
    "download_outputs": {"start_reconstruction": {"task_id": "task_id"}},
    # Earth Engine: bajar la exportacion a Drive de la caja anterior y revisar el archivo bajado.
    "gee_download_export": {"gee_run_code": {"task_id": "export.task_id"}, "gee_export": {"task_id": "task_id"}},
    "gee_validate_output": {"gee_export": {"path": "output_path"}, "gee_download_export": {"path": "files.0.output_path"},
                            "gee_run_code": {"path": "export.output_path"}},
    # Bases: la base que creo db_create (o donde se guardaron las capas).
    "db_save_layers": {"db_create": {"db": "path"}},
    "db_migrate": {"db_create": {"source": "db"}, "db_save_layers": {"source": "db"}},
    "rustgis_read_features": {src: {"layer": "layersAdded.0"} for src in ("rustgis_run_tool", "rustgis_run_command")},
    # ENVI: el MTL de una escena bajada completa; mostrar la salida de una tarea o un modelo.
    "prepare_landsat_for_envi": {"download_scene": {"mtl_path": "mtl_path"}},
    "envi_display": {"run_envi_task": {"paths": "outputs.output_raster.path"}, "prepare_landsat_for_envi": {"paths": "mtl_path"}},
    # ArcGIS: lo que creo la caja anterior; el layout y el proyecto se copian de la caja anterior ("=" = su valor).
    **{tool: {src: {"in_path": field} for src, field in ARC_OUTPUT_SOURCES.items()}
       for tool in ("buffer_features", "clip_features", "project_features", "copy_dataset")},
    "load_layers_in_arcgis": {src: {"data_paths": field} for src, field in ARC_OUTPUT_SOURCES.items()},
    **{tool: {src: {"layout_name": "=layout_name"} for src in ("create_arcgis_layout", *ARC_LAYOUT_TOOLS)}
       for tool in ARC_LAYOUT_TOOLS},
    "export_layout": {**{src: {"layout_name": "=layout_name"} for src in ("create_arcgis_layout", *ARC_LAYOUT_TOOLS)},
                      "save_arcgis_project": {"project_path": "=project_path"}},
    "download_assets": {"search_stac": {"assets": "items.0.assets"}},
    "download_scene": {"search_stac": {"item_id": "items.0.id", "collection": "items.0.collection"}},
}


def _auto_title(field: str) -> str:
    """Titulo que los esquemas generados ponen solos a partir del nombre del parametro (in_path -> "In Path")."""
    return field.replace("_", " ").title()


def field_ui(tool: str, field: str, spec: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Pistas de presentacion de UN campo: ui (hidden/advanced/code), link (all/inputs/none), enum y labels."""
    out = {**spec, **(POLYGON_BBOX if field == "bbox" else {}), **(FIELD_CHOICES.get(tool, {}).get(field) or {}),
           **(FIELD_HINTS.get(tool, {}).get(field) or {}), **(extra or {})}
    # Un titulo del catalogo gana; el que el esquema genera solo del nombre ("In Path") se reemplaza por el español.
    if out.get("title") in (None, "", _auto_title(field)) and (title := title_of(tool, field)):
        out["title"] = title
    if out.get("suggest"):                       # ruta propuesta = una salida: se escribe, no se elige como dato
        out.setdefault("output", True)
    if field in HIDDEN_FIELDS:
        out["ui"] = UI_HIDDEN
    elif field == "code" and tool in _CODE_FIELD_TOOLS:
        out["ui"] = UI_CODE
    elif field in ADVANCED_FIELDS:
        out.setdefault("ui", UI_ADVANCED)
    if out.get("ui") == UI_CODE:
        out["link"] = LINK_NONE
    elif "enum" in out or spec.get("type") == "boolean":
        out["link"] = LINK_INPUTS                # una opcion cerrada puede preguntarse al ejecutar, no venir de una caja
    else:
        out.setdefault("link", LINK_ALL)
    return out


def with_field_ui(tool: str, schema: dict[str, Any], extra: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """El esquema de la tool con las pistas de presentacion de cada campo (`extra`: las del catalogo de GEE)."""
    props = {name: field_ui(tool, name, spec, (extra or {}).get(name)) for name, spec in (schema.get("properties") or {}).items()}
    for name in schema.get("required") or []:              # lo obligatorio se ve siempre: nunca en Avanzado
        if name in props and props[name].get("ui") == UI_ADVANCED:
            props[name] = {k: v for k, v in props[name].items() if k != "ui"}
    hidden = {name for name, spec in props.items() if spec.get("ui") == UI_HIDDEN}
    return {**schema, "properties": props, "required": [r for r in schema.get("required") or [] if r not in hidden]}
