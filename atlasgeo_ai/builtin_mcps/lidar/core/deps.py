# ==============================================================================
# SCRIPT_ID: lidar_core_deps
# DESCRIPTION: Dependencias opcionales (laspy, rasterio, PDAL), mensajes de error y límites comunes del servidor LiDAR.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Dependencias opcionales (laspy, rasterio, PDAL), mensajes de error y límites comunes del servidor LiDAR."""

from __future__ import annotations

import os

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) rompen rasterio: usar sus datos propios ANTES de importarlo.
use_bundled_geo_data()

from atlasgeo_ai.builtin_mcps.lidar.core import pdal_cli  # noqa: E402

# Logging centralizado en ~/.atlasgeo/logs/lidar.log (nunca dentro de builtin_mcps/).
log = get_logger("lidar-mcp", server_name="lidar")

try:
    import laspy

    _LASPY_AVAILABLE = True
except ImportError:  # pragma: no cover  (extra `lidar` no instalado)
    laspy = None  # type: ignore[assignment]
    _LASPY_AVAILABLE = False

try:
    import rasterio
    from rasterio.transform import from_origin

    _RASTERIO_AVAILABLE = True
except ImportError:  # pragma: no cover
    rasterio = None  # type: ignore[assignment]
    from_origin = None  # type: ignore[assignment]
    _RASTERIO_AVAILABLE = False

# Paquete pip 'pdal' (opcional): en Windows solo se instala con libpdal nativo (`conda install -c conda-forge
# python-pdal`). Sin él se usa el ejecutable `pdal` por línea de comandos (pdal_cli).
try:
    import pdal
except ImportError:  # pragma: no cover
    pdal = None  # type: ignore[assignment]

_PDAL_EXE = pdal_cli.find_pdal_exe()

_PDAL_AVAILABLE = pdal is not None or _PDAL_EXE is not None

_LASPY_ERROR = "Falta 'laspy' (extra de LiDAR). Instálalo con: `atlasgeo install extras lidar`."

_RASTERIO_ERROR = "Falta 'rasterio', que viene con AtlasGeo: reinstala con `uv tool install --reinstall atlasgeo-ai`."

_PDAL_ERROR = (
    "No se encontró PDAL (opcional). AtlasGeo usa el ejecutable `pdal` si existe en QGIS/OSGeo4W, conda o el PATH "
    "(o indícalo con la variable ATLASGEO_PDAL_EXE); el paquete pip 'pdal' no se instala en Windows sin libpdal nativo. "
    "Opciones: instalar QGIS/OSGeo4W (incluye pdal.exe) o `conda install -c conda-forge pdal python-pdal`."
)

# Valor «sin dato» único de los GeoTIFF del módulo (definido en pdal_cli).
NODATA = pdal_cli.NODATA

# Tope de celdas de una grilla densa en RAM (float64 x varios arrays). Por encima se deriva al modo por teselas
# (DEM) o se devuelve un error accionable (CHM, vegetación). Configurable por env ATLASGEO_LIDAR_MAX_GRID_CELLS.
try:
    MAX_GRID_CELLS = int(os.getenv("ATLASGEO_LIDAR_MAX_GRID_CELLS", "50000000"))
except ValueError:  # pragma: no cover
    MAX_GRID_CELLS = 50_000_000

# Tope de puntos del kNN en RAM (cKDTree) de classify_noise sin PDAL y del filtro SOR de filter_points.
MAX_KNN_POINTS = int(os.getenv("ATLASGEO_LIDAR_MAX_KNN_POINTS", "30000000"))

# Iteraciones máximas del relleno de celdas vacías por dilatación (CHM y vegetación; cada una recorre la grilla).
MAX_FILL_ITER = 50

# Nombres ASPRS estándar de clase LAS (subconjunto más común).
_ASPRS_CLASSES = {
    0: "created_never_classified",
    1: "unclassified",
    2: "ground",
    3: "low_vegetation",
    4: "medium_vegetation",
    5: "high_vegetation",
    6: "building",
    7: "low_point_noise",
    9: "water",
    17: "bridge_deck",
    18: "high_noise",
}


def _missing_deps() -> list[str]:
    """Mensajes de las dependencias que faltan (numpy viene de serie; laspy es del extra `lidar`)."""
    return [] if _LASPY_AVAILABLE else [_LASPY_ERROR]
