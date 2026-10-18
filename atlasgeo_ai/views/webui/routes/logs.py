# ==============================================================================
# SCRIPT_ID: views_webui_routes_logs
# DESCRIPTION: Registro centralizado en vivo (/api/logs, /api/logs/stream) (extraido de views/webui/server.py; mismo comportamiento).
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON/archivo"}
# DEPENDENCIES: [fastapi]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import re

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse

from atlasgeo_ai.paths import logs_dir

router = APIRouter()


_PYLOG = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) - (?P<name>.+?) - "
    r"(?P<lvl>DEBUG|INFO|WARNING|ERROR|CRITICAL) - (?P<text>.*)$"
)
_SYSLOG = re.compile(r"^\[(\d{2}:\d{2}:\d{2})\] \[([^\]]*)\] (.*)$")
_STREAM_MAP = {
    "sys": "info", "ok": "ok", "warn": "warn", "err": "err",
    "cmd": "cmd", "out": "out", "info": "info", "debug": "debug",
    "mcp": "mcp",
}
# Detección de eventos relevantes de MCP/gateway para pintarlos destacados.
_MCP_RE = re.compile(r"call_tool|run_processing|'([a-z_0-9-]+)' (up|conectado)|herramientas registradas")


def _parse_log_line(source: str, line: str) -> dict[str, str] | None:
    """Parses one line of any log file into {ts, level, src, text}."""
    line = line.rstrip("\n")
    if not line.strip():
        return None
    m = _PYLOG.match(line)
    if m:
        ts = m.group("ts")[11:]  # solo HH:MM:SS
        lvl = m.group("lvl").lower()
        if lvl == "warning":
            lvl = "warn"
        elif lvl in ("error", "critical"):
            lvl = "err"
        text = m.group("text").strip()
        if _MCP_RE.search(text):
            lvl = "mcp"
        return {"ts": ts, "level": lvl, "src": source, "text": text}
    m = _SYSLOG.match(line)
    if m:
        stream = (m.group(2) or "out").strip().lower()
        return {
            "ts": m.group(1),
            "level": _STREAM_MAP.get(stream, "out"),
            "src": source,
            "text": m.group(3).strip(),
        }
    return {"ts": "", "level": "out", "src": source, "text": line.strip()}


def _all_log_rows(lines: int) -> list[dict[str, str]]:
    """Últimas `lines` líneas de TODOS los .log del perfil (system + gateway +
    cada MCP), ordenadas por timestamp."""
    rows: list[dict[str, str]] = []
    d = logs_dir()
    if not d.exists():
        return rows
    for path in sorted(d.glob("*.log")):
        try:
            data = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in data.splitlines()[-lines:]:
            row = _parse_log_line(path.stem, line)
            if row:
                rows.append(row)
    rows.sort(key=lambda r: (r.get("ts") or "", r.get("src") or "", r.get("text") or ""))
    return rows[-lines:]


@router.get("/api/logs")
async def api_logs(lines: int = Query(200, ge=1, le=2000)) -> JSONResponse:
    return JSONResponse({"lines": _all_log_rows(lines), "path": str(logs_dir())})


@router.get("/api/logs/stream")
async def api_logs_stream(lines: int = Query(60, ge=1, le=2000)):
    """SSE: cola de logs centralizada (system.log + gateway.log + logs de cada
    MCP). Manda las últimas `lines` de cada archivo y luego las nuevas que se
    vayan escribiendo (poll interno ~0.8 s)."""
    return EventSourceResponse(_log_stream(lines))


async def _log_stream(lines: int):
    d = logs_dir()
    d.mkdir(parents=True, exist_ok=True)
    for row in _all_log_rows(lines):
        yield {"event": "line", "data": json.dumps(row)}
    sizes: dict[str, int] = {}
    for path in d.glob("*.log"):
        sizes[path.name] = path.stat().st_size if path.exists() else 0
    while True:
        await asyncio.sleep(0.8)
        for path in sorted(d.glob("*.log")):
            try:
                cur = path.stat().st_size
            except OSError:
                continue
            prev = sizes.get(path.name, 0)
            if cur < prev:  # rotado/truncado
                prev = 0  # se relee desde 0: las lineas escritas tras el truncado no se pierden
            if cur > prev:
                try:
                    with path.open("r", encoding="utf-8", errors="replace") as fh:
                        fh.seek(prev)
                        data = fh.read()
                except OSError:
                    continue
                sizes[path.name] = cur
                for line in data.splitlines():
                    row = _parse_log_line(path.stem, line)
                    if row:
                        yield {"event": "line", "data": json.dumps(row)}
