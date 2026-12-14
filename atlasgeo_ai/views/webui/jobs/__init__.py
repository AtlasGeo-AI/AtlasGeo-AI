"""Motor de jobs de la WebUI: cada accion (instalar dependencias, procesos LiDAR, escanear un workspace...)
corre como un Job cuya salida se guarda en un buffer y se transmite por SSE. Sin LLM.

`job` (Job y su log), `runner` (JobRunner), `process` (subprocesos y rutas seguras), `handlers_*` (un modulo
por area), `registry` (tipo -> handler y titulo) y `state` (lo que la WebUI pide al cargar). Este paquete
re-exporta lo que usan las rutas de la WebUI y los tests."""

from __future__ import annotations

from atlasgeo_ai.views.webui.jobs.handlers_lidar import (
    _lidar_out,
    h_lidar_chm,
    h_lidar_clip_points,
)
from atlasgeo_ai.views.webui.jobs.handlers_system import (
    h_add_spatial_dbs,
    h_delete_file,
    h_edit_postgis,
    h_edit_skill,
    h_edit_spatial_db,
    h_install_envi_extension,
    h_install_metashape_bridge,
    h_rename_file,
)
from atlasgeo_ai.views.webui.jobs.handlers_workflows import (
    h_set_workflows_folder,
)
from atlasgeo_ai.views.webui.jobs.handlers_workspaces import (
    biblioteca_catalog,
    h_add_workspace,
    h_edit_workspace,
    workspace_catalog,
)
from atlasgeo_ai.views.webui.jobs.job import (
    Job,
    JobCancelled,
)
from atlasgeo_ai.views.webui.jobs.process import (
    _exec,
    _move_to_trash,
    _within_workspace,
    _workspace_containing,
)
from atlasgeo_ai.views.webui.jobs.registry import (
    HANDLERS,
    TITLES,
)
from atlasgeo_ai.views.webui.jobs.runner import (
    JobRunner,
)
from atlasgeo_ai.views.webui.jobs.state import (
    state,
)

__all__ = [
    "HANDLERS",
    "Job",
    "JobCancelled",
    "JobRunner",
    "TITLES",
    "_exec",
    "_lidar_out",
    "_move_to_trash",
    "_within_workspace",
    "_workspace_containing",
    "biblioteca_catalog",
    "h_add_spatial_dbs",
    "h_add_workspace",
    "h_delete_file",
    "h_edit_postgis",
    "h_edit_skill",
    "h_edit_spatial_db",
    "h_edit_workspace",
    "h_install_envi_extension",
    "h_install_metashape_bridge",
    "h_lidar_chm",
    "h_lidar_clip_points",
    "h_rename_file",
    "h_set_workflows_folder",
    "state",
    "workspace_catalog",
]
