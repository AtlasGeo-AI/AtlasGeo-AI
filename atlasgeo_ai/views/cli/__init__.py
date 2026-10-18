# ==============================================================================
# SCRIPT_ID: views_cli_package
# DESCRIPTION: Paquete de la vista CLI de AtlasGeo AI. Contiene UNICAMENTE la capa
#   de presentacion por consola, dividida por responsabilidad:
#     common.py   : helpers compartidos (_print, _ns, _interactive)
#     ux.py       : estilo ANSI, banner y reglas
#     parser.py   : construccion de argparse (build_parser)
#     handlers.py : comandos (_cmd_*) que orquestan atlasgeo_ai/commands/ y tools/
#     main.py     : entry, dispatch y banner
#   La logica de dominio vive en atlasgeo_ai/commands/ y atlasgeo_ai/tools/. Expone
#   `app` como entry point del script instalable `atlasgeo` (pyproject.toml).
# INPUTS: {"main.main": "entry point"}
# OUTPUTS: {"modulos": "common, ux, parser, handlers, main"}
# DEPENDENCIES: [atlasgeo_ai.commands, atlasgeo_ai.tools]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from typing import Any


def app(argv: list[str] | None = None) -> Any:
    """Entry point del script `atlasgeo` (import perezoso para evitar ciclos)."""
    from atlasgeo_ai.views.cli.main import main

    return main(argv)


__all__ = ["app"]