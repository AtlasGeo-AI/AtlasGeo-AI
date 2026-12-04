# ==============================================================================
# SCRIPT_ID: tools_capabilities
# DESCRIPTION: Catalogo de capacidades (F4): mapea tareas GIS/teledeteccion
#   comunes -> la herramienta MCP que las resuelve SIN que el LLM programe, y
#   mide la cobertura real escaneando (AST, sin arrancar nada) las tools que
#   exponen los servidores builtin. Sirve a) al LLM, para encontrar la tool
#   correcta en una sola llamada (find_tool_for_task) y b) al desarrollador,
#   como hoja de ruta: las tareas sin tool aparecen como "gap".
# INPUTS: {"query": "str tarea en lenguaje natural", "domain": "str opcional"}
# OUTPUTS: {"matches": "list[dict]", "coverage": "dict por dominio", "gaps": "list[dict]"}
# DEPENDENCIES: [ast, atlasgeo_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import re
import unicodedata
from pathlib import Path
from collections.abc import Callable
from typing import Any

# (dominio, tarea, palabras clave, mcp, tool, pista de uso)
# mcp/tool = None cuando todavia no existe (gap conocido). "hint" describe cómo
# invocarla (p. ej. el id del algoritmo para run_processing).
_T = tuple[str, str, tuple[str, ...], str | None, str | None, str]

