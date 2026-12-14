"""Donde esta rustgis-cli y si la app de escritorio tiene el MCP Relay encendido.

Sin dependencias del servidor ni de la caja de herramientas: los dos lo importan de aqui.
"""

from __future__ import annotations

import os
import shutil
import socket
from pathlib import Path

DEFAULT_RELAY_PORT = 8767


def cli_path() -> str | None:
    """Ruta de rustgis-cli: RUSTGIS_CLI_PATH (la fija el instalador) o el PATH."""
    explicit = os.getenv("RUSTGIS_CLI_PATH", "").strip()
    if explicit and Path(explicit).is_file():
        return explicit
    return shutil.which("rustgis-cli")


def relay_port() -> int:
    """Puerto del MCP Relay de la app: RUSTGIS_RELAY_PORT o el de fabrica."""
    try:
        return int(os.getenv("RUSTGIS_RELAY_PORT", "") or DEFAULT_RELAY_PORT)
    except ValueError:
        return DEFAULT_RELAY_PORT


def relay_open(port: int | None = None) -> bool:
    """¿Hay una app de RustGIS con el MCP Relay encendido? (solo loopback, puerto 8767 por defecto)."""
    try:
        with socket.create_connection(("127.0.0.1", port or relay_port()), timeout=0.4):
            return True
    except OSError:
        return False
