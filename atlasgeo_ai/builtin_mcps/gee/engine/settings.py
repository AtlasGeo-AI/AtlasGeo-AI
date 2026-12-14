"""Constantes y limites del MCP de Google Earth Engine (un solo sitio para ajustarlos)."""

from __future__ import annotations

import re


ORBIT_PASSES = ("ASCENDING", "DESCENDING")


# Tiempo de la descarga completa (limite total, no solo por socket). El de cada llamada a la API es
# gee_auth.API_DEADLINE_MS.
DOWNLOAD_DEADLINE_S = 600.0


DOWNLOAD_ATTEMPTS = 3


RETRY_HTTP = (429, 500, 502, 503, 504)


# Topes de la descarga directa (GEE limita a ~32 MB): una respuesta mucho mayor o un zip "bomba" se corta.
MAX_FETCH_BYTES = 256 * 1024 * 1024


MAX_UNZIPPED_BYTES = 1024 * 1024 * 1024


NODATA = -9999.0  # GEE exporta los pixeles enmascarados (fuera del AOI, nubes) como 0: se rellenan y se etiquetan


_EE_ASSET_RE = re.compile(r"^(projects/[A-Za-z0-9_\-]+/assets/|projects/earthengine-legacy/assets/users/|users/)[A-Za-z0-9_\-./]+$")


MAX_ASSET_REGION_FEATURES = 2000


MAX_VALIDATE_PX = 25_000_000  # por encima se lee submuestreado (nearest): basta para porcentajes y estadisticas


VALID_PCT_MIN = 99.0


OUTSIDE_PCT_MAX = 1.0


ZERO_PCT_MAX = 0.5


MAX_DRIVE_BYTES = 4 * 1024**3
