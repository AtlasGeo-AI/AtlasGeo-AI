# ==============================================================================
# SCRIPT_ID: gateway_workflow_field_titles
# DESCRIPTION: Titulos en español de los campos de las cajas del editor de workflows. Solo presentacion: la tool, su
#   esquema y la receta guardada siguen usando el nombre real del parametro. FIELD_TITLES va por nombre de campo
#   (sirve a todas las cajas que lo usan); TOOL_TITLES corrige los nombres que significan otra cosa en una caja
#   concreta. Un titulo dado por FIELD_HINTS (workflow_fields.py) siempre gana.
# INPUTS: {"tool": "nombre de la tool", "field": "nombre del parametro"}
# OUTPUTS: {"str | None": "titulo para el editor"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

FIELD_TITLES: dict[str, str] = {
    # Entradas, salidas y rutas
    "in_path": "Capa de entrada", "input_path": "Archivo de entrada", "input_paths": "Archivos de entrada",
    "raster_path": "Ráster", "band_path": "Banda a enmascarar", "out_path": "Guardar el resultado en",
    "output_path": "Guardar el resultado en", "output_dir": "Carpeta de salida", "old_path": "Ruta anterior",
    "new_path": "Ruta nueva", "project_path": "Proyecto", "items": "Capas", "layer": "Capa",
    "photos_dir": "Carpeta de fotos", "bbox": "Zona (polígono o rectángulo)", "region": "Zona de estudio",
    # Comunes de cualquier programa
    "timeout": "Tiempo máximo (s)", "limit": "Máximo de resultados", "offset": "Saltar las primeras filas",
    "name": "Nombre", "nombre": "Nombre del archivo", "title": "Título", "text": "Texto", "mode": "Modo",
    "format": "Formato", "options": "Opciones extra (avanzado)", "params": "Parámetros", "parameters": "Parámetros",
    "enabled": "Activado", "show": "Mostrar el resultado", "gui": "Abrir la ventana del programa",
    "code": "Código", "lang": "Lenguaje", "script_name": "Nombre del script", "field": "Campo", "fields": "Campos",
    "expression": "Es una expresión", "where": "Filtro (WHERE)", "sql": "Consulta SQL", "query": "Consulta SQL",
    "columns": "Columnas", "task_id": "Id de la tarea", "load_outputs": "Cargar los resultados en el mapa",
    "path_params": "Parámetros que son rutas", "extensions": "Extensiones de ArcGIS",
    "convert": "Convertir el formato", "tool": "Herramienta", "x": "Posición X", "y": "Posición Y",
    "width": "Ancho", "height": "Alto",
    # Mapas y estilo
    "layout_name": "Nombre del layout", "map_name": "Mapa", "map_frame": "Marco del mapa",
    "page_width": "Ancho de página", "page_height": "Alto de página", "page_units": "Unidades de página",
    "out_format": "Formato de salida", "font_size": "Tamaño de letra", "size": "Tamaño de letra",
    "color": "Color", "halo": "Halo alrededor del texto", "halo_color": "Color del halo",
    "halo_size": "Grosor del halo", "label_field": "Campo de la etiqueta", "outline_width": "Grosor del borde",
    "field_colors": "Colores por valor", "grid_type": "Tipo de grilla", "grid_name": "Nombre de la grilla",
    "surround_type": "Elemento", "paper": "Papel", "orientation": "Orientación", "dpi": "Resolución (dpi)",
    "legend": "Leyenda", "scalebar": "Barra de escala", "color_ramp": "Rampa de colores",
    "min_value": "Valor mínimo", "max_value": "Valor máximo", "bands": "Bandas", "sample_size": "Muestra de píxeles",
    "geometry_type": "Tipo de geometría", "transform_type": "Transformación",
    "source_control_points": "Puntos de control de origen", "target_control_points": "Puntos de control de destino",
    "open_in_pro": "Abrir en ArcGIS Pro",
    # Bases de datos
    "table_name": "Tabla", "schema": "Esquema", "geom_column": "Columna de geometría", "key_column": "Columna clave",
    "target_table": "Tabla principal", "join_table": "Tabla a unir", "relationship": "Relación espacial",
    "target_geom": "Geometría de la tabla principal", "join_geom": "Geometría de la tabla a unir",
    "join_schema": "Esquema de la tabla a unir", "include_geometry": "Incluir la geometría",
    "input_srid": "EPSG de las coordenadas", "target_srid": "EPSG de destino", "lon": "Longitud", "lat": "Latitud",
    "k": "Cantidad de vecinos", "radius_meters": "Radio (m)", "eps_meters": "Distancia entre vecinos (m)",
    "min_points": "Puntos mínimos por grupo", "attach": "Otras bases a unir (ATTACH)",
    "limit_rows": "Máximo de filas por tabla (pruebas)", "install_postgis": "Instalar PostGIS si falta",
    "descending": "Orden descendente", "order_by": "Ordenar por", "selected": "Solo las filas seleccionadas",
    "spatial": "Índice espacial (R-Tree)", "detalle_columnas": "Detalle de cada columna",
    "if_exists": "Si la tabla ya existe", "enable_rls": "Activar Row Level Security", "server": "Servidor",
    # Teledeteccion
    "date_start": "Fecha inicial", "date_end": "Fecha final", "collection": "Colección",
    "max_cloud_cover": "Nubosidad máxima (%)", "orbit_pass": "Órbita (radar)", "cloud_scope": "Nubes medidas en",
    "index": "Índice espectral", "band": "Banda", "mask_clouds": "Quitar nubes", "scale": "Resolución (m)",
    "source": "Imagen o resultado", "destination": "Destino", "drive_folder": "Carpeta de Google Drive",
    "bucket": "Bucket de Cloud Storage", "asset_id": "Asset de Earth Engine", "variable": "Variable a mostrar",
    "vis": "Visualización", "item_id": "Escena", "assets": "Bandas", "max_gb": "Tamaño máximo (GB)",
    "mask_type": "Tipo de máscara", "mask_classes": "Clases a enmascarar",
    # LiDAR
    "resolution": "Resolución (m)", "cell_size": "Tamaño de celda (m)", "surface": "Superficie",
    "height_threshold": "Altura máxima sobre el suelo (m)", "engine": "Motor", "pdal_method": "Método de PDAL",
    "pdal_slope": "Pendiente (PDAL)", "pdal_window": "Ventana (PDAL)", "pdal_threshold": "Umbral (PDAL)",
    "pdal_scalar": "Escalar (PDAL)", "allow_geographic": "Permitir coordenadas geográficas",
    "max_height": "Altura máxima (m)", "vegetation_threshold": "Altura mínima de vegetación (m)",
    "min_building_height": "Altura mínima de edificios (m)", "only_unclassified": "Solo puntos sin clasificar",
    "save_model": "Guardar el modelo", "mean_k": "Vecinos a comparar", "multiplier": "Desviaciones permitidas",
    "low": "Vegetación baja hasta (m)", "high": "Vegetación media hasta (m)", "min_z": "Altura mínima (Z)",
    "max_z": "Altura máxima (Z)", "statistical_outlier_removal": "Quitar puntos aislados",
    "sor_k": "Vecinos (puntos aislados)", "sor_std_ratio": "Desviaciones (puntos aislados)",
    # Fotogrametria
    "chunk": "Chunk", "chunk_label": "Nombre del chunk", "new_chunk": "Importar en un chunk nuevo",
    "target": "Dónde ejecutar", "stage": "Etapa", "quality": "Calidad", "product": "Producto", "products": "Productos",
    "multispectral": "Cámara multiespectral", "calibracion_fija": "Fijar la calibración de la cámara",
    "geoide": "Geoide", "altura_fotos": "Altura de las fotos", "use_panels": "Usar los paneles de calibración",
    "use_sun_sensor": "Usar el sensor de luz solar", "locate_panels": "Buscar los paneles en las fotos",
    "target_type": "Tipo de marca", "tolerance": "Tolerancia", "save_alpha": "Guardar transparencia",
    "formula": "Fórmula del índice", "delimiter": "Separador", "skip_rows": "Filas a saltar",
    "accuracy_m": "Precisión horizontal (m)", "accuracy_z_m": "Precisión vertical (m)",
    "check_points": "Puntos de chequeo", "raster_type": "Tipo de ráster", "read_only": "Solo lectura",
    "reporte": "Generar el reporte", "odm_url": "Dirección de WebODM",
    # Codigo de Earth Engine: seccion Exportar
    "export_destination": "Destino", "export_format": "Formato", "export_scale": "Resolución (m)",
    "export_name": "Nombre del archivo", "export_drive_folder": "Carpeta de Google Drive",
    "export_bucket": "Bucket de Cloud Storage", "export_asset_id": "Asset de Earth Engine",
}

