"""Registro centralizado en vivo (/api/logs, /api/logs/stream): system.log, gateway.log y el log de cada servidor."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse

from atlasgeo_ai.core.log_view import FOLLOW_POLL_S, LogFollower, recent_rows
from atlasgeo_ai.paths import logs_dir

router = APIRouter()


@router.get("/api/logs")
async def api_logs(lines: int = Query(200, ge=1, le=2000)) -> JSONResponse:
    return JSONResponse({"lines": recent_rows(lines), "path": str(logs_dir())})


@router.get("/api/logs/stream")
async def api_logs_stream(lines: int = Query(60, ge=1, le=2000)):
    """SSE: cola de logs centralizada (system.log + gateway.log + logs de cada MCP). Manda las ultimas `lines` y luego
    las nuevas que se vayan escribiendo (cada FOLLOW_POLL_S)."""
    return EventSourceResponse(_log_stream(lines))


async def _log_stream(lines: int):
    follower = LogFollower()
    for row in recent_rows(lines):
        yield {"event": "line", "data": json.dumps(row)}
    while True:
        await asyncio.sleep(FOLLOW_POLL_S)
        for row in follower.poll():
            yield {"event": "line", "data": json.dumps(row)}
