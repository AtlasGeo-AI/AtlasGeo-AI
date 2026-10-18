# ==============================================================================
# SCRIPT_ID: views_webui_package
# DESCRIPTION: Paquete de la WebUI de AtlasGeo AI. Divide el panel FastAPI en
#   modulos pequenos: server (FastAPI + endpoints), page (shell/CSS/JS),
#   registry (auto-registro de vistas), helpers/icons y views/ (cada herramienta
#   del panel). Para anadir una herramienta: crea un modulo en views/ con
#   @view(...) y anade el import en views/__init__.py. Sin LLM.
# INPUTS: {}
# OUTPUTS: {"run_server": "arranca el panel en http://127.0.0.1:8787"}
# DEPENDENCIES: [views.webui.server]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.views.webui.server import app, run_server

__all__ = ["app", "run_server"]