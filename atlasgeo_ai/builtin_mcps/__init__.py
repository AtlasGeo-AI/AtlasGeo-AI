"""
AtlasGeo AI — Servidores MCP de fábrica.

Al importar cualquier servidor se carga el `.env` raíz y su log queda enrutado a `~/.atlasgeo/logs/<servidor>.log`
(ver `atlasgeo_ai.core.logs`): cada módulo solo usa `logging.getLogger(__name__)`. La base común de un servidor
(log de cada tool) está en `atlasgeo_ai.builtin_mcps.server_kit`.
"""

from atlasgeo_ai.core.logs import install_server_logs
from atlasgeo_ai.paths import repo_root

try:
    from dotenv import load_dotenv

    load_dotenv(repo_root() / ".env")
except ImportError:
    pass

install_server_logs()
