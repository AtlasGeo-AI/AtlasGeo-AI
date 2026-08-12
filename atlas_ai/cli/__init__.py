# ==============================================================================
# SCRIPT_ID: cli_package
# DESCRIPTION: Paquete del CLI determinista de AtlasAI (Fases 4 y 5).
#   config_store (atlas_config.json), clients (autodetección), installer,
#   mcp_mgr (plugins MCP), resources (skills/agentes/proveedores) y webui.
#   Expone `app` como entry point del script instalable `atlas-ai`
#   (pyproject.toml: atlas-ai = "atlas_ai.cli:app").
# INPUTS: {"cli.cli.main": "entry point"}
# OUTPUTS: {"modulos": "config_store, clients, installer, mcp_mgr, resources, webui, cli"}
# DEPENDENCIES: [stdlib]
# ==============================================================================

from __future__ import annotations

from typing import Any


def app(argv: list[str] | None = None) -> Any:
    """Entry point del script `atlas-ai` (import perezoso para evitar ciclos)."""
    from atlas_ai.cli.cli import main

    return main(argv)


__all__ = ["app"]
