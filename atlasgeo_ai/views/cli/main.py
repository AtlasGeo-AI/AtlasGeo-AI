# ==============================================================================
# SCRIPT_ID: views_cli_main
# DESCRIPTION: Entry principal de la vista CLI de AtlasGeo AI. Construye el parser,
#   despacha el subcomando a su handler (_run_command) o muestra el banner si no
#   recibe argumentos. Sin LLM.
# INPUTS: {"argv": "list[str] | None"}
# OUTPUTS: {"int": "0 exitoso"}
# DEPENDENCIES: [views.cli.parser, views.cli.handlers, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlasgeo_ai.views.cli import ux  # noqa: E402
from atlasgeo_ai.views.cli.handlers import (  # noqa: E402, F401
    _cmd_add_workspace,
    _cmd_arcgis,
    _cmd_biblioteca,
    _cmd_envi,
    _cmd_experts,
    _cmd_gee,
    _cmd_migrate,
    _cmd_preflight,
    _cmd_supabase,
    _cmd_brains,
    _cmd_detect,
    _cmd_doctor,
    _cmd_gateway,
    _cmd_uninstall,
    _cmd_capabilities,
    _cmd_graphify,
    _cmd_ingest,
    _cmd_install,
    _cmd_lidar,
    _cmd_metashape,
    _cmd_rustgis,
    _cmd_vigilante,
    _cmd_confirmacion,
    _cmd_tools,
    _cmd_workflow,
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
    _cmd_workspace,
)
from atlasgeo_ai.views.cli.parser import build_parser  # noqa: E402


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
        "graphify": _cmd_graphify,
        "add-workspace": _cmd_add_workspace,
        "list-workspaces": _cmd_list_workspaces,
        "rescan-workspace": _cmd_rescan_workspace,
        "rm-workspace": _cmd_rm_workspace,
        "project": _cmd_project,
        "workspace": _cmd_workspace,
        "lidar": _cmd_lidar,
        "arcgis": _cmd_arcgis,
        "envi": _cmd_envi,
        "metashape": _cmd_metashape,
        "rustgis": _cmd_rustgis,
        "biblioteca": _cmd_biblioteca,
        "workflow": _cmd_workflow,
        "tools": _cmd_tools,
        "vigilante": _cmd_vigilante,
        "confirmacion": _cmd_confirmacion,
        "experts": _cmd_experts,
        "gee": _cmd_gee,
        "migrate": _cmd_migrate,
        "preflight": _cmd_preflight,
        "supabase": _cmd_supabase,
        "update": _cmd_update,
        "ui": _cmd_ui,
        "memory": _cmd_memory,
        "doctor": _cmd_doctor,
        "gateway": _cmd_gateway,
        "uninstall": _cmd_uninstall,
        "ingest": _cmd_ingest,
        "capabilities": _cmd_capabilities,
    }
    try:
        dispatch[name](args)
    except SystemExit as exc:
        code = exc.code
        if code is None or code == 0:
            return
        if isinstance(code, str):  # SystemExit("mensaje"): se imprime y sale con 1
            if code.strip():
                print(ux.err(f"  {code.strip()}\n"))
            sys.exit(1)
        sys.exit(code)  # codigo numerico: se propaga tal cual (sin imprimir "1")


def _debug() -> bool:
    return os.getenv("ATLASGEO_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")


def main(argv: list[str] | None = None) -> None:
    ux.enable_ansi()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        print(ux.banner())
        if args.command is None:
            return
        _run_command(args.command, args)
    except KeyboardInterrupt:
        # Ctrl+C: salida limpia (130 = convencion de shell), sin traceback.
        with contextlib.suppress(Exception):
            print("\n" + ux.warn("Cancelado por el usuario (Ctrl+C)."), file=sys.stderr)
        sys.exit(130)
    except BrokenPipeError:
        # `atlasgeo doctor | head`: el lector cerro la tuberia; no es un error.
        with contextlib.suppress(Exception):
            sys.stdout = open(os.devnull, "w")  # noqa: SIM115 - evita el 2o error al vaciar stdout
        sys.exit(0)
    except EOFError:
        print(ux.err("  Se esperaba una respuesta interactiva pero no hay entrada disponible "
                     "(usa --default / -y para modo desatendido)."), file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001 - ultimo recurso: mensaje claro en vez de traceback
        if _debug():
            raise
        print(ux.err(f"  Error inesperado ({type(exc).__name__}): {exc}"), file=sys.stderr)
        print(ux.dim("  Define ATLASGEO_DEBUG=1 para ver el traceback completo."), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()