# Mismo nombre, otro significado en esa caja.
TOOL_TITLES: dict[str, dict[str, str]] = {
    "export_qgis_layout": {"scale": "Escala del mapa (1:N)"},
    "metashape_export_bands": {"path": "Guardar las bandas en"},
    "metashape_export_index": {"path": "Guardar el índice en"},
    "metashape_import_markers": {"columns": "Orden de columnas (n, x, y, z)"},
    "set_raster_style": {"mode": "Estilo"},
    "load_layers_in_arcgis": {"mode": "Cargar en", "project_path": "Proyecto (.aprx)"},
    "copy_dataset": {"convert": "Convertir al formato del destino"},
    "download_assets": {"assets": "Escenas (resultado de la búsqueda)"},
    "process_photos": {"name": "Nombre del proyecto"},
    "load_postgis_layer": {"name": "Nombre de la capa en QGIS"},
    "gee_download_export": {"name": "Nombre del archivo"},
    "arcgis_run_model": {"tool": "Herramienta de la caja"},
    "export_layers_to_gpkg": {"items": "Capas a exportar"},
    "load_layers": {"items": "Capas a cargar"},
    "run_metashape_code": {"project": "Proyecto (.psx)"},
    "run_generated_script": {"server": "Servidor donde se guardó", "args": "Argumentos del script"},
}


def title_of(tool: str, field: str) -> str | None:
    """Titulo en español del campo `field` de la caja `tool` (None si no hay uno conocido)."""
    return TOOL_TITLES.get(tool, {}).get(field) or FIELD_TITLES.get(field)
