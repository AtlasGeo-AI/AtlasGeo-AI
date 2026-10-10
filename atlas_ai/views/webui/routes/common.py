# ==============================================================================
# SCRIPT_ID: views_webui_routes_common
# DESCRIPTION: Helpers compartidos por los routers de la WebUI: el JobRunner unico,
#   resolucion de rutas y comprobacion de que una ruta vive en un workspace.
# INPUTS: {"path": "str"}
# OUTPUTS: {"Path|bool": "ruta absoluta / permitido"}
# DEPENDENCIES: [atlas_ai.tools.console]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
from pathlib import Path

from atlas_ai.tools import console

runner = console.JobRunner()


def _abs(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (Path.cwd() / p)


def _within(path: Path) -> bool:
    """El path debe vivir dentro de un workspace registrado o del repo."""
    base = _abs(os.getcwd())
    try:
        path.resolve().relative_to(base)
        return True
    except ValueError:
        pass
    config = console.AtlasConfig()
    for w in config.list_workspaces().values():
        wp = _abs(w["path"])
        try:
            path.resolve().relative_to(wp)
            return True
        except ValueError:
            continue
    return False
