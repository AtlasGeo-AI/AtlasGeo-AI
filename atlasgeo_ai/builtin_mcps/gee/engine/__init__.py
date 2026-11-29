"""Motor del MCP de Google Earth Engine: modulos por responsabilidad; server.py solo registra las tools.

Capas (cada una solo importa de las de arriba): settings/logger -> ee_session -> inputs -> regions -> dataset/transfer -> exporter -> sources -> op_*.
Convencion: las funciones que los tests o el codigo en vivo parchean (`_get_ee`, `_fetch`, `collection`...) se llaman como
`modulo.nombre` desde otros modulos, para que un parche en su modulo de origen surta efecto en quien las usa."""

from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

# PROJ_LIB/GDAL_DATA globales (PostgreSQL, QGIS...) rompen rasterio ("EPSG code is unknown"): usar sus datos propios.
use_bundled_geo_data()
