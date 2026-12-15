"""Lectura del registro centralizado (`~/.atlasgeo/logs/*.log`) para mostrarlo: system.log, gateway.log y el log de
cada servidor en una sola cola, con nivel y origen por linea. Lo usan la consola de la WebUI y `atlasgeo gateway logs`."""

from __future__ import annotations

import contextlib
import re
from pathlib import Path

from atlasgeo_ai.core.fsutil import tail_lines
from atlasgeo_ai.paths import logs_dir

FOLLOW_POLL_S = 0.8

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
# Eventos relevantes de MCP/gateway: se muestran destacados.
_MCP_RE = re.compile(r"call_tool|run_processing|'([a-z_0-9-]+)' (up|conectado)|herramientas registradas")


def parse_line(source: str, line: str) -> dict[str, str] | None:
    """Una linea de cualquier log como {ts, level, src, text}; None si esta vacia."""
    line = line.rstrip("\n")
    if not line.strip():
        return None
    m = _PYLOG.match(line)
    if m:
        lvl = m.group("lvl").lower()
        if lvl == "warning":
            lvl = "warn"
        elif lvl in ("error", "critical"):
            lvl = "err"
        text = m.group("text").strip()
        if _MCP_RE.search(text):
            lvl = "mcp"
        return {"ts": m.group("ts")[11:], "level": lvl, "src": source, "text": text}
    m = _SYSLOG.match(line)
    if m:
        stream = (m.group(2) or "out").strip().lower()
        return {"ts": m.group(1), "level": _STREAM_MAP.get(stream, "out"), "src": source, "text": m.group(3).strip()}
    return {"ts": "", "level": "out", "src": source, "text": line.strip()}


def recent_rows(lines: int, folder: Path | None = None, source: str = "") -> list[dict[str, str]]:
    """Ultimas `lines` lineas de todos los .log del perfil (o solo del de `source`), ordenadas por hora."""
    d = folder or logs_dir()
    rows: list[dict[str, str]] = []
    if not d.exists():
        return rows
    for path in sorted(d.glob("*.log")):
        if source and path.stem != source:
            continue
        for line in tail_lines(path, lines):
            row = parse_line(path.stem, line)
            if row:
                rows.append(row)
    rows.sort(key=lambda r: (r.get("ts") or "", r.get("src") or "", r.get("text") or ""))
    return rows[-lines:]


class LogFollower:
    """Lo que se va escribiendo en los .log desde que se crea: cada `poll()` devuelve las lineas nuevas completas.

    Un log rotado o truncado se relee desde el principio; una linea a medio escribir espera a la siguiente vuelta."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or logs_dir()
        self.folder.mkdir(parents=True, exist_ok=True)
        self._sizes: dict[str, int] = {}
        self._pending: dict[str, bytes] = {}
        for path in self.folder.glob("*.log"):
            with contextlib.suppress(OSError):
                self._sizes[path.name] = path.stat().st_size

    def poll(self) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for path in sorted(self.folder.glob("*.log")):
            try:
                cur = path.stat().st_size
            except OSError:
                continue
            prev = self._sizes.get(path.name, 0)
            if cur < prev:
                prev, self._pending[path.name] = 0, b""
            if cur <= prev:
                continue
            try:
                with path.open("rb") as fh:
                    fh.seek(prev)
                    data = self._pending.get(path.name, b"") + fh.read(cur - prev)
            except OSError:
                continue
            self._sizes[path.name] = cur
            complete, _, self._pending[path.name] = data.rpartition(b"\n")
            for line in complete.decode("utf-8", errors="replace").splitlines():
                row = parse_line(path.stem, line)
                if row:
                    rows.append(row)
        return rows
