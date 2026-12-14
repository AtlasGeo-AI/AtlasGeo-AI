"""Tools locales del gateway (las que no viven en un servidor MCP).

Cada responsabilidad vive en su modulo: `scripts` (validar, guardar y ejecutar), `brain` (cerebro y skills),
`databases` (bases espaciales y PostGIS), `workspaces` (workspaces y Biblioteca), `workflows` (recetas,
editor y jobs), `system` (estado y recarga), `schemas` (contratos JSON) y `registry` (`build_local_tools`).
Este paquete re-exporta lo que usan el resto del gateway y los tests."""

from __future__ import annotations

from atlasgeo_ai.gateway.local_tools.brain import (
    _handle_brain_list,
    _handle_brain_read,
    _handle_brain_search,
    _handle_find_tool,
    _handle_log_execution,
    _handle_memory_search,
    _handle_read_memory,
)
from atlasgeo_ai.gateway.local_tools.common import (
    _clamp_timeout,
)
from atlasgeo_ai.gateway.local_tools.databases import (
    _handle_db_create,
    _handle_db_extract_layer,
    _handle_db_migrate,
    _handle_db_save_layers,
    _handle_enable_extension,
    _handle_geometry_preflight,
    _handle_postgis_query,
    _handle_spatial_db_create_index,
    _handle_spatial_db_write,
    _rows_to_serializable,
    compact_migration_report,
)
from atlasgeo_ai.gateway.local_tools.registry import (
    build_local_tools,
)
from atlasgeo_ai.gateway.local_tools.scripts import (
    ATLASGEO_TOOLS_KEY,
    TOOLBOX_SERVERS,
    _handle_list_scripts,
    _handle_run_script,
    _handle_validate_script,
    _persist_script,
    _save_toolbox_tool,
)
from atlasgeo_ai.gateway.local_tools.workflows import (
    _adapter_call,
    _handle_job_confirmation,
    _handle_job_watch,
    _handle_workflow_canvas,
    _handle_workflow_info,
    _handle_workflow_job,
    _handle_workflow_list,
    _handle_workflow_run,
    _handle_workflow_save,
    _recipe_payload,
)
from atlasgeo_ai.gateway.local_tools.workspaces import (
    _handle_biblioteca_find,
    _handle_biblioteca_list,
    _handle_workspace_catalog,
    _handle_workspace_list,
)

__all__ = [
    "ATLASGEO_TOOLS_KEY",
    "TOOLBOX_SERVERS",
    "_adapter_call",
    "_clamp_timeout",
    "_handle_biblioteca_find",
    "_handle_biblioteca_list",
    "_handle_brain_list",
    "_handle_brain_read",
    "_handle_brain_search",
    "_handle_db_create",
    "_handle_db_extract_layer",
    "_handle_db_migrate",
    "_handle_db_save_layers",
    "_handle_enable_extension",
    "_handle_find_tool",
    "_handle_geometry_preflight",
    "_handle_job_confirmation",
    "_handle_job_watch",
    "_handle_list_scripts",
    "_handle_log_execution",
    "_handle_memory_search",
    "_handle_postgis_query",
    "_handle_read_memory",
    "_handle_run_script",
    "_handle_spatial_db_create_index",
    "_handle_spatial_db_write",
    "_handle_validate_script",
    "_handle_workflow_canvas",
    "_handle_workflow_info",
    "_handle_workflow_job",
    "_handle_workflow_list",
    "_handle_workflow_run",
    "_handle_workflow_save",
    "_handle_workspace_catalog",
    "_handle_workspace_list",
    "_persist_script",
    "_recipe_payload",
    "_rows_to_serializable",
    "_save_toolbox_tool",
    "build_local_tools",
    "compact_migration_report",
]
