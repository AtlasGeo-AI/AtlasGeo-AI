"""
AtlasGeo AI — Módulo compartido de logging y rutas para todos los servidores MCP.

Todos los MCP servers deben importar `get_logger()` desde aquí en lugar de
definir su propio logger, para que los logs se centralicen en `logs/` del perfil
de usuario (~/.atlasgeo/logs).
"""

import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from atlasgeo_ai.paths import (
    generated_scripts_dir,
    logs_dir,
    repo_root,
)

try:
    from dotenv import load_dotenv

    load_dotenv(repo_root() / ".env")
except ImportError:
    pass

DIR_LOG = Path(os.getenv("LOGS_PATH", str(logs_dir())))
DIR_SCRIPTS = Path(os.getenv("SCRIPTS_PATH", str(generated_scripts_dir())))


def get_logger(name: str, server_name: str = "atlasgeo") -> logging.Logger:
    _logger = logging.getLogger(name)

    if not _logger.handlers:
        _logger.setLevel(logging.INFO)

        formatter = logging.Formatter(
            fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        stderr_h = logging.StreamHandler(sys.stderr)
        stderr_h.setLevel(logging.WARNING)
        stderr_h.setFormatter(formatter)
        _logger.addHandler(stderr_h)

        try:
            os.makedirs(DIR_LOG, exist_ok=True)
            file_h = RotatingFileHandler(DIR_LOG / f"{server_name}.log", maxBytes=2 * 1024 * 1024, backupCount=3)
            file_h.setLevel(logging.DEBUG)
            file_h.setFormatter(formatter)
            _logger.addHandler(file_h)
        except OSError as exc:  # perfil de solo lectura / disco lleno: el MCP debe arrancar igual, solo con stderr
            _logger.warning(f"sin log en archivo ({DIR_LOG}): {exc}")

    return _logger