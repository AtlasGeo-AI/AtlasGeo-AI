# ==============================================================================
# SCRIPT_ID: views_cli_package
# DESCRIPTION: Paquete de la vista CLI de AtlasAI. Contiene UNICAMENTE la capa
#   de presentacion por consola, dividida por responsabilidad:
#     common.py   : helpers compartidos (_print, _ns, _interactive)
#     ux.py       : estilo ANSI, banner y reglas
#     parser.py   : construccion de argparse (build_parser)
#     handlers.py : comandos (_cmd_*) que orquestan atlas_ai/tools/
#     menu.py     : menu interactivo (MENU, interactive_menu)
#     main.py     : entry, dispatch y banner
#   La logica de dominio vive en atlas_ai/tools/. Expone `app` como entry point
#   del script instalable `atlas-ai` (pyproject.toml).
# INPUTS: {"main.main": "entry point"}
# OUTPUTS: {"modulos": "common, ux, parser, handlers, menu, main"}
# DEPENDENCIES: [atlas_ai.tools]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any


def app(argv: list[str] | None = None) -> Any:
    """Entry point del script `atlas-ai` (import perezoso para evitar ciclos)."""
    from atlas_ai.views.cli.main import main

    return main(argv)


__all__ = ["app"]