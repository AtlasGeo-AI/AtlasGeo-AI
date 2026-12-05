"""Comandos que el cliente MCP pide al plugin, agrupados por tema. Cada grupo es una clase mixin de QgisMCPServer."""

from .code import CodeCommands
from .layers import LayerCommands
from .processing import ProcessingCommands
from .project import ProjectCommands
from .system import SystemCommands

# Nombre del comando en el protocolo = nombre del metodo que lo atiende.
COMMANDS = (
    "ping", "search_geoprocessing_tools", "get_algorithm_details", "run_processing", "get_project_context",
    "get_layer_features", "get_selection", "load_layer_from_path", "load_postgis_layer", "save_project",
    "remove_layer", "remove_temporary_layers", "delete_file", "show_message", "run_qgis_code", "get_health_status",
    "list_active_tasks", "refresh_atlasgeo_tools",
)

__all__ = ["COMMANDS", "CodeCommands", "LayerCommands", "ProcessingCommands", "ProjectCommands", "SystemCommands"]
