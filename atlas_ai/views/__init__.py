# ==============================================================================
# SCRIPT_ID: views_package
# DESCRIPTION: Contenedor de las capas de presentacion de AtlasAI:
#   - cli/    : vista CLI (common, ux, parser, handlers, menu, main), dividida
#               por responsabilidad.
#   - webui/  : panel FastAPI (dashboard + consola en vivo), dividido en vistas
#               modulares que se auto-registran con @view(...).
# Sin LLM. No importa nada en tiempo de import para evitar ciclos.
# INPUTS: {}
# OUTPUTS: {"submodulos": "cli/, webui/"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

__all__ = ["cli", "webui"]