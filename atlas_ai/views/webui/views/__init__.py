# ==============================================================================
# SCRIPT_ID: views_webui_views_pkg
# DESCRIPTION: Paquete de vistas de la WebUI. Importar este modulo registra
#   todas las vistas en el registry (cada archivo usa @view(...)). Para anadir
#   una herramienta nueva: crea un archivo aqui, usa @view(key, label, ...) y
#   agrégalo al import listado abajo.
# INPUTS: {}
# OUTPUTS: {"registro": "completado al importar"}
# DEPENDENCIES: [views.webui.registry]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from atlas_ai.views.webui import registry  # noqa: F401  (garantiza el modulo)
from atlas_ai.views.webui.views import (  # noqa: F401
    brain,
    dashboard,
    databases,
    documents,
    files,
    gee,
    graphify,
    lidar,
    mcps,
    reports,
    skills,
    supabase,
    system,
    workflow,
    workspaces,
)

__all__ = ["registry", "dashboard", "skills", "mcps", "databases", "files",
           "workspaces", "graphify", "system", "workflow", "lidar", "reports", "brain", "documents", "gee", "supabase"]