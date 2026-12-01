# ==============================================================================
# SCRIPT_ID: tool_outputs
# DESCRIPTION: Herramientas de PROCESAMIENTO que se pueden usar en una receta de AtlasGeo y los campos que devuelve
#   cada una (verificados en el codigo de su servidor), para enlazar su resultado con el paso siguiente
#   (`${steps.<id>.<campo>}`). Lo usan el editor visual de workflows (catalogo y conexiones) y HERRAMIENTAS.md.
#   `fields` = rutas de campo para las referencias; `job` = la receta espera el job largo que lanza la tool.
# INPUTS: {}
# OUTPUTS: {"PROCESSING_TOOLS": "dict tool -> {server, fields, job}"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

_STATUS = ["status", "message"]


def _t(server: str, *fields: str, job: bool = False) -> dict[str, Any]:
    return {"server": server, "fields": list(fields), "job": job}


PROCESSING_TOOLS: dict[str, dict[str, Any]] = {
    # QGIS
    "run_processing": _t("qgis", "output.OUTPUT", "loaded_layers.0.layer_id", "algorithm", "loaded_layers"),
    "qgis_run_model": _t("qgis", "output", "modelo", "loaded_layers"),
    "load_layer_from_path": _t("qgis", "layer_id", "name", "status"),
    "load_layers": _t("qgis", "loaded.0.layer_id", "loaded", "errors"),
    "load_postgis_layer": _t("qgis", "layer_id", "name", "features", "crs"),
    "get_raster_info": _t("qgis", "name", "width", "height", "bands", "crs", "pixel", "extent", "band_stats"),
    "get_layer_features": _t("qgis", "features", "fields", "total_features", "returned", "layer_id"),
    "set_raster_style": _t("qgis"),
    "set_vector_labels": _t("qgis"),
    "set_vector_symbology": _t("qgis", "mode", "classes"),
    "zoom_to_layer": _t("qgis"),
    "export_layers_to_gpkg": _t("qgis", "gpkg", "layers", "errors", "status"),
    "export_map_image": _t("qgis", "path", "exists", "status"),
    "create_qgis_layout": _t("qgis", "layout", "map_item", "status"),
    "add_qgis_layout_item": _t("qgis", "layout", "item_id", "status"),
    "add_qgis_map_grid": _t("qgis", "layout", "grid", "status"),
    "export_qgis_layout": _t("qgis", "path"),
    "save_project": _t("qgis", "path", "status"),
    "remove_temporary_layers": _t("qgis", "removed", "layers", "status"),
    # ArcGIS Pro: todo resultado va dentro de `result`
    "run_arcpy_tool": _t("arcgispro", "result.output_0", "result.messages", "status"),
    "arcgis_run_model": _t("arcgispro", "result.result.output_0", "result.messages", "status"),
    "buffer_features": _t("arcgispro", "result.output_0", "status"),
    "clip_features": _t("arcgispro", "result.output_0", "status"),
    "project_features": _t("arcgispro", "result.output_0", "status"),
    "copy_dataset": _t("arcgispro", "result.output_0", "status"),
    "create_feature_class": _t("arcgispro", "result.output_0", "status"),
    "define_raster_projection": _t("arcgispro", "result.raster_path", "result.spatial_reference", "status"),
    "georeference_raster": _t("arcgispro", "result.out_path", "status"),
    "repair_data_sources": _t("arcgispro", "result.repaired", "result.changed", "result.still_broken", "status"),
    "export_layout": _t("arcgispro", "result.exported_to", "result.format", "status"),
    "load_layers_in_arcgis": _t("arcgispro", "status", "message", "mode"),
    "set_layer_symbology": _t("arcgispro", *_STATUS),
    "set_layer_labels": _t("arcgispro", *_STATUS),
    "zoom_to_layer_arcgis": _t("arcgispro", *_STATUS),
    "create_arcgis_layout": _t("arcgispro", *_STATUS),
    "add_map_surround": _t("arcgispro", *_STATUS),
    "add_layout_text": _t("arcgispro", *_STATUS),
    "add_map_grid": _t("arcgispro", *_STATUS),
    "save_arcgis_project": _t("arcgispro", *_STATUS),
    # ENVI
    "run_envi_task": _t("envi", "outputs.output_raster.path", "outputs", "status", "task_name", "elapsed_s"),
    "envi_run_model": _t("envi", "outputs", "salidas", "status", "elapsed_s"),
    "prepare_landsat_for_envi": _t("envi", "mtl_path", "changed", "status"),
    "envi_display": _t("envi", "shown", "status"),
    # Metashape
    "metashape_create_project": _t("metashape"),
    "metashape_open_project": _t("metashape"),
    "metashape_import_raster": _t("metashape", "chunk", "imported", "raster_type"),
    "metashape_run_stage": _t("metashape", "job.products.path", "job.products", "job.state", "job_id", job=True),
    "process_photos": _t("metashape", "job.products.orthomosaic", "job.products.dem", "job.products.point_cloud",
                         "job.products.report", "job.products.project", "output_dir", "job_id", job=True),
    "metashape_run_workflow": _t("metashape", "job.products.project", "job.products.calidad",
                                 "job.products.reporte_metashape", "job.products.reporte_atlasgeo", job=True),
    "metashape_import_markers": _t("metashape"),
    "metashape_detect_markers": _t("metashape", "job.products", "job.state", job=True),
    "metashape_quality": _t("metashape"),
    "metashape_calibrate_reflectance": _t("metashape", "job.products", "job.state", job=True),
    "metashape_export_index": _t("metashape", "job.products", "job.state", job=True),
    "metashape_export_bands": _t("metashape", "job.products", "job.state", job=True),
    # ODM
    "start_reconstruction": _t("odm", "task_id", "images_uploaded", job=True),
    "download_outputs": _t("odm", "output_dir", "files", "files_extracted", "task_id"),
    # Google Earth Engine
    "gee_search": _t("gee", "scenes.0.id", "scenes", "count"),
    "gee_timeseries": _t("gee", "series", "mean", "min", "max", "count"),
    "gee_preview": _t("gee", "tile_url", "stats", "bounds", "vis"),
    "gee_export": _t("gee", "output_path", "task_id", "asset_id", "output_dir", "files", "status", "destination"),
    "gee_run_code": _t("gee", "export.output_path", "export.task_id", "export.asset_id", "export.files", "result", "stdout",
                       "task_ids", "warnings"),
    "gee_download_export": _t("gee", "files.0.output_path", "files", "output_dir", "state"),
    "gee_validate_output": _t("gee", "ok", "issues", "valid_pct", "valid_pct_inside_aoi", "stats", "features",
                              "invalid_geometries", "outside_aoi_pct"),
    # Remote sensing (STAC)
    "search_stac": _t("remote_sensing", "items.0.id", "items.0.assets", "items.0.collection", "items"),
    "download_scene": _t("remote_sensing", "bands", "output_dir", "mtl_path", "downloaded", "total_mb", "item_id"),
    "download_assets": _t("remote_sensing", "assets", "output_dir", "downloaded"),
    "clip_raster": _t("remote_sensing", "output_path", "shape", "input_path"),
    "merge_rasters": _t("remote_sensing", "output_path", "crs", "shape", "inputs"),
    "apply_cloud_mask": _t("remote_sensing", "output_path", "masked_pct", "masked_pixels", "mask_type"),
    # LiDAR
    "las_info": _t("lidar", "point_count", "epsg", "bbox", "las_version", "classification_histogram"),
    "classify_noise": _t("lidar", "output_path", "noise_points", "noise_pct"),
    "classify_ground": _t("lidar", "output_path", "ground_points", "ground_pct"),
    "classify_vegetation": _t("lidar", "output_path", "low_vegetation", "medium_vegetation", "high_vegetation"),
    "classify_ml": _t("lidar", "output_path", "class_counts", "class_names"),
    "filter_points": _t("lidar", "output_path", "kept_points", "removed_points", "removed_pct"),
    "clip_points": _t("lidar", "output_path", "kept_points", "kept_pct"),
    "generate_dem": _t("lidar", "output_path", "resolution", "elevation_min", "elevation_max", "epsg", "surface"),
    "canopy_height_model": _t("lidar", "output_path", "height_max", "height_mean", "vegetation_cover_pct"),
    "point_density": _t("lidar", "density_points_per_m2", "total_points", "cell_size"),
    # PostGIS
    "execute_read_query": _t("postgis", "items", "items.0"),
    "execute_write_query": _t("postgis", "text"),
    "spatial_buffer_search": _t("postgis", "resultados", "crs_capa"),
    "find_nearest_neighbors": _t("postgis", "resultados", "crs_capa"),
    "spatial_join": _t("postgis", "items"),
    "cluster_points_dbscan": _t("postgis", "clusters", "crs_medicion"),
    "validate_and_fix_geometries": _t("postgis", "text"),
    "reproject_geometry_column": _t("postgis", "text"),
    "create_spatial_index": _t("postgis", "text"),
    "get_layer_extent": _t("postgis", "text"),
    "get_geojson_layer": _t("postgis", "text"),
    # Gateway: bases locales, biblioteca y workflows
    "spatial_db_query": _t("__local__", "rows", "rows.0.0", "columns", "truncated"),
    "spatial_db_write": _t("__local__", "filas_afectadas", "sentencias"),
    "spatial_db_extent": _t("__local__", "bbox", "wkt", "table"),
    "db_extract_layer": _t("__local__", "path", "features", "epsg", "table"),
    "db_create": _t("__local__", "path", "db", "format"),
    "db_save_layers": _t("__local__", "path", "db", "layers"),
    "spatial_db_create_index": _t("__local__", "index", "already_existed"),
    "geometry_preflight": _t("__local__", "estado", "subconjunto", "indices", "recomendaciones"),
    "postgis_conn_query": _t("__local__"),
    "db_migrate": _t("__local__"),
    "biblioteca_find": _t("__local__", "resultados.0.path", "resultados", "total"),
    "resolve_resource": _t("__local__", "resultados.0.path", "resultados", "encontrado_en"),
    "run_generated_script": _t("__local__"),
    "workflow_run": _t("__local__", "job.products", "output", "outputs", job=True),
    # RustGIS: las herramientas reciben capas por nombre
    "rustgis_run_command": _t("rustgis", "layersAdded.0", "layersAdded", "result"),
    "rustgis_run_tool": _t("rustgis", "layersAdded.0", "layersAdded", "notices", "result"),
    "rustgis_read_features": _t("rustgis"),
}
