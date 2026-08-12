# ==============================================================================
# SCRIPT_ID: atlas_ai_package
# DESCRIPTION: Paquete raiz de AtlasAI. Contiene el codigo fuente ejecutable e
#   inmutable del agente (gateway, cli, tools, ...). Los datos dinamicos del
#   usuario NUNCA se guardan aqui: viven en ~/.atlasai (ver atlas_ai.paths).
# INPUTS: {"import": "atlas_ai.paths, atlas_ai.gateway, ..."}
# OUTPUTS: {"paquete": "modulos del agente instalables via uv"}
# DEPENDENCIES: [pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

"""AtlasAI — codigo fuente ejecutable.

Separacion estricta:
  - Este paquete (atlas_ai/) = codigo inmutable, instalable con uv.
  - Perfil del usuario (~/.atlasai/) = datos dinamicos y privados.
"""

from __future__ import annotations

__version__ = "0.1.0"