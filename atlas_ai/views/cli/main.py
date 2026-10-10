# ==============================================================================
# SCRIPT_ID: views_cli_main
# DESCRIPTION: Entry principal de la vista CLI de AtlasAI. Construye el parser,
#   despacha el subcomando a su handler (_run_command) o muestra el banner si no
#   recibe argumentos. Sin LLM.
# INPUTS: {"argv": "list[str] | None"}
# OUTPUTS: {"int": "0 exitoso"}
# DEPENDENCIES: [views.cli.parser, views.cli.handlers, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlas_ai.views.cli import ux  # noqa: E402
from atlas_ai.views.cli.handlers import (  # noqa: E402, F401
    _cmd_add_workspace,
    _cmd_arcgis,
    _cmd_experts,
    _cmd_gee,
    _cmd_brains,
    _cmd_detect,
    _cmd_doctor,
    _cmd_gateway,
    _cmd_capabilities,
    _cmd_graphify,
    _cmd_ingest,
    _cmd_report,
    _cmd_install,
    _cmd_lidar,
    _cmd_init,
    _cmd_list_workspaces,
    _cmd_mcp,
    _cmd_memory,
    _cmd_postgis,
    _cmd_project,
    _cmd_rescan_workspace,
    _cmd_rm_workspace,
    _cmd_setup,
    _cmd_skill,
    _cmd_spatialite,
    _cmd_ui,
    _cmd_update,
    _cmd_use,
    _cmd_workspace,
)
from atlas_ai.views.cli.parser import build_parser  # noqa: E402


def _run_command(name: str, args: argparse.Namespace) -> None:
    dispatch = {
        "detect": _cmd_detect,
        "install": _cmd_install,
        "init": _cmd_init,
        "brains": _cmd_brains,
        "setup": _cmd_setup,
        "mcp": _cmd_mcp,
        "skill": _cmd_skill,
        "spatialite": _cmd_spatialite,
        "postgis": _cmd_postgis,
        "use": _cmd_use,
        "graphify": _cmd_graphify,
        "add-workspace": _cmd_add_workspace,
        "list-workspaces": _cmd_list_workspaces,
        "rescan-workspace": _cmd_rescan_workspace,
        "rm-workspace": _cmd_rm_workspace,
        "project": _cmd_project,
        "workspace": _cmd_workspace,
        "lidar": _cmd_lidar,
        "arcgis": _cmd_arcgis,
        "experts": _cmd_experts,
        "gee": _cmd_gee,
        "update": _cmd_update,
        "ui": _cmd_ui,
        "memory": _cmd_memory,
        "doctor": _cmd_doctor,
        "gateway": _cmd_gateway,
        "ingest": _cmd_ingest,
        "report": _cmd_report,
        "capabilities": _cmd_capabilities,
    }
    try:
        dispatch[name](args)
    except SystemExit as exc:
        msg = str(exc).strip()
        if msg and msg not in ("0", "None"):
            print(ux.err(f"  {msg}\n"))


def main(argv: list[str] | None = None) -> None:
    ux.enable_ansi()
    parser = build_parser()
    args = parser.parse_args(argv)

    print(ux.banner())
    if args.command is None:
        return
    _run_command(args.command, args)


if __name__ == "__main__":
    main()