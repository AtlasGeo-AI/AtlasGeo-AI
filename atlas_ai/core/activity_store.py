# ==============================================================================
# SCRIPT_ID: core_activity_store
# DESCRIPTION: Puente entre procesos para el workflow en tiempo real (F1). El
#   gateway (atlas-gateway) y la WebUI/CLI son procesos SEPARADOS sin memoria
#   compartida: el EventBus del gateway escribe cada evento como una linea JSON
#   en un archivo (JSONL) y cualquier vista lo lee (tail). Sin sockets ni
#   servicios nuevos; rotacion por tamano para no crecer indefinidamente.
# INPUTS: {"event": "dict {name, payload, ts}"}
# OUTPUTS: {"jsonl": "logs/workflow_events.jsonl", "read_events": "list[dict]"}
# DEPENDENCIES: [json, threading, atlas_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextlib
import json
import threading
from pathlib import Path
from typing import Any

from atlas_ai.paths import logs_dir

EVENTS_FILENAME = "workflow_events.jsonl"
USAGE_FILENAME = "tool_usage.json"   # contadores por herramienta; sobreviven a la rotacion del JSONL


def events_path() -> Path:
    return logs_dir() / EVENTS_FILENAME


class ActivityStore:
    """Escritor JSONL con rotacion (conserva la segunda mitad al superar max_bytes)."""

    def __init__(self, path: Path | None = None, *, max_bytes: int = 1_000_000) -> None:
        self.path = Path(path) if path else events_path()
        self.max_bytes = max_bytes
        self._lock = threading.Lock()

    @property
    def usage_path(self) -> Path:
        return self.path.with_name(USAGE_FILENAME)

    def _bump_usage(self, event: dict[str, Any]) -> None:
        """Acumula llamadas/ok/error/latencia por `servidor/tool` (llamar con el lock tomado)."""
        p = event.get("payload") or {}
        if event.get("name") != "tool_called" or not p.get("tool"):
            return
        key = f"{p.get('server', '?')}/{p['tool']}"
        data: dict[str, Any] = {}
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(self.usage_path.read_text(encoding="utf-8"))
        row = data.setdefault(key, {"server": p.get("server", "?"), "tool": p["tool"],
                                    "calls": 0, "ok": 0, "fail": 0, "total_ms": 0.0, "last": None})
        row["calls"] += 1
        row["ok" if p.get("success") else "fail"] += 1
        row["total_ms"] = round(row["total_ms"] + float(p.get("duration_ms") or 0), 1)
        row["last"] = str(event.get("ts", ""))
        tmp = self.usage_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.usage_path)

    def append(self, event: dict[str, Any]) -> None:
        """Nunca lanza: la telemetria no debe romper una llamada de tool."""
        with contextlib.suppress(Exception):
            line = json.dumps(event, ensure_ascii=False, default=str)
            with self._lock:
                with contextlib.suppress(Exception):
                    self._bump_usage(event)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
                if self.path.stat().st_size > self.max_bytes:
                    self._rotate()

    def _rotate(self) -> None:
        lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        keep = lines[len(lines) // 2 :]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        tmp.replace(self.path)


def read_events(path: Path | None = None, tail: int = 3000) -> list[dict[str, Any]]:
    """Ultimos `tail` eventos del JSONL (ignora lineas corruptas). Nunca lanza."""
    p = Path(path) if path else events_path()
    if not p.exists():
        return []
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-tail:]
    except OSError:
        return []
    events: list[dict[str, Any]] = []
    for line in lines:
        with contextlib.suppress(json.JSONDecodeError):
            obj = json.loads(line)
            if isinstance(obj, dict) and "name" in obj:
                events.append(obj)
    return events


def read_tool_usage(path: Path | None = None, limit: int = 40) -> list[dict[str, Any]]:
    """Uso acumulado por herramienta (mas usadas primero). Nunca lanza."""
    p = (Path(path) if path else events_path()).with_name(USAGE_FILENAME)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = []
    for row in data.values():
        if not isinstance(row, dict):
            continue
        calls = int(row.get("calls") or 0)
        rows.append({**row, "avg_ms": round(float(row.get("total_ms") or 0) / calls, 1) if calls else 0.0})
    rows.sort(key=lambda r: (-r["calls"], r["tool"]))
    return rows[:limit]
