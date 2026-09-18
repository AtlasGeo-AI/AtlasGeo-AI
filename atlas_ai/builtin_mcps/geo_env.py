# ==============================================================================
# SCRIPT_ID: builtin_mcps_geo_env
# DESCRIPTION: Aisla rasterio de las variables PROJ_LIB/GDAL_DATA del sistema.
#   Instalar PostgreSQL/PostGIS, QGIS u OSGeo4W deja PROJ_LIB y GDAL_DATA
#   globales apuntando a SUS bases de datos; rasterio (que trae las suyas) las
#   respeta y falla con "The EPSG code is unknown ... proj.db contains
#   DATABASE.LAYOUT.VERSION.MINOR = 2 whereas a number >= 6 is expected". Este
#   helper apunta el proceso a los datos empaquetados en la rueda de rasterio.
#   DEBE llamarse ANTES de `import rasterio`.
# INPUTS: {}
# OUTPUTS: {"dict": "variables ajustadas (vacio si rasterio no esta o ya era correcto)"}
# DEPENDENCIES: [importlib]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import importlib.util
import os
from pathlib import Path


def use_bundled_geo_data() -> dict[str, str]:
    """Fija PROJ_DATA/PROJ_LIB/GDAL_DATA a las carpetas de la rueda de rasterio.

    Solo actúa si el entorno ya define alguna de esas variables (las globales de
    PostgreSQL/QGIS/OSGeo4W) y la rueda trae las carpetas. No importa rasterio
    (solo localiza el paquete).
    """
    spec = importlib.util.find_spec("rasterio")
    if spec is None or not spec.origin:
        return {}
    base = Path(spec.origin).parent
    wanted = {
        "PROJ_DATA": base / "proj_data",
        "PROJ_LIB": base / "proj_data",
        "GDAL_DATA": base / "gdal_data",
    }
    if not any(os.environ.get(v) for v in wanted):
        return {}  # sin variables globales rasterio ya usa sus propios datos
    changed: dict[str, str] = {}
    for var, path in wanted.items():
        if not path.is_dir():
            continue
        current = os.environ.get(var, "")
        if current and Path(current).resolve() == path.resolve():
            continue
        os.environ[var] = str(path)
        changed[var] = str(path)
    return changed
