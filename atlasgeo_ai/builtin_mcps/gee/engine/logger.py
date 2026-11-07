"""Logger del MCP de GEE (se escribe en ~/.atlasgeo/logs/gee.log)."""

from __future__ import annotations

from atlasgeo_ai.builtin_mcps import get_logger


log = get_logger("gee-mcp", server_name="gee")
