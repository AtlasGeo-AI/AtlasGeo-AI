# ==============================================================================
# SCRIPT_ID: tools_supabase_mcp
# DESCRIPTION: Logica del puente "MCP de Supabase a traves de AtlasGeo": construye la URL del servidor alojado de
#   Supabase (https://mcp.supabase.com/mcp) con el alcance que decide ATLASGEO (project_ref obligatorio,
#   read_only salvo que el usuario habilite escritura, grupos de tools acotados), filtra y renombra las tools
#   (prefijo `supabase_` para no chocar con las del MCP PostGIS), y reenvia las llamadas con el token en una
#   cabecera. Solo configuracion (URL + token): sin Node ni npx. El token nunca sale en un resultado.
# INPUTS: {"settings": "Settings", "tool": "str", "arguments": "dict"}
# OUTPUTS: {"tools": "list[Tool]", "content": "list[TextContent]"}
# DEPENDENCIES: [mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextlib
import copy
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

BASE_URL = "https://mcp.supabase.com/mcp"
PREFIX = "supabase_"
DEFAULT_FEATURES = ("database", "docs", "debugging", "development")
VALID_FEATURES = frozenset({
    "docs", "account", "database", "debugging", "development", "functions", "branching", "storage"})
RESULT_CAP_CHARS = 60_000            # tope por respuesta: una tabla enorme no debe agotar el contexto del LLM
LIST_CACHE_S = 300.0
_REF_RE = re.compile(r"^[a-z0-9]{10,40}$")

# Solo estas tools de Supabase se exponen en modo lectura. Una tool nueva del servidor queda BLOQUEADA hasta
# que se revise aqui (lista blanca, no lista negra).
READ_TOOLS = frozenset({
    "search_docs", "list_tables", "list_extensions", "list_migrations", "execute_sql", "get_logs", "query_logs",
    "get_advisors", "get_project_url", "get_publishable_keys", "generate_typescript_types",
    "list_edge_functions", "get_edge_function", "list_branches", "list_storage_buckets", "get_storage_config",
})
# Con escritura habilitada se agregan las que modifican el proyecto (nunca las de cuenta/costos/proyectos).
WRITE_TOOLS = frozenset({
    "apply_migration", "deploy_edge_function", "create_branch", "delete_branch", "merge_branch", "reset_branch",
    "rebase_branch", "update_storage_config",
})


class SupabaseMcpError(RuntimeError):
    """Error con mensaje apto para el LLM/usuario (sin secretos)."""


@dataclass(frozen=True)
class Settings:
    token: str
    project_ref: str
    allow_write: bool = False
    features: tuple[str, ...] = DEFAULT_FEATURES
    base_url: str = BASE_URL

    def validate(self) -> "Settings":
        if not self.token:
            raise SupabaseMcpError("falta el token de acceso de Supabase (configuralo en la WebUI de AtlasGeo)")
        if not _REF_RE.match(self.project_ref or ""):
            raise SupabaseMcpError("falta el ID del proyecto de Supabase (project_ref) o no es valido")
        bad = [f for f in self.features if f not in VALID_FEATURES]
        if bad:
            raise SupabaseMcpError(f"grupos de tools no validos: {', '.join(bad)}")
        host = (urlsplit(self.base_url).hostname or "").lower()
        if urlsplit(self.base_url).scheme != "https" or not (
                host == "supabase.com" or host.endswith((".supabase.com", ".supabase.co"))):
            raise SupabaseMcpError("la URL del servidor MCP debe ser https de Supabase")
        return self


def parse_features(value: str | None) -> tuple[str, ...]:
    items = tuple(x.strip().lower() for x in (value or "").split(",") if x.strip())
    return items or DEFAULT_FEATURES


def build_url(s: Settings) -> str:
    """URL con el alcance fijado por AtlasGeo: proyecto unico, solo lectura salvo permiso, grupos acotados."""
    q = {"project_ref": s.project_ref, "read_only": "false" if s.allow_write else "true",
         "features": ",".join(s.features)}
    return f"{s.base_url}?{urlencode(q, safe=',')}"


def exposed_name(upstream: str) -> str:
    return PREFIX + upstream


def upstream_name(exposed: str) -> str | None:
    return exposed[len(PREFIX):] if exposed.startswith(PREFIX) and len(exposed) > len(PREFIX) else None


def is_allowed(upstream: str, allow_write: bool) -> bool:
    return upstream in READ_TOOLS or (allow_write and upstream in WRITE_TOOLS)


