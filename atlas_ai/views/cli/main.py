# ==============================================================================
# SCRIPT_ID: views_cli_main
# DESCRIPTION: Entry principal de la vista CLI de AtlasAI. Construye el parser,
#   despacha el subcomando a su handler (_run_command) o arranca el menu
#   interactivo si no recibe argumentos. Sin LLM.
# INPUTS: {"argv": "list[str] | None"}
# OUTPUTS: {"int": "0 exitoso"}
# DEPENDENCIES: [views.cli.parser, views.cli.handlers, views.cli.menu, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlas_ai.views.cli import ux  # noqa: E402
from atlas_ai.views.cli.common import _interactive  # noqa: E402
from atlas_ai.views.cli.handlers import (  # noqa: E402, F401
    _cmd_add_mcp,
    _cmd_add_postgis,
    _cmd_add_skill,
    _cmd_add_spatial_db,
    _cmd_add_workspace,
    _cmd_detect,
    _cmd_graphify,
    _cmd_install,
    _cmd_list,
    _cmd_list_postgis,
    _cmd_list_spatial_dbs,
    _cmd_list_workspaces,
    _cmd_project,
    _cmd_rescan_workspace,
    _cmd_rm,
    _cmd_rm_mcp,
    _cmd_rm_postgis,
    _cmd_rm_spatial_db,
    _cmd_rm_workspace,
    _cmd_setup,
    _cmd_ui,
    _cmd_update_mcp,
    _cmd_use,
)
from atlas_ai.views.cli.menu import interactive_menu  # noqa: E402
from atlas_ai.views.cli.parser import build_parser  # noqa: E402


def _run_command(name: str, args: argparse.Namespace) -> None:
    dispatch = {
        "detect": _cmd_detect,
        "install": _cmd_install,
        "setup": _cmd_setup,
        "add-mcp": _cmd_add_mcp,
        "rm-mcp": _cmd_rm_mcp,
        "update-mcp": _cmd_update_mcp,
        "use": _cmd_use,
        "graphify": _cmd_graphify,
        "add-skill": _cmd_add_skill,
        "add-spatial-db": _cmd_add_spatial_db,
        "list-spatial-dbs": _cmd_list_spatial_dbs,
        "rm-spatial-db": _cmd_rm_spatial_db,
        "add-postgis": _cmd_add_postgis,
        "list-postgis": _cmd_list_postgis,
        "rm-postgis": _cmd_rm_postgis,
        "add-workspace": _cmd_add_workspace,
        "list-workspaces": _cmd_list_workspaces,
        "rescan-workspace": _cmd_rescan_workspace,
        "rm-workspace": _cmd_rm_workspace,
        "project": _cmd_project,
        "list": _cmd_list,
        "rm": _cmd_rm,
        "ui": _cmd_ui,
    }
    dispatch[name](args)


def _print_banner() -> None:
    if _interactive():
        print(ux.banner())


def main(argv: list[str] | None = None) -> None:
    ux.enable_ansi()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        if _interactive():
            interactive_menu()
        else:
            parser.print_help()
        return
    _print_banner()
    _run_command(args.command, args)


if __name__ == "__main__":
    main()