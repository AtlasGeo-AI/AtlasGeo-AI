# ==============================================================================
# SCRIPT_ID: views_webui_security
# DESCRIPTION: Defensa local de la WebUI. El panel puede lanzar jobs, subir
#   archivos y abrir selectores del sistema, asi que debe rechazar (1) peticiones
#   cuyo `Host` no sea loopback (DNS rebinding) y (2) peticiones que cambian
#   estado y vienen de otro origen (CSRF desde una pagina web cualquiera):
#   Origin con el mismo host:puerto del servidor + token por proceso en la
#   cabecera X-AtlasGeo-Token. Ademas fija cabeceras de seguridad globales (CSP...).
#   Sin dependencias: funcion pura `check_request` + `install(app)`.
# INPUTS: {"host": "str", "method": "str", "origin": "str|None", "sec_fetch_site": "str|None", "token": "str|None"}
# OUTPUTS: {"error": "str|None (motivo del rechazo)"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import hmac
import os
import re
import secrets
from urllib.parse import urlsplit

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
# `testserver` (host del TestClient de Starlette) solo se admite si el entorno de test lo habilita.
TEST_HOST = "testserver"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
TOKEN_HEADER = "x-atlasgeo-token"
API_PREFIX = "/api/"
TOKEN_PLACEHOLDER = "__ATLASGEO_TOKEN__"
_HOST_RE = re.compile(r"(\[[0-9a-f:]+\]|[a-z0-9.\-]+)(?::(\d{1,5}))?")

# Token por proceso: lo inyecta el servidor en index.html y app.js lo envia en toda peticion no segura.
TOKEN = os.environ.get("ATLASGEO_WEBUI_TOKEN") or secrets.token_urlsafe(32)

# CSP general: todo propio; fuentes de Google y teselas OSM permitidas de forma explicita; sin scripts inline.
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    "img-src 'self' data: blob: https://tile.openstreetmap.org https://*.tile.openstreetmap.org "
    "https://server.arcgisonline.com https://earthengine.googleapis.com",
    "connect-src 'self'",
    "worker-src 'self' blob:",
    "frame-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'self'",
])
# HTML ajeno (reportes): sin origen propio ni acceso a la API.
CSP_REPORT = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "SAMEORIGIN",
}


def _allowed_hosts() -> set[str]:
    if os.environ.get("ATLASGEO_WEBUI_TESTING") == "1":
        return LOCAL_HOSTS | {TEST_HOST}
    return LOCAL_HOSTS


def _hostname(value: str) -> str:
    """Nombre del host de la cabecera Host (sin puerto). Vacio si el formato no es `host[:puerto]`
    estricto (userinfo, rutas, listas o puertos no numericos/fuera de rango no son un Host valido)."""
    v = (value or "").strip().lower()
    m = _HOST_RE.fullmatch(v)
    if not m or (m.group(2) is not None and int(m.group(2)) > 65535):
        return ""
    return m.group(1)


def _origin_problem(host: str, origin: str | None, sec_fetch_site: str | None) -> str | None:
    """Motivo del rechazo si la peticion viene de otro sitio (Sec-Fetch-Site u Origin ajeno)."""
    if sec_fetch_site and sec_fetch_site.lower() == "cross-site":
        return "Peticion cross-site rechazada"
    if origin:
        if origin.lower() == "null":
            return "Origin 'null' rechazado"
        parts = urlsplit(origin)
        # host:puerto exacto del servidor (un puerto distinto es otro origen: otra app local).
        if parts.scheme not in ("http", "https") or parts.netloc.lower() != (host or "").strip().lower():
            return f"Origin no permitido: {origin!r}"
    return None


def check_request(host: str, method: str, origin: str | None = None,
                  sec_fetch_site: str | None = None, token: str | None = None, path: str = "") -> str | None:
    """None si la peticion es aceptable; si no, el motivo del rechazo.

    Los GET de la API tambien rechazan el origen ajeno: hay GET que registran recetas o tocan rutas del
    cliente, y una pagina cualquiera podria dispararlos con un <img> (incluso hacia una ruta UNC).
    La navegacion a la pagina principal desde otro sitio sigue permitida."""
    if _hostname(host) not in _allowed_hosts():
        return f"Host no permitido: {host!r}"
    if method.upper() in SAFE_METHODS:
        return _origin_problem(host, origin, sec_fetch_site) if path.startswith(API_PREFIX) else None
    why = _origin_problem(host, origin, sec_fetch_site)
    if why:
        return why
    if not token or not hmac.compare_digest(token.encode(), TOKEN.encode()):
        return "Token de sesion ausente o invalido (cabecera X-AtlasGeo-Token)"
    return None


def install(app) -> None:
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def _local_only(request, call_next):
        why = check_request(
            request.headers.get("host", ""), request.method,
            request.headers.get("origin"), request.headers.get("sec-fetch-site"),
            request.headers.get(TOKEN_HEADER), request.url.path,
        )
        if why:
            response = JSONResponse({"error": why}, status_code=403)
        else:
            response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers[k] = v
        if "content-security-policy" not in response.headers:   # las rutas pueden fijar la suya (grafo, reportes)
            response.headers["Content-Security-Policy"] = CSP
        return response
