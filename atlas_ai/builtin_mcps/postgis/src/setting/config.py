import os
from pathlib import Path

from atlas_ai.paths import logs_dir

# Logs centralizados en el perfil del usuario (~/.atlasai/logs).
# Nunca se escriben dentro de la carpeta del propio MCP (norma AGENTS.md).
DIR_LOG = Path(os.getenv("LOGS_PATH", str(logs_dir())))

# Credenciales de conexión a PostGIS (configurables vía .env).
DB_USER = os.getenv("POSTGRES_USER", "postgres")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")
DB_HOST = os.getenv("POSTGRES_HOST", "localhost")
DB_PORT = os.getenv("POSTGRES_PORT", "5432")
DB_NAME = os.getenv("POSTGRES_DB", "postgis_db")
