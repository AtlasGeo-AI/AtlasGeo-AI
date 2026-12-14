"""Lectura de la respuesta de una tool MCP tal como la devuelve router.call_tool (CallToolResult o dict): su
texto, su JSON y si fallo, tambien cuando el backend informa el error dentro del JSON sin marcar isError."""

from __future__ import annotations

import json
from typing import Any

FAILURE_CHARS = 400


def is_error(res: Any) -> bool:
    """``router.call_tool`` devuelve un CallToolResult o un dict (backend caido, check-first, herramienta
    desconocida). Ambas formas se leen igual; None = error."""
    if res is None:
        return True
    if isinstance(res, dict):
        return bool(res.get("isError"))
    return bool(getattr(res, "isError", False))


def text(res: Any) -> str:
    """Texto concatenado del contenido de un CallToolResult o de un dict equivalente."""
    if res is None:
        return ""
    content = res.get("content") if isinstance(res, dict) else getattr(res, "content", None)
    parts: list[str] = []
    for c in content or []:
        if isinstance(c, dict):
            kind, value = c.get("type", ""), c.get("text", "")
        else:
            kind, value = getattr(c, "type", ""), getattr(c, "text", "")
        if kind == "text" and value:
            parts.append(str(value))
    return "\n".join(parts)


def payload(res: Any) -> dict[str, Any] | None:
    """JSON (dict) del texto de un CallToolResult o dict equivalente; None si no es JSON. Algunos backends (RustGIS)
    anteponen un aviso en texto al JSON: entonces vale el primer objeto JSON que aparece."""
    raw = text(res)
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        start = raw.find("{")
        if start < 0:
            return None
        try:
            data, _ = json.JSONDecoder().raw_decode(raw[start:])
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def failure(res: Any) -> str | None:
    """Mensaje de error de la respuesta de una tool MCP (None si fue bien)."""
    if is_error(res):
        return (text(res) or "error")[:FAILURE_CHARS]
    data = payload(res)
    # Algunos MCP envuelven la respuesta: {"status": "ok", "result": {"status": "error", ...}}.
    for part in (data, (data or {}).get("result")):
        found = payload_failure(part)
        if found:
            return found
    return None


def payload_failure(data: Any) -> str | None:
    """Error dentro de una respuesta JSON: `error`, `status` error/rejected, o `errors` sin ninguna capa escrita."""
    if not isinstance(data, dict):
        return None
    if data.get("error") or data.get("status") in ("error", "rejected"):
        detail = data.get("error") or data.get("message") or data.get("errors") or data.get("status")
        return (detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False))[:FAILURE_CHARS]
    if isinstance(data.get("errors"), list) and data["errors"] and "layers" in data and not data["layers"]:
        return json.dumps(data["errors"], ensure_ascii=False)[:FAILURE_CHARS]
    return None


def recipe_payload(res: Any) -> dict[str, Any]:
    """Respuesta de una tool como objeto para las referencias de una receta: un objeto JSON tal cual; una lista (o
    un bloque JSON por elemento, como devuelven las tools que retornan listas) en `items`; si no es JSON, `text`."""
    content = res.get("content") if isinstance(res, dict) else getattr(res, "content", None)
    parsed: list[Any] = []
    for block in content or []:
        raw = block.get("text") if isinstance(block, dict) else getattr(block, "text", None)
        try:
            parsed.append(json.loads(raw))
        except (TypeError, ValueError):
            continue
    if len(parsed) == 1 and isinstance(parsed[0], dict):
        return parsed[0]
    if len(parsed) == 1 and isinstance(parsed[0], list):
        return {"items": parsed[0]}
    if len(parsed) > 1:
        return {"items": parsed}
    return payload(res) or {"text": text(res)}
