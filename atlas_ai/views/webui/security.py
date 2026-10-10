# ==============================================================================
# SCRIPT_ID: views_webui_security
# DESCRIPTION: Defensa local de la WebUI. El panel puede lanzar jobs, subir
#   archivos y abrir selectores del sistema, asi que debe rechazar (1) peticiones
#   cuyo `Host` no sea loopback (DNS rebinding) y (2) peticiones que cambian
#   estado y vienen de otro origen (CSRF desde una pagina web cualquiera).
#   Sin dependencias: funcion pura `check_request` + `install(app)`.
# INPUTS: {"host": "str", "method": "str", "origin": "str|None", "sec_fetch_site": "str|None"}
# OUTPUTS: {"error": "str|None (motivo del rechazo)"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from urllib.parse import urlsplit

# `testserver` es el host del TestClient de Starlette.
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1", "testserver"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _hostname(value: str) -> str:
    v = (value or "").strip().lower()
    if v.startswith("["):                       # [::1]:8787
        return v.split("]")[0] + "]"
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def check_request(host: str, method: str, origin: str | None = None,
                  sec_fetch_site: str | None = None) -> str | None:
    """None si la peticion es aceptable; si no, el motivo del rechazo."""
    if _hostname(host) not in LOCAL_HOSTS:
        return f"Host no permitido: {host!r}"
    if method.upper() in SAFE_METHODS:
        return None
    if sec_fetch_site and sec_fetch_site.lower() == "cross-site":
        return "Peticion cross-site rechazada"
    if origin and origin.lower() != "null":
        if _hostname(urlsplit(origin).netloc) not in LOCAL_HOSTS:
            return f"Origin no permitido: {origin!r}"
    elif origin and origin.lower() == "null":
        return "Origin 'null' rechazado"
    return None


def install(app) -> None:
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def _local_only(request, call_next):
        why = check_request(
            request.headers.get("host", ""), request.method,
            request.headers.get("origin"), request.headers.get("sec-fetch-site"),
        )
        if why:
            return JSONResponse({"error": why}, status_code=403)
        return await call_next(request)