CATALOG: tuple[_T, ...] = (
    # --- QGIS: vectorial (todo pasa por run_processing con el id del algoritmo)
    ("vectorial", "Reproyectar una capa vectorial", ("reproyectar", "reproject", "crs", "epsg", "vector"), "qgis", "run_processing", "algoritmo native:reprojectlayer"),
    ("vectorial", "Crear buffer alrededor de geometrías", ("buffer", "area de influencia", "zona de amortiguamiento"), "qgis", "run_processing", "algoritmo native:buffer"),
    ("vectorial", "Recortar una capa con otra (clip)", ("recortar", "clip", "cortar", "mascara"), "qgis", "run_processing", "algoritmo native:clip"),
    ("vectorial", "Intersectar capas vectoriales", ("interseccion", "intersect", "solapar"), "qgis", "run_processing", "algoritmo native:intersection"),
    ("vectorial", "Unir atributos por localización espacial", ("unir", "join", "spatial join", "atributos", "localizacion"), "qgis", "run_processing", "algoritmo native:joinattributesbylocation"),
    ("vectorial", "Disolver polígonos por atributo", ("disolver", "dissolve", "agrupar"), "qgis", "run_processing", "algoritmo native:dissolve"),
    ("vectorial", "Reparar geometrías inválidas", ("reparar", "invalida", "fix", "geometria", "topologia"), "qgis", "run_processing", "algoritmo native:fixgeometries"),
    ("vectorial", "Estadísticas zonales de un raster sobre polígonos", ("zonal", "estadisticas", "media", "poligonos", "raster"), "qgis", "run_processing", "algoritmo native:zonalstatisticsfb"),
    ("vectorial", "Encontrar el algoritmo de geoprocesamiento adecuado", ("algoritmo", "buscar", "procesamiento", "herramienta"), "qgis", "search_geoprocessing_tools", "luego get_algorithm_details y run_processing"),
    # --- QGIS: raster
    ("raster", "Reproyectar un raster", ("reproyectar", "raster", "warp", "crs"), "qgis", "run_processing", "algoritmo gdal:warpreproject"),
    ("raster", "Recortar un raster con una máscara/polígono", ("recortar", "raster", "mascara", "clip"), "qgis", "run_processing", "algoritmo gdal:cliprasterbymasklayer"),
    ("raster", "Recortar un raster por rectángulo (bbox) o descargar solo un área", ("recortar", "bbox", "ventana", "raster", "area de interes"), "remote_sensing", "clip_raster", "bbox en WGS84; admite URL COG"),
    ("raster", "Calculadora raster / álgebra de mapas", ("calculadora", "algebra", "raster", "expresion"), "qgis", "run_processing", "algoritmo gdal:rastercalculator"),
    ("raster", "Calcular pendiente de un DEM", ("pendiente", "slope", "dem"), "qgis", "run_processing", "algoritmo gdal:slope"),
    ("raster", "Generar sombreado (hillshade) de un DEM", ("sombreado", "hillshade", "dem", "relieve"), "qgis", "run_processing", "algoritmo gdal:hillshade"),
    ("raster", "Generar curvas de nivel desde un DEM", ("curvas de nivel", "contour", "isolineas", "dem"), "qgis", "run_processing", "algoritmo gdal:contour"),
    ("raster", "Mosaicar varios rasters", ("mosaico", "merge", "unir rasters"), "qgis", "run_processing", "algoritmo gdal:merge"),
    ("raster", "Convertir raster a polígonos", ("poligonizar", "polygonize", "vectorizar"), "qgis", "run_processing", "algoritmo gdal:polygonize"),
    ("raster", "Convertir vector a raster", ("rasterizar", "rasterize"), "qgis", "run_processing", "algoritmo gdal:rasterize"),
    # --- QGIS: proyecto y cartografía
    ("cartografia", "Ver capas y contexto del proyecto QGIS abierto", ("proyecto", "capas", "contexto", "qgis"), "qgis", "get_project_context", ""),
    ("cartografia", "Cargar una capa al proyecto QGIS", ("cargar", "abrir capa", "agregar capa"), "qgis", "load_layer_from_path", ""),
    ("cartografia", "Guardar el proyecto QGIS", ("guardar proyecto",), "qgis", "save_project", ""),
    ("cartografia", "Exportar un mapa/layout de QGIS a PDF o imagen", ("exportar mapa", "layout", "composicion", "pdf", "lamina"), "qgis", "export_qgis_layout", ""),
    ("cartografia", "Etiquetar una capa vectorial de QGIS", ("etiquetas", "etiquetar", "labels", "rotulos"), "qgis", "set_vector_labels", ""),
    ("cartografia", "Simbología de una capa vectorial de QGIS (color único, categorías, graduada o .qml)", ("simbologia", "colores", "categorias", "graduado", "estilo", "qml", "colorear"), "qgis", "set_vector_symbology", ""),
    ("cartografia", "Crear un layout de impresión editable en QGIS", ("layout", "composicion", "lamina", "plano", "diseño de mapa"), "qgis", "create_qgis_layout", "luego add_qgis_layout_item, add_qgis_map_grid y export_qgis_layout(layout_name)"),
    ("cartografia", "Agregar leyenda, norte, escala, texto o tabla a un layout de QGIS", ("leyenda", "norte", "flecha de norte", "barra de escala", "texto", "tabla"), "qgis", "add_qgis_layout_item", ""),
    ("cartografia", "Agregar grilla de coordenadas o gratícula a un layout de QGIS", ("grilla", "cuadricula", "graticula", "coordenadas", "malla"), "qgis", "add_qgis_map_grid", ""),
    ("cartografia", "Guardar varios vectores finales como capas de UN solo GeoPackage", ("un solo gpkg", "varias capas geopackage", "guardar vectores", "gpkg unico"), "qgis", "export_layers_to_gpkg", "los pasos intermedios van como TEMPORARY_OUTPUT"),
    ("cartografia", "Exportar una capa vectorial de QGIS a archivo (gpkg, shp, geojson, csv, kml)", ("exportar capa", "guardar capa", "exportar vector", "guardar como"), "qgis", "run_processing", ""),
    ("cartografia", "Exportar un layout de ArcGIS Pro", ("exportar", "layout", "arcgis", "lamina"), "arcgispro", "export_layout", ""),
    # --- ArcGIS Pro
    ("arcgis", "Guardar varios vectores finales como capas de UN solo GeoPackage en ArcGIS Pro", ("un solo gpkg", "varias capas geopackage", "guardar vectores", "gpkg unico"), "arcgispro", "export_layers_to_gpkg", "los intermedios van al workspace memory"),
    ("arcgis", "Ejecutar cualquier herramienta de geoprocesamiento arcpy", ("arcpy", "arcgis", "geoprocesamiento", "herramienta"), "arcgispro", "run_arcpy_tool", "usa list_arcpy_toolboxes para descubrir nombres"),
    ("arcgis", "Buffer en ArcGIS Pro", ("buffer", "arcgis"), "arcgispro", "buffer_features", ""),
    ("arcgis", "Clip en ArcGIS Pro", ("clip", "recortar", "arcgis"), "arcgispro", "clip_features", ""),
    ("arcgis", "Reproyectar en ArcGIS Pro", ("reproyectar", "arcgis", "project"), "arcgispro", "project_features", ""),
    ("arcgis", "Listar capas de un mapa de ArcGIS Pro", ("capas", "mapa", "arcgis"), "arcgispro", "list_map_layers", ""),
    # --- LiDAR
    ("lidar", "Inspeccionar una nube LAS/LAZ (puntos, clases, CRS, bounds)", ("las", "laz", "informacion", "metadatos", "nube de puntos"), "lidar", "las_info", ""),
    ("lidar", "Clasificar el suelo de una nube de puntos", ("clasificar", "suelo", "ground", "smrf"), "lidar", "classify_ground", ""),
    ("lidar", "Clasificar una nube LiDAR con machine learning (suelo, vegetación, edificios, ruido) sin calibrar umbrales", ("clasificar", "machine learning", "ml", "edificios", "vegetacion", "automatico"), "lidar", "classify_ml", "model='auto'|nombre"),
    ("lidar", "Entrenar un modelo de clasificación LiDAR con nubes ya clasificadas", ("entrenar", "modelo", "machine learning", "supervisado"), "lidar", "train_lidar_model", ""),
    ("lidar", "Generar DTM o DSM desde una nube LAS/LAZ", ("dtm", "dsm", "dem", "modelo de elevacion", "terreno"), "lidar", "generate_dem", "surface='dtm'|'dsm'"),
    ("lidar", "Modelo de altura del dosel (CHM) y cobertura vegetal", ("chm", "altura", "dosel", "vegetacion", "arboles", "canopy"), "lidar", "canopy_height_model", "requiere suelo clasificado"),
    ("lidar", "Densidad de puntos por m2", ("densidad", "puntos", "calidad"), "lidar", "point_density", ""),
    ("lidar", "Filtrar puntos (clase, altura, outliers)", ("filtrar", "ruido", "outliers", "limpiar"), "lidar", "filter_points", ""),
    ("lidar", "Recortar una nube de puntos por rectángulo", ("recortar", "clip", "nube", "bbox"), "lidar", "clip_points", ""),
    ("lidar", "Previsualizar una nube de puntos", ("previsualizar", "preview", "ver nube"), "lidar", "las_preview", ""),
    # --- Teledetección
    ("teledeteccion", "Buscar escenas Sentinel-2/Landsat/MODIS por área, fecha y nubes", ("buscar", "escenas", "sentinel", "landsat", "modis", "stac", "imagenes"), "remote_sensing", "search_stac", "stac_url: earth-search (default) o planetary-computer (MODIS, Landsat L1, Sentinel-3/5P, HLS)"),
    ("teledeteccion", "Listar colecciones de un catálogo STAC (MODIS, Landsat, DEM...)", ("colecciones", "catalogo", "stac", "modis", "que imagenes hay"), "remote_sensing", "list_stac_collections", "elige el collection de search_stac"),
    ("teledeteccion", "Descargar bandas de una escena recortadas al área de interés", ("descargar", "bandas", "sentinel", "assets"), "remote_sensing", "download_assets", "assets salen de search_stac"),
    ("teledeteccion", "Calcular NDVI, NDWI, NBR, EVI, SAVI, NDRE...", ("ndvi", "ndwi", "nbr", "evi", "savi", "indice espectral", "vegetacion", "agua", "incendio"), "qgis", "run_processing", "algoritmo gdal:rastercalculator (o la calculadora ráster del GIS del usuario); pasa a reflectancia con scale/offset de asset_info y sigue la skill teledeteccion-optica-preproceso-indices"),
    ("teledeteccion", "Descargar la escena completa con sus metadatos para calibrarla/corregirla en ENVI (nivel 1)", ("escena completa", "metadatos", "mtl", "calibracion", "radiometrica", "atmosferica", "nivel 1", "l1", "grd", "original"), "remote_sensing", "download_scene", "item_id y collection salen de search_stac; luego ENVI"),
    ("teledeteccion", "Unir (mosaico) escenas/tiles de la misma banda o índice", ("mosaico", "unir", "merge", "tiles", "dos escenas"), "remote_sensing", "merge_rasters", "úsalo cuando el área cruza dos tiles"),
    ("teledeteccion", "Detectar cambios entre dos fechas (deforestación, pérdida/ganancia)", ("cambios", "deforestacion", "multitemporal", "diferencia", "antes y despues"), "qgis", "run_processing", "algoritmo gdal:rastercalculator con la diferencia después − antes del mismo índice y misma grilla; umbral y validación en la skill teledeteccion-series-temporales-cambios"),
    ("teledeteccion", "Enmascarar nubes y sombras (Sentinel-2 SCL, Landsat QA_PIXEL, HLS Fmask)", ("nubes", "mascara de nubes", "sombras", "scl", "qa_pixel", "fmask", "enmascarar"), "remote_sensing", "apply_cloud_mask", "descarga la capa de calidad (scl/qa_pixel/Fmask) con download_assets"),
    ("teledeteccion", "Procesar en la nube de Google (GEE): composite sin nubes, índice, clasificación o cualquier análisis de un área", ("gee", "earth engine", "google", "nube", "composite", "mediana", "indice", "serie de tiempo", "tendencia", "area grande", "modis"), "gee", "gee_run_code", "primero gee_status y gee_catalog; escribe el análisis (índices, series de tiempo...) en el código y deja el resultado en EXPORT para gee_preview/gee_export"),
    ("teledeteccion", "Ver un resultado de GEE en un mapa antes de exportarlo (con estadísticas del área)", ("vista previa", "preview", "ver resultado", "mapa", "antes de descargar", "gee"), "gee", "gee_preview", "source=<id> o script_id con la imagen en EXPORT; region = archivo de poligonos + region_filter"),
    ("teledeteccion", "Comprobar un resultado de GEE (GeoTIFF o vector): recorte al AOI, huecos, nodata, CRS, geometrias", ("validar", "comprobar", "verificar", "geotiff", "vector", "recorte", "cobertura", "gee"), "gee", "gee_validate_output", "pasa region = el AOI para medir el recorte"),
    ("teledeteccion", "Subir un vector (GeoJSON/SHP/GPKG/KML/CSV) o GeoTIFF del workspace como asset de GEE", ("subir asset", "subir a gee", "upload asset", "asset de gee", "asset", "earth engine", "gee"), "gee", "gee_upload_asset", "GeoJSON sube tal cual, SHP/GPKG se pasan a GeoJSON; GeoTIFF exige bucket de Cloud Storage; nunca sobrescribe"),
    ("teledeteccion", "Subir o listar scripts JS en el Code Editor de GEE (repositorio git del usuario)", ("subir script", "script js", "code editor", "repositorio", "gee"), "gee", "gee_push_script", "no sobrescribe; sin carpeta va a atlasgeo/; gee_list_code_editor_scripts lista y lee"),
    ("teledeteccion", "Borrar un asset de GEE (irreversible; pide confirmacion con el ID exacto)", ("borrar asset", "eliminar asset", "delete asset", "gee"), "gee", "gee_delete_asset", "no borra carpetas"),
    ("teledeteccion", "Exportar un resultado de GEE (imagen o tabla) al workspace, a Drive, a Cloud Storage o como asset: tif, cog, shp, geojson, csv, kml, gpkg", ("exportar", "export", "descargar", "drive", "asset", "shapefile", "geotiff", "csv", "cloud storage", "gee"), "gee", "gee_export", "source=<id> o script_id + variable EXPORT; en scripts gee.export"),
    ("teledeteccion", "Bajar al workspace una exportacion de GEE a Drive ya terminada (cualquier formato)", ("descargar drive", "bajar de drive", "exportacion", "drive", "local", "gee"), "gee", "gee_download_export", "usa el task_id de gee_export o gee.export"),
    # --- Colab (Python en la maquina gratuita de Colab del usuario)
    ("colab", "Ejecutar Python pesado en Google Colab: analisis espacial, estadistica espacial, entrenar modelos de machine learning, Earth Engine en Python", ("colab", "python", "entrenar", "modelo", "machine learning", "deep learning", "estadistica espacial", "autocorrelacion", "moran", "geopandas", "sklearn", "torch", "gpu", "nube"), "colab", "colab_run_code", "primero colab_status; sube entradas con colab_upload y baja productos con colab_download; CPU salvo que el usuario permita GPU"),
    ("colab", "Subir o bajar archivos entre el workspace y la maquina de Colab", ("colab", "subir", "bajar", "descargar", "archivo", "resultado"), "colab", "colab_download", "colab_upload sube; colab_download deja el producto en <workspace>/outputs/colab/"),
    ("colab", "Guardar en Drive los archivos de la maquina de Colab para que no se pierdan al apagarla, y traerlos de vuelta", ("colab", "drive", "guardar", "conservar", "persistir", "nube", "traer", "recuperar"), "colab", "colab_drive_save", "colab_drive_list ve lo guardado; colab_drive_load lo trae a la maquina; colab_drive_download lo baja al workspace"),
    ("colab", "Llevar una capa o una tabla (CSV, Excel, Parquet, tabla de una base) de una base de datos (SpatiaLite, GeoPackage, PostGIS, Supabase), de un workspace o de la biblioteca a Colab como GeoDataFrame o DataFrame, reproyectada al UTM del workspace", ("colab", "capa", "tabla", "enviar", "geodataframe", "dataframe", "csv", "excel", "base de datos", "postgis", "supabase", "spatialite", "geopackage", "biblioteca"), "colab", "colab_send_layer", "filtra con where solo lo que necesitas; colab_layers lista las capas del kernel"),
    ("colab", "Llevar un resultado espacial de Colab al workspace para abrirlo en QGIS o ArcGIS Pro", ("colab", "resultado", "capa", "abrir", "qgis", "arcgis", "sig", "geopackage"), "colab", "colab_get_layer", "luego load_layer_from_path (QGIS) o load_layers_in_arcgis (ArcGIS Pro) con la ruta devuelta"),
    ("colab", "Informe tecnico HTML del analisis hecho en Colab con texto, graficos, resultados y linaje de los datos", ("colab", "informe", "reporte", "entregable", "linaje", "html", "pdf"), "colab", "colab_report", "cells en orden: {markdown} para el texto y {exec} para cada ejecucion"),
    ("colab", "Guardar un analisis de Colab que funciono como tool reutilizable con parametros, volver a ejecutarlo o quitarlo", ("colab", "script", "tool", "reutilizar", "guardar", "herramienta", "parametros", "repetir", "quitar"), "colab", "colab_run_script", "colab_scripts los lista; colab_save_script guarda (requiere PARAMS = {...}); colab_remove_script quita"),
    ("colab", "Apagar la maquina de Colab o ver su estado y cuota", ("colab", "apagar", "detener", "estado", "maquina", "gpu", "cuota"), "colab", "colab_status", "colab_stop apaga y libera la cuota"),
    ("teledeteccion", "Estado y escenas disponibles en Google Earth Engine", ("gee", "earth engine", "escenas", "disponibles", "estado"), "gee", "gee_status", "gee_search lista escenas de cualquier coleccion (collection=<id>)"),
    ("teledeteccion", "Buscar una colección o dataset en el catálogo de Google Earth Engine y ver sus bandas, escala y máscara de nubes", ("catalogo", "coleccion", "dataset", "bandas", "sensor", "landsat", "modis", "precipitacion", "cobertura", "gee"), "gee", "gee_catalog", "query en ingles; collection=<id> devuelve la ficha antes de escribir codigo"),
    ("teledeteccion", "Corrección atmosférica de escenas L1C (DOS1/Sen2Cor)", ("atmosferica", "dos1", "sen2cor", "l1c", "reflectancia"), None, None, "GAP: usa productos L2A (ya corregidos); falta corrección propia de L1C"),
    # --- Fotogrametría
    ("fotogrametria", "Lanzar una reconstrucción fotogramétrica (ortomosaico, nube, malla)", ("fotogrametria", "ortomosaico", "drone", "odm", "reconstruccion"), "odm", "start_reconstruction", ""),
    ("fotogrametria", "Consultar el avance de una tarea ODM", ("estado", "progreso", "tarea", "odm"), "odm", "get_task_status", ""),
    ("fotogrametria", "Descargar los productos de una tarea ODM", ("descargar", "resultados", "odm", "ortomosaico"), "odm", "download_outputs", ""),
    ("fotogrametria", "Cancelar o eliminar una tarea ODM", ("cancelar", "eliminar", "tarea", "odm"), "odm", "cancel_task", "remove_task para borrarla del servidor"),
    ("fotogrametria", "Ver el log de una tarea ODM (diagnosticar fallos)", ("log", "diagnostico", "fallo", "odm", "salida"), "odm", "get_task_output", ""),
    ("fotogrametria", "Procesar fotos con Agisoft Metashape de principio a fin (ortomosaico, DEM, nube, reporte)", ("metashape", "agisoft", "fotogrametria", "ortomosaico", "dem", "fotos", "pipeline completo"), "metashape", "process_photos", "primero metashape_check; luego get_job_status; multispectral=true para camaras multibanda"),
    ("fotogrametria", "Consultar o cancelar un job de Metashape", ("metashape", "job", "progreso", "cancelar"), "metashape", "get_job_status", "cancel_job para detenerlo"),
    ("fotogrametria", "Ver qué tiene un proyecto de Metashape (chunks, cámaras alineadas, productos, bandas)", ("metashape", "proyecto", "psx", "chunks", "que tiene", "info"), "metashape", "metashape_project_info", "sin project usa el abierto en la ventana del usuario"),
    ("fotogrametria", "Ejecutar una etapa suelta en Metashape (alinear, nube densa, malla, DEM, ortomosaico, exportar)", ("metashape", "etapa", "alinear", "nube densa", "malla", "textura", "dem", "ortomosaico", "exportar", "reanudar"), "metashape", "metashape_run_stage", "es un job; options = argumentos extra de la API"),
    ("fotogrametria", "Importar un ortomosaico o DEM (GeoTIFF) a un proyecto de Metashape", ("metashape", "importar", "ortomosaico", "dem", "geotiff", "raster"), "metashape", "metashape_import_raster", "el proyecto debe estar guardado (.psx)"),
    ("fotogrametria", "Abrir o crear un proyecto en la ventana de Metashape del usuario", ("metashape", "abrir proyecto", "crear proyecto", "ventana", "psx"), "metashape", "metashape_open_project", "metashape_create_project para uno nuevo"),
    ("fotogrametria", "Importar puntos de control (GCP) y puntos de chequeo en Metashape", ("gcp", "puntos de control", "puntos de chequeo", "marcadores", "metashape", "georreferenciar"), "metashape", "metashape_import_markers", "check_points = etiquetas de chequeo; metashape_detect_markers para dianas codificadas"),
    ("fotogrametria", "Calidad de un bloque fotogramétrico (RMSE de control y chequeo, error de reproyección, % alineado)", ("calidad", "rmse", "exactitud", "reproyeccion", "chequeo", "metashape", "reporte"), "metashape", "metashape_quality", "sin puntos de chequeo la exactitud real no esta medida"),
    ("fotogrametria", "Calibrar reflectancia de un vuelo multiespectral (panel / sensor de sol) en Metashape", ("multiespectral", "reflectancia", "panel", "sensor de sol", "micasense", "p4m", "calibrar", "metashape"), "metashape", "metashape_calibrate_reflectance", "antes de construir el ortomosaico"),
    ("fotogrametria", "Exportar un índice o las bandas del ortomosaico multiespectral de un proyecto de Metashape", ("ortomosaico multiespectral", "indice del ortomosaico", "bandas del ortomosaico", "metashape", "proyecto metashape"), "metashape", "metashape_export_index", "bandas B1..Bn: metashape_project_info detail=true; metashape_export_bands para todas. Un indice sobre un GeoTIFF ya exportado lo hace el GIS"),
    ("fotogrametria", "Usar cualquier función de la API de Metashape que no tenga tool propia", ("metashape", "api", "metodo", "funcion", "contornos", "propiedad", "avanzado"), "metashape", "search_metashape_api", "luego get_metashape_api_details y call_metashape_method; run_metashape_code solo como ultimo recurso"),
    # --- Workflows (recetas del usuario) y procesos largos
    ("workflows", "Ejecutar un workflow/receta del usuario (Batch Process de Metashape) tal cual, fase por fase", ("workflow", "receta", "batch process", "flujo de trabajo", "procesar con mi flujo"), "__local__", "workflow_run", "primero workflow_list; workflow_validate o validate_only=true antes; retomar con from_step"),
    ("workflows", "Guardar como receta de AtlasGeo un procesamiento que ya salio bien para repetirlo igual sin el LLM", ("guardar receta", "automatizar", "repetir siempre", "receta", "plantilla de proceso"), "__local__", "workflow_save", "solo si el usuario lo pide; inputs para lo que cambia; luego workflow_run"),
    ("workflows", "Ver o validar los workflows registrados por el usuario", ("workflow", "receta", "validar flujo", "pasos"), "__local__", "workflow_list", "workflow_info muestra pasos y parametros; workflow_validate revisa dependencias"),
    ("workflows", "Dejar un proceso largo vigilado y que el LLM despierte solo ante error o al terminar", ("vigilante", "esperar", "proceso largo", "avisar al terminar", "horas"), "__local__", "job_watch", "segun workspace_settings (vigilante on/off, errores resolver/confirmar); job_events al volver"),
    ("biblioteca", "Buscar datos compartidos de la Biblioteca global (rasters, DEM, nubes, vuelos de dron) por lugar", ("biblioteca", "dem", "imagen satelital", "vuelo", "datos globales", "por lugar"), "__local__", "biblioteca_find", "bbox del AOI en WGS84; solo lectura: los productos van al workspace"),
    # --- ENVI (teledeteccion nativa)
    ("teledeteccion", "Buscar una tarea nativa de ENVI (clasificacion, indices, pansharpening, atmosferica...)", ("envi", "tarea envi", "clasificacion", "isodata", "pansharpening"), "envi", "search_envi_tasks", "luego get_envi_task_details y run_envi_task"),
    ("teledeteccion", "Ejecutar una tarea de ENVI sobre un raster", ("envi", "ejecutar", "clasificar", "flaash", "indice espectral envi"), "envi", "run_envi_task", "primero envi_check; ~30 s de arranque por llamada"),
    ("teledeteccion", "Codigo IDL/ENVI a medida (ROIs, clasificadores, API de objetos)", ("idl", "envi", "roi", "script idl"), "envi", "run_idl_code", "solo si ninguna ENVITask lo cubre"),
    # --- Bases de datos espaciales
    ("bases_de_datos", "Consultar PostGIS con SQL espacial", ("postgis", "sql", "consulta", "select"), "postgis", "execute_read_query", ""),
    ("bases_de_datos", "Buscar geometrías dentro de un radio", ("radio", "cercanos", "buffer", "postgis"), "postgis", "spatial_buffer_search", ""),
    ("bases_de_datos", "Vecino más cercano", ("vecino", "mas cercano", "nearest", "distancia"), "postgis", "find_nearest_neighbors", ""),
    ("bases_de_datos", "Unión espacial entre tablas PostGIS", ("join", "union espacial", "postgis"), "postgis", "spatial_join", ""),
    ("bases_de_datos", "Agrupar puntos (DBSCAN)", ("cluster", "dbscan", "agrupar puntos"), "postgis", "cluster_points_dbscan", ""),
    ("bases_de_datos", "Validar y reparar geometrías en PostGIS", ("validar", "reparar", "geometrias", "postgis"), "postgis", "validate_and_fix_geometries", ""),
    ("bases_de_datos", "Reproyectar una columna de geometría", ("reproyectar", "columna", "srid", "postgis"), "postgis", "reproject_geometry_column", ""),
    ("bases_de_datos", "Crear un índice espacial", ("indice espacial", "gist", "rtree", "rendimiento"), "postgis", "create_spatial_index", ""),
    ("bases_de_datos", "Migrar una base espacial (SpatiaLite/GeoPackage/PostGIS) a Supabase u otro PostGIS", ("migrar", "migracion", "supabase", "subir a supabase", "pasar a postgis", "copiar base", "mover base"), "__local__", "db_migrate", "Tool nativa del gateway db_migrate (Python por lotes, sin pasar filas por el LLM); origen y destino por NOMBRE registrado; primero dry_run=true"),
    ("bases_de_datos", "Administrar un proyecto Supabase (tablas, extensiones, avisos de seguridad, documentacion)", ("supabase", "advisors", "rls", "edge function", "migracion supabase", "tablas de supabase"), None, None, "Tools supabase_* del puente de AtlasGeo (solo si el usuario conecto Supabase en la WebUI); proyecto fijado y solo lectura por defecto; empieza por supabase_status"),
    ("bases_de_datos", "Consultar SpatiaLite/GeoPackage", ("spatialite", "geopackage", "gpkg", "sqlite"), "__local__", "spatial_db_query", "Cubierto por spatial_db_query/spatial_db_schema/spatial_db_create_index/spatial_db_extent (tools nativas del gateway, no un MCP separado -- discover_tools() no las ve porque no vienen de un builtin_mcps/*/server.py escaneable)"),
    ("bases_de_datos", "Escribir en SpatiaLite/GeoPackage: crear tablas, insertar, actualizar (CRUD; borrar pide confirmacion)", ("escribir", "insertar", "actualizar", "crear tabla", "borrar", "crud", "spatialite", "geopackage", "gpkg"), "__local__", "spatial_db_write", "pregunta al usuario antes de escribir; DROP/DELETE/TRUNCATE/UPDATE sin WHERE exigen confirm_destructive=true tras su confirmacion"),
    ("bases_de_datos", "Escribir, actualizar o borrar en PostGIS (CRUD con confirmacion)", ("escribir", "insertar", "actualizar", "borrar", "crud", "crear tabla", "postgis", "update", "delete"), "postgis", "execute_write_query", "una sentencia por llamada; DROP/DELETE/TRUNCATE/UPDATE sin WHERE exigen confirm_destructive=true tras la confirmacion del usuario. NO uses native:postgisexecutesql de QGIS para esto"),
    ("bases_de_datos", "Instalar extensiones espaciales de PostGIS (raster, topologia, 3D, rutas, H3)", ("extension", "extensiones", "postgis_raster", "raster en postgis", "topologia", "sfcgal", "3d", "pgrouting", "rutas", "ruta mas corta", "h3", "hexagonos", "instalar extension"), "__local__", "enable_extension", "lista cerrada: postgis_raster, postgis_topology, postgis_sfcgal, pgrouting, h3, h3_postgis; muestra el plan y solo instala con confirm_install=true tras la confirmacion del usuario (tambien hay boton en la WebUI y `atlasgeo postgis extensions`)"),
    ("bases_de_datos", "Exportar PostGIS o SpatiaLite a un GeoPackage (.gpkg)", ("exportar", "postgis a gpkg", "postgis a geopackage", "bajar tabla", "migrar a gpkg", "spatialite"), "__local__", "db_migrate", "target = ruta .gpkg dentro del workspace; primero dry_run=true"),
    ("bases_de_datos", "Exportar o convertir un vector a File Geodatabase (.gdb)", ("gdb", "file geodatabase", "geodatabase", "exportar a gdb", "convertir a gdb"), "qgis", "run_processing", "algoritmo gdal:convertformat con OUTPUT terminado en .gdb (GDAL >= 3.6)"),
    ("cartografia", "Cargar una tabla de PostGIS en QGIS sin exportarla a un archivo", ("cargar postgis en qgis", "capa postgis", "ver tabla postgis", "mostrar postgis en qgis", "postgis qgis"), "qgis", "load_postgis_layer", "connection = nombre de la conexion PostgreSQL guardada en QGIS (suele llamarse igual que la de Atlas); si QGIS dice 'Unknown command type', reinstalar el plugin"),
    ("bases_de_datos", "Importar un shapefile/GeoJSON a PostGIS o SpatiaLite", ("importar", "cargar", "shapefile", "shp", "geojson", "base de datos"), None, None, "GAP: falta tool import_vector (hoy requiere script)"),
)