def redact(text: str, token: str) -> str:
    """Quita el token (y cualquier cabecera Bearer) de un texto antes de devolverlo."""
    if token:
        text = text.replace(token, "***")
    return re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}", r"\1***", text)


def explain_error(exc: BaseException, token: str = "", *, action: str = "conectar con Supabase") -> str:
    """Mensaje util a partir de una excepcion de red. El cliente MCP envuelve el fallo real en un ExceptionGroup
    ("unhandled errors in a TaskGroup"): se baja hasta la causa (p. ej. HTTP 401) y se traduce a una accion."""
    leaf: BaseException = exc
    while isinstance(leaf, BaseExceptionGroup) and leaf.exceptions:
        leaf = leaf.exceptions[0]
    code = getattr(getattr(leaf, "response", None), "status_code", None)
    hints = {
        401: "Supabase rechazo el token (401): esta vacio, es incorrecto o vencio. Crea un token personal "
             "(empieza por sbp_) en supabase.com/dashboard/account/tokens y pegalo en la WebUI, pestaña Supabase.",
        403: "El token no tiene permiso sobre ese proyecto (403): revisa el ID del proyecto y el alcance del token.",
        404: "No se encontro el proyecto o el servidor MCP (404): revisa el ID del proyecto en la WebUI.",
    }
    detail = hints.get(code) or f"{type(leaf).__name__}: {leaf}"
    return redact(f"no se pudo {action}: {detail}", token)


def cap_text(text: str, limit: int = RESULT_CAP_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n[... recortado por AtlasGeo: {len(text) - limit} caracteres mas. Acota la consulta (LIMIT/columnas).]"


def adapt_tool(tool: Any, allow_write: bool) -> Any | None:
    """Tool renombrada con prefijo y descripcion marcada; None si AtlasGeo no la expone."""
    if not is_allowed(tool.name, allow_write):
        return None
    out = copy.deepcopy(tool)
    out.name = exposed_name(tool.name)
    desc = (tool.description or "").strip()
    out.description = f"[Supabase, via AtlasGeo · proyecto fijado, {'lectura y escritura' if allow_write else 'solo lectura'}] {desc}"
    return out


# ------------------------------------------------------------------ conexion al servidor alojado

@contextlib.asynccontextmanager
async def _session(s: Settings):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    s.validate()
    headers = {"Authorization": f"Bearer {s.token}"}
    async with streamablehttp_client(build_url(s), headers=headers, timeout=30, sse_read_timeout=300) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


_cache: dict[tuple, tuple[float, list[Any]]] = {}


async def list_tools(s: Settings, *, use_cache: bool = True) -> list[Any]:
    key = (s.token[-6:], s.project_ref, s.allow_write, s.features, s.base_url)
    hit = _cache.get(key)
    if use_cache and hit and time.monotonic() - hit[0] < LIST_CACHE_S:
        return hit[1]
    try:
        async with _session(s) as session:
            res = await session.list_tools()
    except SupabaseMcpError:
        raise
    except Exception as exc:  # noqa: BLE001 - red, token invalido, servidor caido
        raise SupabaseMcpError(explain_error(exc, s.token)) from None
    tools = [t for t in (adapt_tool(x, s.allow_write) for x in res.tools) if t is not None]
    _cache[key] = (time.monotonic(), tools)
    return tools


async def call_tool(s: Settings, exposed: str, arguments: dict[str, Any] | None) -> list[Any]:
    """Reenvia la llamada. Devuelve contenido MCP (texto recortado y sin el token)."""
    from mcp.types import TextContent

    up = upstream_name(exposed)
    if up is None or not is_allowed(up, s.allow_write):
        if up in WRITE_TOOLS:
            raise SupabaseMcpError(
                f"'{exposed}' modifica el proyecto y la escritura esta desactivada en AtlasGeo "
                "(el usuario puede habilitarla en la WebUI, pestaña Supabase)")
        raise SupabaseMcpError(f"herramienta no disponible: {exposed}")
    try:
        async with _session(s) as session:
            res = await session.call_tool(up, arguments or {})
    except SupabaseMcpError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SupabaseMcpError(explain_error(exc, s.token, action="llamar a Supabase")) from None
    out: list[Any] = []
    for c in res.content or []:
        text = getattr(c, "text", None)
        if text is not None:
            out.append(TextContent(type="text", text=cap_text(redact(text, s.token))))
    if res.isError:
        msg = " ".join(getattr(c, "text", "") for c in out) or "error de Supabase"
        raise SupabaseMcpError(msg)
    return out or [TextContent(type="text", text="(sin contenido)")]
