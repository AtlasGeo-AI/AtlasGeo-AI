# ==============================================================================
# SCRIPT_ID: tools_mcp_connect
# DESCRIPTION: "Conectar" el MCP oficial de Supabase a un cliente LLM desde AtlasGeo: el usuario pega el JSON
#   de conexion que muestra la documentacion de Supabase para SU cliente, elige el cliente y AtlasGeo (1) lo
#   valida con una lista blanca estricta (solo servidores de Supabase), (2) lo agrega al archivo de
#   configuracion de ese cliente sin tocar el resto (hace .bak) y (3) guarda el registro en atlasgeo_config.json
#   junto a las demas conexiones (`mcp_connections`). Los secretos (token en headers/env/URL) no vuelven a
#   salir: las vistas publicas los enmascaran.
# INPUTS: {"client": "str", "text": "JSON pegado", "name": "str|None"}
# OUTPUTS: {"report": "dict"}
# DEPENDENCIES: [tools.clients, tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from atlasgeo_ai.tools import clients
from atlasgeo_ai.tools.config_store import AtlasConfig, mask_mcp_entry

DEFAULT_NAME = "supabase"
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
_CONTAINERS = ("mcpServers", "mcp", "servers", "mcp_servers")
_URL_KEYS = ("url", "httpUrl", "serverUrl")
_ALLOWED_KEYS = {
    "url", "httpUrl", "serverUrl", "type", "transport", "command", "args", "env", "environment", "headers",
    "enabled", "disabled", "timeout", "alwaysAllow", "autoApprove",
}
_ALLOWED_SECRET_KEYS = {"Authorization", "SUPABASE_ACCESS_TOKEN"}
_ARG_RE = re.compile(
    r"^(/c|-y|npx|--[a-z][a-z-]*(=[A-Za-z0-9_,.\-]+)?|@supabase/mcp-server-supabase(@[A-Za-z0-9_.\-]+)?)$"
)
_COMMANDS = {"npx", "npx.cmd", "cmd", "cmd.exe"}
_BRIDGE_RE = re.compile(r"^mcp-remote(@[A-Za-z0-9_.\-]+)?$")
_BRIDGE_ARG_RE = re.compile(r"^(/c|-y|npx|mcp-remote(@[A-Za-z0-9_.\-]+)?|--transport|http-only|sse-only|http-first)$")
MAX_TEXT = 20_000


class ConnectError(ValueError):
    """Entrada invalida o no permitida (mensaje apto para el usuario, sin secretos)."""


def _is_supabase_host(host: str) -> bool:
    host = (host or "").lower()
    return host in ("supabase.com", "supabase.co") or host.endswith((".supabase.com", ".supabase.co"))


def _validate_bridge(rest: list[str]) -> None:
    """`npx mcp-remote <url>`: exactamente una URL https de Supabase y solo opciones de una lista corta."""
    urls = [a for a in rest if a.startswith(("http://", "https://"))]
    if len(urls) != 1:
        raise ConnectError("mcp-remote debe apuntar a una unica URL de Supabase")
    p = urlsplit(urls[0])
    if p.scheme != "https" or not _is_supabase_host(p.hostname or ""):
        raise ConnectError("solo se permiten servidores MCP de Supabase (https://mcp.supabase.com/...)")
    bad = [a for a in rest if a != urls[0] and not _BRIDGE_ARG_RE.match(a)]
    if bad:
        raise ConnectError(f"argumentos no permitidos: {', '.join(bad[:3])}")


def validate_entry(entry: Any) -> dict[str, Any]:
    """Lista blanca: solo un servidor MCP de Supabase (URL https de supabase.* o `npx @supabase/mcp-server-supabase`)."""
    if not isinstance(entry, dict):
        raise ConnectError("la configuracion del servidor debe ser un objeto JSON")
    extra = sorted(set(entry) - _ALLOWED_KEYS)
    if extra:
        raise ConnectError(f"campos no permitidos en la configuracion: {', '.join(extra)}")

    urls = [entry[k] for k in _URL_KEYS if k in entry]
    has_cmd = "command" in entry
    if bool(urls) == has_cmd:
        raise ConnectError("indica un servidor remoto (url) o el comando npx de Supabase, no ambos ni ninguno")
    if urls:
        for u in urls:
            if not isinstance(u, str):
                raise ConnectError("la url debe ser texto")
            p = urlsplit(u)
            if p.scheme != "https" or not _is_supabase_host(p.hostname or ""):
                raise ConnectError("solo se permiten servidores MCP de Supabase (https://mcp.supabase.com/...)")
    else:
        cmd = entry["command"]
        argv = [cmd] + list(entry.get("args") or []) if isinstance(cmd, str) else list(cmd) if isinstance(cmd, list) else None
        if not argv or not all(isinstance(a, str) for a in argv):
            raise ConnectError("command/args invalidos")
        if argv[0].lower() not in _COMMANDS:
            raise ConnectError("solo se permite npx (o cmd /c npx) para el servidor de Supabase")
        rest = argv[1:]
        if any(_BRIDGE_RE.match(a) for a in rest):
            _validate_bridge(rest)               # npx mcp-remote https://mcp.supabase.com/... (clientes solo-stdio)
        else:
            if not any(a.startswith("@supabase/mcp-server-supabase") for a in rest):
                raise ConnectError("el comando debe ejecutar @supabase/mcp-server-supabase o mcp-remote hacia Supabase")
            bad = [a for a in rest if not _ARG_RE.match(a)]
            if bad:
                raise ConnectError(f"argumentos no permitidos: {', '.join(bad[:3])}")
    for key in ("env", "environment", "headers"):
        val = entry.get(key)
        if val is None:
            continue
        if not isinstance(val, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in val.items()):
            raise ConnectError(f"{key} debe ser un objeto de textos")
        bad = sorted(set(val) - _ALLOWED_SECRET_KEYS)
        if bad:
            raise ConnectError(f"{key}: variable/cabecera no permitida ({', '.join(bad)})")
    return dict(entry)


