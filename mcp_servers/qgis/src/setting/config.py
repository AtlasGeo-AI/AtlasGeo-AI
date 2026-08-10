import os
import struct
from pathlib import Path

# Cargar .env del proyecto raíz para rutas centralizadas
try:
    from dotenv import load_dotenv
    # mcp_servers/qgis/src/setting/ -> proyecto raíz (5 niveles arriba)
    _repo_root = Path(__file__).resolve().parent.parent.parent.parent.parent
    load_dotenv(_repo_root / ".env")
except ImportError:
    _repo_root = Path(__file__).resolve().parent.parent.parent.parent.parent

# Logs centralizados en la raíz del proyecto
DIR_LOG = Path(os.getenv("LOGS_PATH", str(_repo_root / "logs")))
# Scripts generados por el LLM a través de este servidor
GENERATED_SCRIPTS_PATH = Path(os.getenv("SCRIPTS_PATH", str(_repo_root / "generated_scripts"))) / "qgis"
# Skills (propio del plugin QGIS)
PATH_SKILLS = os.getenv("SKILLS_PATH", str(_repo_root / "skills"))

# Rutas de conexión a Memoria y Conocimiento
OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", str(_repo_root / "vault_obsidian"))

# Static constants
RECV_CHUNK_SIZE = 65536
TIMEOUT_DEFAULT = 30

RECV_CHUNK_SIZE = 65536
MAX_MESSAGE_SIZE = 10 * 1024 * 1024
HEADER_STRUCT = struct.Struct(">I")

# Environment Variables (Configurable settings)
PORT = int(os.environ.get("QGIS_MCP_PORT", 9876))
HOST = os.environ.get("QGIS_MCP_HOST", "localhost")