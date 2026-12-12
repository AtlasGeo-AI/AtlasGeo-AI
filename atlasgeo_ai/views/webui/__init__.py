"""WebUI de AtlasGeo AI: panel FastAPI (server), rutas de la API (routes/) y cada pestaña (views/, con @view).

La app se importa al pedirla (`from atlasgeo_ai.views.webui import run_server`): importar una constante o un submodulo
ligero del paquete no carga FastAPI ni todas las rutas.
"""

from __future__ import annotations

from typing import Any

WEBUI_DEFAULT_PORT = 8787

__all__ = ["WEBUI_DEFAULT_PORT", "app", "run_server"]


def __getattr__(name: str) -> Any:
    if name in ("app", "run_server"):
        from atlasgeo_ai.views.webui import server

        return getattr(server, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