def parse_pasted(text: str, name: str | None = None) -> tuple[str, dict[str, Any]]:
    """JSON pegado -> (nombre, entrada). Acepta el JSON completo de la guia ({"mcpServers": {...}}, {"mcp": {...}},
    {"servers": {...}}) o solo la entrada del servidor (entonces `name` o `supabase`)."""
    text = (text or "").strip()
    if not text:
        raise ConnectError("pega el JSON de conexion del MCP de Supabase")
    if len(text) > MAX_TEXT:
        raise ConnectError("el JSON es demasiado grande")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConnectError(f"no es JSON valido: {exc.msg} (linea {exc.lineno})") from None
    if not isinstance(data, dict):
        raise ConnectError("se esperaba un objeto JSON")
    servers: dict[str, Any] | None = None
    for key in _CONTAINERS:
        if isinstance(data.get(key), dict):
            servers = data[key]
            break
    if servers is None:
        if any(k in data for k in (*_URL_KEYS, "command")):
            servers = {name or DEFAULT_NAME: data}
        else:
            servers = {k: v for k, v in data.items() if isinstance(v, dict)}
    if not servers:
        raise ConnectError("no encontre ningun servidor en el JSON (esperaba mcpServers / mcp / servers)")
    if len(servers) != 1:
        raise ConnectError("el JSON trae varios servidores; pega solo el de Supabase")
    (key, entry), = servers.items()
    final = (name or key or DEFAULT_NAME).strip()
    if not _NAME_RE.match(final):
        raise ConnectError("nombre invalido (letras, numeros, _ . - ; maximo 40)")
    if final in ("atlasgeo-gateway", "atlasgeo_gateway"):
        raise ConnectError("ese nombre esta reservado para el gateway de AtlasGeo")
    return final, validate_entry(entry)


def connect(client: str, text: str, name: str | None = None, target: str | None = None) -> dict[str, Any]:
    """Valida, escribe en la config del cliente y registra en atlasgeo_config.json. Nunca devuelve secretos."""
    if client not in clients.CLIENTS:
        raise ConnectError(f"cliente desconocido: {client} (usa uno de: {', '.join(clients.CLIENT_NAMES)})")
    final, entry = parse_pasted(text, name)
    res = clients.install_mcp_entry(client, final, entry, target)
    report: dict[str, Any] = {k: v for k, v in res.items()}
    report["name"] = final
    report["entry"] = mask_mcp_entry(entry)
    if res.get("estado") == "escrito":
        AtlasConfig().set_mcp_connection(final, client, entry, path=str(res.get("path", "")))
        report["guardado_en_atlas"] = True
    else:
        report["guardado_en_atlas"] = False
    return report


def disconnect(name: str, client: str | None = None) -> dict[str, Any]:
    """Quita la conexion del cliente (o de todos los registrados) y de atlasgeo_config.json."""
    cfg = AtlasConfig()
    conns = cfg.list_mcp_connections().get(name)
    if not conns:
        raise ConnectError(f"no hay una conexion MCP registrada con el nombre '{name}'")
    targets = [client] if client else list((conns.get("clients") or {}).keys())
    results = []
    for c in targets:
        info = (conns.get("clients") or {}).get(c) or {}
        try:
            r = clients.remove_mcp_entry(c, name, info.get("path") or None)
        except (OSError, ValueError) as exc:
            r = {"estado": "error", "client": c, "motivo": str(exc)}
        results.append(r)
        cfg.remove_mcp_connection(name, c)
    return {"name": name, "clientes": results}
