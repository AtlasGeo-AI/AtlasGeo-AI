# ==============================================================================
# SCRIPT_ID: lidar_tests_support
# DESCRIPTION: Ayudas de los tests del MCP LiDAR. `patch_lidar` parchea un nombre (p. ej. _PDAL_EXE o un límite)
#   en TODOS los módulos del paquete que lo usan: tras repartir el servidor en subpaquetes, cada módulo tiene su
#   propia referencia, y parchear solo uno dejaría a los demás con el valor real.
# INPUTS: {"monkeypatch": "fixture de pytest", "name": "str", "value": "Any"}
# OUTPUTS: {"None": "parches deshechos por pytest al terminar el test"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import importlib
import pkgutil
from functools import lru_cache
from typing import Any

PACKAGE = "atlasgeo_ai.builtin_mcps.lidar"


@lru_cache(maxsize=1)
def _modules() -> tuple[Any, ...]:
    root = importlib.import_module(f"{PACKAGE}.server")              # importa el árbol que usa el servidor
    pkg = importlib.import_module(PACKAGE)
    mods = [root]
    for info in pkgutil.walk_packages(pkg.__path__, prefix=f"{PACKAGE}."):
        if ".tests" not in info.name:
            mods.append(importlib.import_module(info.name))
    return tuple(mods)


def patch_lidar(monkeypatch: Any, name: str, value: Any) -> None:
    """Parchea `name` en cada módulo del paquete LiDAR que lo tenga. Falla si ninguno lo tiene (test desactualizado)."""
    hits = [m for m in _modules() if hasattr(m, name)]
    assert hits, f"ningún módulo de {PACKAGE} define o importa '{name}'"
    for m in hits:
        monkeypatch.setattr(m, name, value)
