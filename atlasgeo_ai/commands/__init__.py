"""Paquete de comandos CLI de AtlasGeo AI (FASES 3, 4 y 5). Cada módulo agrupa la lógica de un recurso:
mcp_cmd.py (MCPs), skill_cmd.py (skills), db_cmd.py (BD espaciales: spatialite/postgis) y workspace_cmd.py
(gestión de workspaces). Se registran en views.cli.parser y se despachan desde views.cli.main. Sin LLM."""

from __future__ import annotations

__all__ = ["mcp_cmd", "skill_cmd", "db_cmd", "workspace_cmd"]
