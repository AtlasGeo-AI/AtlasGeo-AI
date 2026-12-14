"""Estado completo que la WebUI pide al cargar: workspaces, bases, Biblioteca, workflows y confirmaciones."""

from __future__ import annotations

import shutil
import sys
from typing import Any

from atlasgeo_ai.tools import projects, resources
from atlasgeo_ai.tools.config_store import PG_DEFAULT_PORT, AtlasConfig
from atlasgeo_ai.views.webui.jobs.handlers_workflows import _automation, _confirmations, _workflows_config, _workflows_listing
from atlasgeo_ai.views.webui.jobs.handlers_workspaces import _biblioteca_listing


def state() -> dict[str, Any]:
    from atlasgeo_ai.gateway.discovery import discover_mcps

    config = AtlasConfig()
    return {
        "active_workspaces": config.get_active_workspaces(),
        "active_workspace": config.get_active_workspace(),
        "skills": [{"name": k, "path": v.get("path", ""), "active": v.get("active", True)}
                   for k, v in resources.list_skills(config).items()],
        "mcps": [{"name": k, "path": v.get("path", ""), "entry": v.get("entry", ""), "active": True}
                 for k, v in discover_mcps().items()],
        "workspaces": [
            {"name": k, "path": v.get("path", ""), "counts": v.get("counts", {}),
             "scanned_at": v.get("scanned_at", ""), "active": bool(v.get("active", False)),
             "utm_zone": v.get("utm_zone", ""), "epsg": v.get("epsg", ""), "automatizacion": _automation(k)}
            for k, v in resources.list_workspaces(config).items()
        ],
        "spatial_dbs": [
            {"name": k, "path": v.get("path", "")}
            for k, v in resources.list_spatial_dbs(config).items()
        ],
        "biblioteca": _biblioteca_listing(),
        "workflows": _workflows_listing(),
        "workflows_cfg": _workflows_config(),
        "confirmaciones": _confirmations(),
        "postgis_conns": [
            {"name": k, "host": v.get("host", ""), "port": v.get("port", PG_DEFAULT_PORT),
             "user": v.get("user", ""), "dbname": v.get("dbname", ""),
             "password_set": bool(v.get("password", ""))}
            for k, v in resources.list_postgis_conns(config).items()
        ],
        "projects": projects.list(),
        "system": {
            "python": sys.executable,
            "uv": shutil.which("uv"),
            "git": shutil.which("git"),
        },
    }
