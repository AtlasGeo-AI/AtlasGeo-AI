"""Utilidades compartidas por los handlers locales: errores, plazos y registro de trabajos."""

from __future__ import annotations

import json
import re
from typing import Any

from atlasgeo_ai.tools import internal_call


def _error(message: str) -> dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": message}]}


MAX_TIMEOUT = 300  # igual que el 'maximum' del schema de validate_script


def _clamp_timeout(value: Any, default: Any) -> Any:
    try:
        t = float(value) if value else 0.0
    except (TypeError, ValueError):
        t = 0.0
    if t <= 0:
        return default
    return min(t, MAX_TIMEOUT)


def _safe_script_id(script_id: Any) -> str:
    """Misma regla que script_registry.persist_reusable/find_script; '' si queda vacio."""
    return re.sub(r"[^A-Za-z0-9_\-]", "_", str(script_id or "")).strip("_")


internal_call.ensure_key()     # canal interno gateway -> servidores (lo heredan al lanzarse; el LLM no lo ve)


def _internal_reason(code: str, text: str) -> str:
    """`reason` firmado (HMAC del codigo) para las llamadas internas del gateway a un servidor."""
    return internal_call.sign(code, text)





async def _jbegin(orch, job, name: str):
    """Abre un paso del Job (F1); no-op si el gateway no pasó orquestador."""
    if orch is None or job is None:
        return None
    st = orch.add_step(job, name)
    await orch.start_step(job, st)
    return st


async def _jend(orch, job, st, status: str, detail: str = "") -> None:
    if orch is None or job is None or st is None:
        return
    await orch.finish_step(job, st, status, detail[:300])


async def _tracked(orch, name: str, fn, **kw):
    """Ejecuta ``fn(job)`` como Job visible en el workflow (o directo sin orquestador)."""
    if orch is None:
        return await fn(None)
    return await orch.track(name, fn, **kw)


def _json(data: Any) -> dict[str, Any]:
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]}
