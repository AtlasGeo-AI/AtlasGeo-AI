#!/usr/bin/env python3
"""POST-only stdio bridge for the Obsidian MCP Connector plugin.

A drop-in replacement for mcp-remote on setups where mcp-remote hangs on
`initialize` (observed on Windows: the client times out after 60s because the
GET SSE stream mcp-remote opens never settles). This bridge talks to the
plugin's local HTTP server using POST requests only, so it never opens that
stream.

The plugin's server is stateless and answers each POST with a single JSON
response (it sends no server-initiated messages), so a plain request/response
loop is all that is needed. Standard library only, no pip install.

Usage (claude_desktop_config.json):

    {
      "mcpServers": {
        "obsidian": {
          "command": "python",
          "args": ["C:\\\\path\\\\to\\\\obsidian_mcp_bridge.py", "http://127.0.0.1:27200/mcp"],
          "env": { "OBSIDIAN_BEARER_TOKEN": "your-token-here" }
        }
      }
    }

The token can also be passed as a second argument instead of the env var, but
the env var keeps it out of the process list.
"""
import http.client
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.request

PROTOCOL_VERSION_FALLBACK = "2025-06-18"

# Politica del proyecto: Obsidian es una fuente EXTERNA de SOLO LECTURA. Por defecto el puente
# bloquea las herramientas que escriben y las rutas que salen de la carpeta conectada.
# OBSIDIAN_ALLOW_WRITE=1 desactiva el bloqueo de escritura (uso consciente del usuario).
_WRITE_VERBS = {
    "write", "create", "delete", "remove", "append", "prepend", "patch", "move", "rename", "edit",
    "update", "replace", "insert", "set", "put", "post", "save", "add", "modify", "overwrite",
    "trash", "archive", "touch", "mkdir", "copy", "duplicate", "clear", "truncate", "merge",
    "upsert", "execute", "run", "exec", "command", "format", "toggle",
}
_PATH_KEY_RE = re.compile(r"(path|file|folder|dir|note|source|dest|target|from|to)", re.IGNORECASE)


def allow_write():
    return os.environ.get("OBSIDIAN_ALLOW_WRITE", "").strip().lower() in ("1", "true", "yes", "si")


