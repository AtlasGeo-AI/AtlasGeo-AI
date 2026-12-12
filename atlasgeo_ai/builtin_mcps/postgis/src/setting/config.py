import os

from atlasgeo_ai.paths import load_env
from atlasgeo_ai.tools.config_store import PG_DEFAULT_HOST, PG_DEFAULT_PORT

load_env()   # .env del repo y del perfil, misma regla que el resto de AtlasGeo

# Credenciales de conexión a PostGIS (configurables vía .env).
DB_USER = os.getenv("POSTGRES_USER", "postgres")
# SIN contraseña por defecto: una credencial inventada ("postgres") enmascara el error real y fomenta dejar
# instancias con la clave de fabrica. Si falta, get_pool() lanza un error claro (ver require_password).
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD") or None
DB_HOST = os.getenv("POSTGRES_HOST", PG_DEFAULT_HOST)
DB_PORT = os.getenv("POSTGRES_PORT", str(PG_DEFAULT_PORT))
DB_NAME = os.getenv("POSTGRES_DB", "postgis_db")

# Tiempos maximos (segundos / ms) del pool: ninguna consulta del LLM puede colgar el servidor.
COMMAND_TIMEOUT_S = float(os.getenv("POSTGRES_COMMAND_TIMEOUT", "60"))
STATEMENT_TIMEOUT_MS = int(os.getenv("POSTGRES_STATEMENT_TIMEOUT_MS", "30000"))


class MissingPasswordError(RuntimeError):
    """No hay POSTGRES_PASSWORD configurada."""


def require_password(password: "str | None") -> str:
    """Devuelve la contraseña o lanza un error accionable (sin valor por defecto)."""
    if not password:
        raise MissingPasswordError(
            "falta POSTGRES_PASSWORD: define la variable de entorno o agregala al .env de la raiz del repo "
            "(POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB)."
        )
    return password
