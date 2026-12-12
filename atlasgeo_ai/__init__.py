# ==============================================================================
# SCRIPT_ID: atlasgeo_ai_package
# DESCRIPTION: Paquete raiz de AtlasGeo AI. Contiene el codigo fuente ejecutable e
#   inmutable del agente (gateway, cli, tools, ...). Los datos dinamicos del
#   usuario NUNCA se guardan aqui: viven en ~/.atlasgeo (ver atlasgeo_ai.paths).
# INPUTS: {"import": "atlasgeo_ai.paths, atlasgeo_ai.gateway, ..."}
# OUTPUTS: {"paquete": "modulos del agente instalables via uv"}
# DEPENDENCIES: [pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

"""AtlasGeo AI — codigo fuente ejecutable.

Separacion estricta:
  - Este paquete (atlasgeo_ai/) = codigo inmutable, instalable con uv.
  - Perfil del usuario (~/.atlasgeo/) = datos dinamicos y privados.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version


def _package_version() -> str:
    """Version del paquete instalado (pyproject.toml es la unica fuente); "0+desconocida" sin instalar."""
    try:
        return version("atlasgeo-ai")
    except PackageNotFoundError:
        return "0+desconocida"


__version__ = _package_version()