def tool_tokens(name):
    """Palabras de un nombre de herramienta (snake_case, kebab-case y camelCase)."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    return {t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t}


def is_write_tool(name):
    return bool(tool_tokens(name) & _WRITE_VERBS)


def escapes_vault(value):
    """True si una ruta de argumento sale de la carpeta conectada (absoluta, con .. o con unidad)."""
    if not isinstance(value, str) or not value:
        return False
    v = value.replace("\\", "/")
    if v.startswith("/") or re.match(r"^[A-Za-z]:", v) or v.startswith("~"):
        return True
    return any(seg == ".." for seg in v.split("/"))


def bad_path_argument(arguments, _key=""):
    """Devuelve la clave del primer argumento de ruta que sale de la carpeta conectada, o None."""
    if isinstance(arguments, dict):
        for k, v in arguments.items():
            found = bad_path_argument(v, str(k))
            if found:
                return found
    elif isinstance(arguments, (list, tuple)):
        for v in arguments:
            found = bad_path_argument(v, _key)
            if found:
                return found
    elif isinstance(arguments, str) and _PATH_KEY_RE.search(_key) and escapes_vault(arguments):
        return _key
    return None


def guard_request(message):
    """Mensaje de rechazo (str) si la peticion viola la politica de solo lectura, o None."""
    if message.get("method") != "tools/call":
        return None
    params = message.get("params")
    if not isinstance(params, dict):
        return None
    name = params.get("name", "")
    if not allow_write() and is_write_tool(name):
        return (f"Herramienta '{name}' bloqueada: Obsidian esta conectado en SOLO LECTURA. "
                "No se pueden crear/modificar/borrar notas desde AtlasGeo.")
    key = bad_path_argument(params.get("arguments"))
    if key:
        return f"Argumento '{key}' rechazado: la ruta sale de la carpeta de Obsidian conectada."
    return None


def filter_tools_list(response):
    """Quita de tools/list las herramientas de escritura (modo solo lectura)."""
    if allow_write() or not isinstance(response, dict):
        return response
    result = response.get("result")
    tools = result.get("tools") if isinstance(result, dict) else None
    if isinstance(tools, list):
        result["tools"] = [t for t in tools if not (isinstance(t, dict) and is_write_tool(t.get("name", "")))]
    return response


def log(msg):
    # stderr only: stdout is the JSON-RPC channel the MCP client reads.
    print(f"[obsidian-bridge] {msg}", file=sys.stderr, flush=True)


def emit_error(req_id, code, msg):
    error = {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": msg}}
    sys.stdout.write(json.dumps(error) + "\n")
    sys.stdout.flush()


def friendly_post_error(err, url):
    """Traduce un error de conexión del bridge a un aviso legible para el LLM.

    En vez de devolver un WinError/URLError crudo, el bridge comunica al LLM
    que el cerebro de Obsidian está caído o desconectado y cómo reconectarlo.
    """
    reason = getattr(err, "reason", None)
    if isinstance(err, (TimeoutError, socket.timeout)) or isinstance(reason, (TimeoutError, socket.timeout)):
        return (
            f"Cerebro Obsidian NO RESPONDE a tiempo ({url}). Obsidian puede "
            f"estar congelado. Pide al usuario que verifique la app."
        )
    if isinstance(reason, (ConnectionRefusedError, OSError)) or isinstance(err, ConnectionRefusedError):
        return (
            f"Cerebro Obsidian DESCONECTADO: no responde en {url} (conexión "
            f"rechazada, WinError 10061). Obsidian está cerrado o el plugin "
            f"'MCP Connector' no está activo. Avísale al usuario que abra "
            f"Obsidian y verifique el plugin para reconectar este backend."
        )
    if isinstance(err, urllib.error.HTTPError):
        return (
            f"Obsidian respondió HTTP {err.code} ({url}). El token Bearer del "
            f"plugin 'MCP Connector' puede ser incorrecto o estar vencido."
        )
    return f"Cerebro Obsidian con problemas de conexión ({url}): {err}"


def main():
    # Windows opens sys.stdin/sys.stdout in text mode using the system's
    # ANSI codepage (e.g. cp1252) by default, NOT UTF-8. The MCP client
    # writes JSON-RPC messages as raw UTF-8 bytes (unescaped, e.g. real
    # "é" bytes, not "\u00e9"), so without this, any non-ASCII byte pair
    # gets misdecoded one byte at a time (é -> Ã©, í -> Ã­, etc.) — this is
    # exactly the "mojibake" that ends up written into vault notes.
    # reconfigure() is available on Python 3.7+; fall back to a TextIOWrapper
    # if running on something older.
    for stream_name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, stream_name)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="")
        else:  # pragma: no cover - very old Python fallback
            import io
            wrapped = io.TextIOWrapper(stream.buffer, encoding="utf-8", newline="")
            setattr(sys, stream_name, wrapped)

    if len(sys.argv) < 2:
        log("missing server URL argument")
        sys.exit(1)
    url = sys.argv[1]
    token = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("OBSIDIAN_BEARER_TOKEN", "")
    if not token:
        log("no bearer token (pass as 2nd arg or set OBSIDIAN_BEARER_TOKEN)")
        sys.exit(1)

    negotiated_version = {"value": None}

    def post(message):
        body = json.dumps(message).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {token}",
        }
        # After initialize, the spec asks clients to echo the negotiated version.
        if negotiated_version["value"]:
            headers["MCP-Protocol-Version"] = negotiated_version["value"]
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read()

    log(f"started, target={url}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            log(f"skipping non-JSON line: {line[:80]}")
            continue

        if not isinstance(message, dict):
            # JSON valido pero no es un mensaje JSON-RPC (numero, lista, null): se ignora sin caerse.
            log(f"skipping non-object message: {line[:80]}")
            continue

        is_request = message.get("id") is not None
        denied = guard_request(message)
        if denied:
            log(f"blocked: {denied}")
            if is_request:
                emit_error(message["id"], -32001, denied)
            continue
        try:
            status, raw = post(message)
        except (urllib.error.URLError, OSError, http.client.HTTPException) as err:
            # OSError/HTTPException cubren timeouts de lectura y conexiones cortadas a mitad de respuesta,
            # que NO son URLError y antes mataban el puente entero.
            log(f"POST failed: {err}")
            if is_request:
                emit_error(message["id"], -32000, friendly_post_error(err, url))
            continue

        if not is_request:
            # Notification: the stateless server replies 202 with no body.
            continue

        if not raw:
            emit_error(message["id"], -32000, f"empty response (HTTP {status})")
            continue
        try:
            response = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            emit_error(message["id"], -32000, f"non-JSON response (HTTP {status})")
            continue
        if not isinstance(response, dict):
            emit_error(message["id"], -32000, f"unexpected response shape (HTTP {status})")
            continue

        if message.get("method") == "initialize":
            result = response.get("result")
            result = result if isinstance(result, dict) else {}
            negotiated_version["value"] = result.get("protocolVersion") or PROTOCOL_VERSION_FALLBACK
            log(f"initialized, protocol={negotiated_version['value']}")

        if message.get("method") == "tools/list":
            response = filter_tools_list(response)
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()