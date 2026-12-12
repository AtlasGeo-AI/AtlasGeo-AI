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

SESSION_COOKIE = "atlasgeo_session"
SESSION_MAX_AGE_S = 30 * 24 * 3600
LOGIN_PARAM = "t"


def _load_token() -> str:
    """Token de sesion ESTABLE (guardado en el perfil con permisos solo del usuario): la cookie del navegador sigue
    valiendo tras reiniciar la WebUI. Otro usuario de Windows no puede leerlo, asi que no puede usar la API."""
    env = os.environ.get("ATLASGEO_WEBUI_TOKEN")
    if env:
        return env
    from atlasgeo_ai.paths import webui_token_path
    from atlasgeo_ai.tools.config_store import atomic_write_text

    path = webui_token_path()
    try:
        saved = path.read_text(encoding="utf-8").strip()
        if len(saved) >= 32:
            return saved
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    try:
        atomic_write_text(path, token, private=True)
    except OSError:
        pass       # sin poder guardarlo, vale solo para este proceso
    return token


# El servidor lo inyecta en index.html (solo a quien ya tiene sesion) y app.js lo envia en toda peticion no segura.
TOKEN = _load_token()


def valid_token(value: str | None) -> bool:
    return bool(value) and hmac.compare_digest(str(value).encode(), TOKEN.encode())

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
                  sec_fetch_site: str | None = None, token: str | None = None, path: str = "",
                  cookie: str | None = None) -> str | None:
    """None si la peticion es aceptable; si no, el motivo del rechazo.

    Los GET de la API tambien rechazan el origen ajeno: hay GET que registran recetas o tocan rutas del
    cliente, y una pagina cualquiera podria dispararlos con un <img> (incluso hacia una ruta UNC).
    La navegacion a la pagina principal desde otro sitio sigue permitida."""
    if _hostname(host) not in _allowed_hosts():
        return f"Host no permitido: {host!r}"
    if method.upper() in SAFE_METHODS:
        if not path.startswith(API_PREFIX):
            return None            # pagina y estaticos: la pagina decide (sin sesion muestra como abrirla)
        why = _origin_problem(host, origin, sec_fetch_site)
        if why:
            return why
        if not (valid_token(token) or valid_token(cookie)):
            return "Sesion no iniciada: abre la WebUI con `atlasgeo ui` (o con el enlace que imprime)"
        return None
    why = _origin_problem(host, origin, sec_fetch_site)
    if why:
        return why
    if not valid_token(token):
        return "Token de sesion ausente o invalido (cabecera X-AtlasGeo-Token)"
    return None


def install(app) -> None:
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def _local_only(request, call_next):
        why = check_request(
            request.headers.get("host", ""), request.method,
            request.headers.get("origin"), request.headers.get("sec-fetch-site"),
            request.headers.get(TOKEN_HEADER), request.url.path, request.cookies.get(SESSION_COOKIE),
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
