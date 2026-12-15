"""Ciclo de vida del servidor FastMCP: arranque sin conectar a QGIS y cierre limpio de la conexion."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis import connection
from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis.config import HOST, resolve_port

logger = logging.getLogger(__name__)


@asynccontextmanager
async def server_lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    """FastMCP lifespan context manager — handles startup and graceful shutdown.

    On startup the server only logs the target QGIS address; the actual TCP
    connection is deferred to the first tool call so QGIS does not need to be
    running before the MCP server starts.

    On shutdown the persistent ``QgisMCPClient`` connection is closed cleanly.
    """
    logger.info(
        "QgisMCPServer starting up (will connect to QGIS at %s:%s on first call)", HOST, resolve_port()
    )
    try:
        yield {}
    finally:
        if connection.is_connected():
            logger.info("Disconnecting from QGIS on shutdown")
            await connection.invalidate_connection()
        logger.info("QgisMCPServer shut down")
