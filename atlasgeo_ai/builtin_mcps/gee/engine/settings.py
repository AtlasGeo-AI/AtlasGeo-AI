"""Constantes y limites del MCP de Google Earth Engine (un solo sitio para ajustarlos)."""

from __future__ import annotations

import re


# Limite REAL de GEE para descarga directa: 48 MiB por peticion (50331648 B), rejilla maxima 10000. La peticion pesa
# ~15-20 % mas que los pixeles crudos, asi que el estimador (que cuenta pixeles x bandas x bytes) usa 40 MiB.
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024


MAX_GRID = 10000


COVERAGE_TOL_PCT = 1.0  # tolerancia de AOI sin cubrir por la(s) escena(s) elegida(s)


MAX_SAME_DAY = 8  # tiles de la misma fecha que se consideran para completar la cobertura


REDUCERS = ("median", "mean", "min", "max")


ORBIT_PASSES = ("ASCENDING", "DESCENDING")


# Tiempos: cada llamada a la API de GEE y la descarga completa (limite total, no solo por socket).
API_DEADLINE_MS = 120_000


DOWNLOAD_DEADLINE_S = 600.0


DOWNLOAD_ATTEMPTS = 3


RETRY_HTTP = (429, 500, 502, 503, 504)


# Topes de la descarga directa (GEE limita a ~32 MB): una respuesta mucho mayor o un zip "bomba" se corta.
MAX_FETCH_BYTES = 256 * 1024 * 1024


MAX_UNZIPPED_BYTES = 1024 * 1024 * 1024


NODATA = -9999.0  # GEE exporta los pixeles enmascarados (fuera del AOI, nubes) como 0: se rellenan y se etiquetan


NODATA_BYTE = 0  # en 8 bits el 0 es nodata y los datos van de 1 a 255


BYTE_REFLECTANCE_MAX = 0.3  # reflectancia que se estira a 255 en la imagen RGB de 8 bits


_EE_ASSET_RE = re.compile(r"^(projects/[A-Za-z0-9_\-]+/assets/|projects/earthengine-legacy/assets/users/|users/)[A-Za-z0-9_\-./]+$")


MAX_ASSET_REGION_FEATURES = 2000


_TABLE_FORMATS = frozenset({"geojson", "csv", "kml", "shp", "gpkg"})


MAX_VALIDATE_PX = 25_000_000  # por encima se lee submuestreado (nearest): basta para porcentajes y estadisticas


VALID_PCT_MIN = 99.0


OUTSIDE_PCT_MAX = 1.0


ZERO_PCT_MAX = 0.5


MAX_DRIVE_BYTES = 4 * 1024**3
