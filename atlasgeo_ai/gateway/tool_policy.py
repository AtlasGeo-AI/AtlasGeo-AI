"""Politica de las tools del gateway en UN solo lugar: que se consulta antes de programar, que no necesita workspace,
que es peligroso, que pide confirmacion y que recibe el workspace de la sesion.

Antes eran listas sueltas en check_first, workspace_gate, lazy_catalog, write_guard y router, y se desincronizaban
(p. ej. la busqueda nativa de Earth Engine no abria la ventana para programar). Una tool nueva se clasifica aqui.
"""

from __future__ import annotations

# Herramientas que implican escribir/ejecutar codigo propio: ULTIMO recurso.
GATED_TOOLS = frozenset({"run_qgis_code", "run_idl_code", "validate_script", "gee_run_code", "run_metashape_code",
                         "run_arcpy_code", "colab_run_code"})

# Consultas de "que ya existe": al llamarlas se abre la ventana para programar.
DISCOVERY_TOOLS = frozenset({
    "find_tool_for_task", "list_skills", "read_skill", "list_generated_scripts",
    "search_geoprocessing_tools", "get_algorithm_details", "search_envi_tasks", "get_envi_task_details",
    "search_arcpy_tools", "get_arcpy_tool_details", "list_arcpy_toolboxes", "buscar_en_cerebro", "search_memory", "list_components", "envi_check",
    "search_metashape_api", "get_metashape_api_details", "metashape_check",
    "gee_list_code_editor_scripts", "gee_catalog", "gee_search", "list_tables",
})

# Permitido antes de elegir workspace: elegir/crear/ver workspaces, comprobar el estado y CONSULTAR
# (solo lectura) el cerebro y lo existente. Un workspace solo hace falta cuando se va a usar o guardar archivos.
NO_WORKSPACE_TOOLS = frozenset({
    "workspace_list", "workspace_select", "workspace_create", "workspace_catalog", "workspace_refresh",
    "biblioteca_list", "biblioteca_find", "resolve_resource", "workflow_list", "workflow_info", "workflow_validate",
    "workflow_save", "workflow_job",
    "gateway_health", "atlasgeo_get_paths",
    "search_memory", "read_memory", "buscar_en_cerebro", "leer_nota_cerebro", "listar_notas_cerebro",
    "atlas_servers", "atlas_describe",
    "learning_stats", "find_tool_for_task", "list_generated_scripts", "list_skills", "read_skill",
    "list_components", "atlasgeo_tool_template", "atlasgeo_tool_template_arcgis",
    "atlasgeo_tool_template_metashape", "atlasgeo_tool_template_rustgis",
})

# Herramientas que SIEMPRE se listan en modo lazy.
META_TOOLS = frozenset({"atlas_servers", "atlas_describe", "atlas_call"})

# Eliminan/sobrescriben datos o ejecutan codigo/comandos arbitrarios: visibles por nombre y
# NUNCA ejecutables via atlas_call (asi el cliente las aprueba una a una).
DANGEROUS_TOOLS = frozenset({
    "run_qgis_code", "run_idl_code", "run_arcpy_tool", "run_arcpy_code", "rustgis_run_command", "rustgis_run_tool",
    "delete_file", "delete_dataset", "remove_layer", "remove_temporary_layers", "remove_task", "close_arcgis_pro", "db_migrate",
    "enable_extension",
    "gee_delete_asset", "gee_run_code", "colab_run_code",
    "run_metashape_code", "metashape_close_session",
})

# Nucleo del flujo (cerebro, scripts, workspace): barato y se usa en casi toda tarea.
CORE_TOOLS = frozenset({
    "workspace_list", "workspace_select", "workspace_create",
    "find_tool_for_task", "list_skills", "read_skill",
    "buscar_en_cerebro", "leer_nota_cerebro",
    "list_generated_scripts", "run_generated_script", "validate_script", "log_execution",
})

# Tools que borran o sobrescriben y como piden confirmacion (lo muestra la WebUI junto a cada tool).
PROTECTED_TOOLS = {
    "run_processing": "SQL destructivo y salidas que ya existen: piden CONFIRM_DESTRUCTIVE",
    "export_layers_to_gpkg": "overwrite=true sobre un .gpkg existente pide confirm_destructive",
    "spatial_db_write": "DROP/DELETE/TRUNCATE/REPLACE/UPDATE sin WHERE piden confirm_destructive; en una BD GLOBAL, confirm_global_write (respaldo automatico)",
    "execute_write_query": "BD global PostGIS: TODA escritura pide confirm_global_write; DROP/DELETE/TRUNCATE/UPDATE sin WHERE ademas confirm_destructive",
    "spatial_db_create_index": "en una BD GLOBAL pide confirm_global_write (respaldo automatico)",
    "validate_and_fix_geometries": "reparar actualiza el dato original: pide confirm_destructive",
    "reproject_geometry_column": "reescribe la columna in situ: pide confirm_destructive",
    "create_standard_index": "BD global PostGIS: pide confirm_global_write", "create_spatial_index": "BD global PostGIS: pide confirm_global_write",
    "supabase_apply_migration": "BD global Supabase: pide confirm_global_write", "supabase_execute_sql": "si escribe, pide confirm_global_write",
    "db_migrate": "dry_run primero; replace pide confirm_replace",
    "enable_extension": "sin confirm_install solo muestra el plan; instalar pide confirmacion del usuario",
    "delete_dataset": "pide confirm=true", "delete_file": "pide confirm=true", "run_arcpy_tool": "operaciones destructivas piden confirm=true",
    "gee_delete_asset": "irreversible: confirmar con el usuario antes",
    "db_extract_layer": "un GeoPackage que ya existe solo se reemplaza con replace=true",
}
GLOBAL_WRITE_TOOLS = frozenset({
    "execute_write_query", "create_standard_index", "create_spatial_index",
    "validate_and_fix_geometries", "reproject_geometry_column",
    "supabase_apply_migration", "supabase_deploy_edge_function", "supabase_create_branch", "supabase_delete_branch",
    "supabase_merge_branch", "supabase_reset_branch", "supabase_rebase_branch", "supabase_update_storage_config",
    "supabase_execute_sql",
})

# Tools que dependen del workspace en foco: GEE (area/asset activos y carpeta de salida) y ArcGIS Pro (donde se guarda el
# .aprx por defecto): cada workspace maneja lo suyo.
SESSION_WORKSPACE_TOOLS = frozenset({
    ("gee", "gee_status"), ("gee", "gee_download_export"), ("gee", "gee_run_code"), ("gee", "gee_export"),
    ("gee", "gee_preview"), ("colab", "colab_download"), ("colab", "colab_drive_download"),
    ("colab", "colab_get_layer"), ("colab", "colab_report"),
    ("arcgispro", "save_arcgis_project"), ("arcgispro", "load_layers_in_arcgis"),
})
