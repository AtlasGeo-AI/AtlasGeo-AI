# ==============================================================================
# SCRIPT_ID: gateway_settings
# DESCRIPTION: Unico modulo con los tiempos/limites del gateway (timeouts de
#   conexion y de llamada, reintentos, backoff del supervisor, circuit breaker,
#   tope de stdout). Cada valor se lee del entorno en el momento de usarse, con
#   un default razonable; un valor invalido cae al default sin romper nada.
# INPUTS: {"env": "ATLASGEO_BACKEND_* / ATLASGEO_CIRCUIT_* (opcionales)"}
# OUTPUTS: {"funciones": "float/int resueltos"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import math
import os

# nombre de variable -> default
DEFAULTS: dict[str, float] = {
    "ATLASGEO_BACKEND_INIT_TIMEOUT_S": 60.0,       # initialize + list_tools de un backend
    "ATLASGEO_BACKEND_CONNECT_ATTEMPTS": 5,        # intentos de conexion con backoff
    "ATLASGEO_BACKEND_CONNECT_BACKOFF_CAP_S": 30.0,
    "ATLASGEO_BACKEND_DISCONNECT_TIMEOUT_S": 10.0,
    "ATLASGEO_BACKEND_CALL_TIMEOUT_S": 3600.0,     # tope de UNA llamada a tool (0 = sin limite)
    "ATLASGEO_BACKEND_MAX_RESTARTS": 3,            # caidas SEGUIDAS tolerables (se resetea al estabilizarse)
    "ATLASGEO_BACKEND_STABLE_RESET_S": 300.0,      # tiempo vivo tras el cual restart_count vuelve a 0
    "ATLASGEO_BACKEND_RESTART_BACKOFF_S": 1.0,     # base del backoff exponencial entre reinicios
    "ATLASGEO_BACKEND_RESTART_BACKOFF_CAP_S": 60.0,
    "ATLASGEO_BACKEND_TERMINATION_TIMEOUT_S": 5.0,
    "ATLASGEO_BACKEND_STDOUT_LIMIT": 16 * 1024 * 1024,
    "ATLASGEO_CIRCUIT_THRESHOLD": 5,
    "ATLASGEO_CIRCUIT_TIMEOUT_S": 60.0,
}


def get_float(name: str, default: float | None = None, *, allow_zero: bool = False) -> float:
    """Float del entorno; invalido/negativo (o 0 si no se permite) -> default."""
    fallback = float(DEFAULTS[name] if default is None else default)
    raw = os.getenv(name, "").strip()
    if not raw:
        return fallback
    try:
        value = float(raw)
    except ValueError:
        return fallback
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        return fallback  # nan/inf romperian sleep()/wait_for()
    return value


def get_int(name: str, default: int | None = None, *, minimum: int = 1) -> int:
    fallback = int(DEFAULTS[name] if default is None else default)
    raw = os.getenv(name, "").strip()
    if not raw:
        return fallback
    try:
        value = int(float(raw))
    except (ValueError, OverflowError):  # "nan" / "inf
        return fallback
    return value if value >= minimum else fallback


def call_timeout_for(server: str, spec_timeout: float | None = None) -> float | None:
    """Timeout (s) de una llamada a tool del backend. None = sin limite.

    Prioridad: ATLASGEO_<SERVER>_CALL_TIMEOUT_S -> ServerSpec.call_timeout -> ATLASGEO_BACKEND_CALL_TIMEOUT_S.
    Un 0 explicito significa "sin limite"."""
    key = "ATLASGEO_" + "".join(c if c.isalnum() else "_" for c in server.upper()) + "_CALL_TIMEOUT_S"
    raw = os.getenv(key, "").strip()
    value: float | None = None
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = None
        if value is not None and math.isnan(value):
            value = None
    if value is None and spec_timeout is not None:
        value = float(spec_timeout)
    if value is None:
        value = get_float("ATLASGEO_BACKEND_CALL_TIMEOUT_S", allow_zero=True)
    return None if value <= 0 or math.isinf(value) else value


def init_timeout_for(spec_timeout: float | None = None) -> float:
    if spec_timeout is not None and spec_timeout > 0:
        return float(spec_timeout)
    return get_float("ATLASGEO_BACKEND_INIT_TIMEOUT_S")
