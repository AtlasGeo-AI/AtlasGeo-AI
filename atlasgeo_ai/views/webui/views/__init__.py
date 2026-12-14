"""Paquete de vistas de la WebUI. Importar este modulo registra todas las vistas en el registry (cada archivo usa
@view(...)). Para anadir una herramienta nueva: crea un archivo aqui, usa @view(key, label, ...) y agrégalo al
import listado abajo."""

from __future__ import annotations

from atlasgeo_ai.views.webui import registry  # garantiza el modulo
from atlasgeo_ai.views.webui.views import (  # noqa: F401
    atlas_tools,
    biblioteca,
    brain,
    colab,
    config,
    dashboard,
    databases,
    documents,
    files,
    gee,
    lidar,
    skills,
    supabase,
    system,
    tools,
    workflow,
    workspaces,
)

__all__ = ["registry", "biblioteca", "dashboard", "skills", "databases", "files",
           "workspaces", "system", "tools", "workflow", "lidar", "brain", "documents", "gee", "supabase", "config"]