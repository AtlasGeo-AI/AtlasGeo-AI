"""Ciclo de vida del servidor FastMCP: arranque sin conectar a QGIS y cierre limpio de la conexion."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP

from src.mcp_qgis import connection
from src.setting.config import HOST, resolve_port
from src.setting.logger import get_logger

logger = get_logger("QgisMCPServer")


@asynccontextmanager
async def server_lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    """FastMCP lifespan context manager — handles startup and graceful shutdown.

    On startup the server only logs the target QGIS address; the actual TCP
    connection is deferred to the first tool call so QGIS does not need to be
    running before the MCP server starts.

    On shutdown the persistent ``QgisMCPClient`` connection is closed cleanly.
    """
    logger.info(
        f"QgisMCPServer starting up (will connect to QGIS at {HOST}:{resolve_port()} on first call)"
    )
    try:
        yield {}
    finally:
        if connection.is_connected():
            logger.info("Disconnecting from QGIS on shutdown")
            await connection.invalidate_connection()
        logger.info("QgisMCPServer shut down")
