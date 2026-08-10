"""
AtlasAI — Módulo compartido de logging y rutas para todos los servidores MCP.

Todos los MCP servers deben importar `get_logger()` desde aquí en lugar de
definir su propio logger, para que los logs se centralicen en `logs/` de la raíz.
"""

import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

try:
    from dotenv import load_dotenv
    _repo_root = Path(__file__).resolve().parent.parent
    load_dotenv(_repo_root / ".env")
except ImportError:
    _repo_root = Path(__file__).resolve().parent.parent

DIR_LOG = Path(os.getenv("LOGS_PATH", str(_repo_root / "logs")))
DIR_SCRIPTS = Path(os.getenv("SCRIPTS_PATH", str(_repo_root / "generated_scripts")))


def get_logger(name: str, server_name: str = "atlas") -> logging.Logger:
    _logger = logging.getLogger(name)

    if not _logger.handlers:
        os.makedirs(DIR_LOG, exist_ok=True)
        log_file = DIR_LOG / f"{server_name}.log"

        _logger.setLevel(logging.INFO)

        formatter = logging.Formatter(
            fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        stderr_h = logging.StreamHandler(sys.stderr)
        stderr_h.setLevel(logging.WARNING)
        stderr_h.setFormatter(formatter)
        _logger.addHandler(stderr_h)

        file_h = RotatingFileHandler(log_file, maxBytes=2 * 1024 * 1024, backupCount=3)
        file_h.setLevel(logging.DEBUG)
        file_h.setFormatter(formatter)
        _logger.addHandler(file_h)

    return _logger