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
    files,
    graphify,
    lidar,
    map_view,
    mcps,
    projects,
    reports,
    skills,
    system,
    workflow,
    workspaces,
)

__all__ = ["registry", "dashboard", "skills", "mcps", "databases", "files",
           "workspaces", "projects", "graphify", "system", "map_view", "workflow", "lidar", "reports", "brain"]