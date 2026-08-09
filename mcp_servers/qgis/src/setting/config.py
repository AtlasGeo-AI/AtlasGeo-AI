import os
import struct
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
# Defining the path
DIR_LOG = BASE_DIR / "log"
PATH_SKILLS = os.getenv("PATH_SKILLS", "Skills")

# Static constants
RECV_CHUNK_SIZE = 65536
TIMEOUT_DEFAULT = 30

RECV_CHUNK_SIZE = 65536
MAX_MESSAGE_SIZE = 10 * 1024 * 1024
HEADER_STRUCT = struct.Struct(">I")

# Environment Variables (Configurable settings)
PORT = int(os.environ.get("QGIS_MCP_PORT", 9876))
HOST = os.environ.get("QGIS_MCP_HOST", "localhost")
