import json
import logging
import os
import struct
from pathlib import Path

from atlasgeo_ai.core.logs import log_dir
from atlasgeo_ai.paths import (
    repo_root,
    qgis_port_path,
    qgis_token_path,
    tools_dir,
    user_skills_dir,
)

# Cargar .env del proyecto raíz para rutas centralizadas
try:
    from dotenv import load_dotenv

    _repo_root = repo_root()
    load_dotenv(_repo_root / ".env")
except ImportError:
    _repo_root = repo_root()

# Logs centralizados en el perfil del usuario (~/.atlasgeo/logs)
DIR_LOG = log_dir()
# Tools reutilizables de QGIS: las carga el grupo AtlasGeo-AI de la Caja de herramientas (plugin y modo sin ventana)
QGIS_TOOLS_PATH = Path(os.getenv("QGIS_TOOLS_PATH", str(tools_dir("qgis"))))
# Skills base (inmutables, dentro del paquete atlasgeo_ai/builtin_skills)
PATH_SKILLS = os.getenv("SKILLS_PATH", str(_repo_root / "atlasgeo_ai" / "builtin_skills"))
USER_SKILLS_PATH = str(user_skills_dir())



def _env_number(name: str, default, cast=int):
    """Lee una variable numerica del entorno; si no es valida usa `default` y avisa (nunca rompe el import)."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return cast(str(raw).strip())
    except ValueError:
        logging.getLogger(__name__).warning(
            "%s=%r no es un numero valido; se usa %r", name, raw, default
        )
        return default


HEADER_STRUCT = struct.Struct(">I")

# Environment Variables (Configurable settings)
PORT = _env_number("QGIS_MCP_PORT", 9876)
# 127.0.0.1 y no "localhost": el plugin escucha solo en IPv4 (QHostAddress.LocalHost) y en Windows "localhost" se
# intenta primero por IPv6 (::1), que tarda ~2 s en rechazarse; la sonda de QGIS abierto (0,5 s) lo daba por cerrado.
HOST = os.environ.get("QGIS_MCP_HOST", "127.0.0.1")
# Segundos de espera de una respuesta (comandos rapidos) y de comandos largos (run_processing, codigo...)
TIMEOUT_DEFAULT = _env_number("QGIS_MCP_TIMEOUT", 30.0, float)
TIMEOUT_LONG = max(TIMEOUT_DEFAULT, _env_number("QGIS_MCP_TIMEOUT_LONG", 600.0, float))

# --- Autenticacion y puerto compartidos con el plugin (un solo origen de verdad) -------------------------
# El plugin genera el token la primera vez y escribe puerto y token donde dicen qgis_token_path/qgis_port_path.
def token_file() -> Path:
    return qgis_token_path()


def port_file() -> Path:
    return qgis_port_path()


def auth_enabled() -> bool:
    """QGIS_MCP_AUTH=0 desactiva el handshake (solo para depurar; debe coincidir con el entorno de QGIS)."""
    return os.environ.get("QGIS_MCP_AUTH", "1").strip().lower() not in ("0", "false", "no", "off")


def read_token() -> str:
    """Token del handshake: variable QGIS_MCP_TOKEN o el archivo que escribe el plugin ('' si no existe)."""
    env = os.environ.get("QGIS_MCP_TOKEN", "").strip()
    if env:
        return env
    try:
        return token_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def resolve_port() -> int:
    """Puerto del plugin: QGIS_MCP_PORT si esta definido; si no, el que el plugin escribio; si no, 9876."""
    if str(os.environ.get("QGIS_MCP_PORT", "")).strip():
        return PORT
    try:
        data = json.loads(port_file().read_text(encoding="utf-8"))
        port = int(data.get("port"))
        if 1 <= port <= 65535:
            return port
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return PORT
