import os
import struct
from pathlib import Path

from atlas_ai.paths import (
    generated_scripts_dir,
    logs_dir,
    repo_root,
    user_skills_dir,
)

# Cargar .env del proyecto raíz para rutas centralizadas
try:
    from dotenv import load_dotenv

    _repo_root = repo_root()
    load_dotenv(_repo_root / ".env")
except ImportError:
    _repo_root = repo_root()

# Logs centralizados en el perfil del usuario (~/.atlasai/logs)
DIR_LOG = Path(os.getenv("LOGS_PATH", str(logs_dir())))
# Scripts generados por el LLM a través de este servidor
GENERATED_SCRIPTS_PATH = Path(os.getenv("SCRIPTS_PATH", str(generated_scripts_dir()))) / "qgis"
# Skills base (inmutables, dentro del paquete atlas_ai/builtin_skills)
PATH_SKILLS = os.getenv("SKILLS_PATH", str(_repo_root / "atlas_ai" / "builtin_skills"))
USER_SKILLS_PATH = str(user_skills_dir())

# Rutas de conexiÃ³n a Memoria y Conocimiento
OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", str(_repo_root / "obsidian"))

# Static constants
RECV_CHUNK_SIZE = 65536
TIMEOUT_DEFAULT = 30

RECV_CHUNK_SIZE = 65536
MAX_MESSAGE_SIZE = 10 * 1024 * 1024
HEADER_STRUCT = struct.Struct(">I")

# Environment Variables (Configurable settings)
PORT = int(os.environ.get("QGIS_MCP_PORT", 9876))
HOST = os.environ.get("QGIS_MCP_HOST", "localhost")