_SERVER_FILES: dict[str, tuple[str, ...]] = {
    "qgis": ("qgis", "src", "mcp_qgis", "server.py"),
    "lidar": ("lidar", "server.py"),
    "remote_sensing": ("remote_sensing", "server.py"),
    "odm": ("odm", "server.py"),
    "gee": ("gee", "server.py"),
    "colab": ("colab", "server.py"),
    "metashape": ("metashape", "server.py"),
    "arcgispro": ("arcgispro", "arcgis_mcp", "server.py"),
    "envi": ("envi", "server.py"),
    "postgis": ("postgis", "src", "postgis", "server.py"),
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _tools_in_source(source: str) -> list[str]:
    """Nombres de funciones decoradas con `@<algo>.tool(...)` (FastMCP)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    names: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            target = deco.func if isinstance(deco, ast.Call) else deco
            if isinstance(target, ast.Attribute) and target.attr == "tool":
                names.append(node.name)
                break
    return names


def discover_tools(builtin_dir: Path | None = None) -> dict[str, list[str]]:
    """Tools que exponen los MCP builtin, leídas del código (no arranca ningún servidor)."""
    if builtin_dir is None:
        from atlasgeo_ai.paths import repo_root

        builtin_dir = repo_root() / "atlasgeo_ai" / "builtin_mcps"
    found: dict[str, list[str]] = {}
    for server, parts in _SERVER_FILES.items():
        path = Path(builtin_dir).joinpath(*parts)
        if path.is_file():
            found[server] = sorted(set(_tools_in_source(path.read_text(encoding="utf-8", errors="replace"))))
    return found


def _entry(row: _T, tools: dict[str, list[str]]) -> dict[str, Any]:
    domain, task, keywords, mcp, tool, hint = row
    # "__local__" = tool nativa del gateway (no vive en un builtin_mcps/*/server.py): disponible por definicion; el
    # gateway en vivo lo confirma o lo corrige (find_tool_for_task mira lo que realmente esta cargado).
    available = bool(mcp and tool and (mcp == "__local__" or tool in tools.get(mcp, [])))
    return {
        "domain": domain, "task": task, "keywords": list(keywords),
        "mcp": mcp, "tool": tool, "hint": hint,
        "status": "available" if available else "gap",
    }


def all_entries(tools: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    tools = tools if tools is not None else discover_tools()
    return [_entry(r, tools) for r in CATALOG]


def _stem(word: str) -> str:
    """Raíz tosca (5 letras) para que 'recortar'/'recorte'/'recortes' coincidan."""
    return word[:5]


def search_tokens(text: str) -> set[str]:
    return {_stem(w) for w in re.split(r"\W+", _norm(text)) if len(w) > 2}


def entry_text(entry: dict[str, Any]) -> str:
    """Todo lo que describe una tarea del catalogo (con lo que se mide cuanto se parece a una consulta)."""
    return f"{' '.join(entry['keywords'])} {entry['task']} {entry['domain']} {entry['tool'] or ''} {entry['hint'] or ''}"


def find_tool_for_task(
    query: str, *, limit: int = 5, tools: dict[str, list[str]] | None = None,
    accept: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]:
    """Tareas del catálogo más parecidas a `query`, con la tool que las resuelve (solo las que `accept` admite).

    Puntuación: cada palabra de la consulta suma 3 si coincide con una palabra clave de la
    entrada, 2 si coincide con el título de la tarea y 1 con dominio/tool; además +4 por
    cada frase clave completa contenida en la consulta."""
    q_norm = _norm(query)
    q_tokens = search_tokens(query)
    if not q_tokens:
        return []
    scored: list[tuple[int, dict[str, Any]]] = []
    for e in all_entries(tools):
        if accept is not None and not accept(e):
            continue
        kw_tokens = search_tokens(" ".join(e["keywords"]))
        task_tokens = search_tokens(e["task"])
        other_tokens = search_tokens(f"{e['domain']} {e['tool'] or ''} {e['mcp'] or ''}")
        score = 0
        for t in q_tokens:
            if t in kw_tokens:
                score += 3
            elif t in task_tokens:
                score += 2
            elif t in other_tokens:
                score += 1
        score += 4 * sum(1 for k in e["keywords"] if _norm(k) in q_norm)
        if score:
            scored.append((score, e))
    scored.sort(key=lambda p: (-p[0], p[1]["status"] != "available"))
    return [e for _, e in scored[:limit]]


def coverage_report(tools: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """Cobertura por dominio y lista de gaps (hoja de ruta de tools por construir)."""
    entries = all_entries(tools)
    domains: dict[str, dict[str, int]] = {}
    for e in entries:
        d = domains.setdefault(e["domain"], {"total": 0, "available": 0})
        d["total"] += 1
        d["available"] += e["status"] == "available"
    total = len(entries)
    available = sum(d["available"] for d in domains.values())
    return {
        "total_tasks": total,
        "available": available,
        "coverage_pct": round(100.0 * available / total, 1) if total else 0.0,
        "by_domain": domains,
        "gaps": [e for e in entries if e["status"] == "gap"],
    }
