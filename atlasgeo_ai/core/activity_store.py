# ==============================================================================
# SCRIPT_ID: core_activity_store
# DESCRIPTION: Puente entre procesos para el workflow en tiempo real (F1). El
#   gateway (atlasgeo-gateway) y la WebUI/CLI son procesos SEPARADOS sin memoria
#   compartida: el EventBus del gateway escribe cada evento como una linea JSON
#   en un archivo (JSONL) y cualquier vista lo lee (tail). Sin sockets ni
#   servicios nuevos; rotacion por tamano para no crecer indefinidamente.
#   Los contadores de uso (tool_usage.json) NO se reescriben por evento: se
#   acumulan en memoria y se vuelcan cada `flush_interval_s` (Timer) y al salir
#   (atexit), con escritura atomica y lock entre procesos (config_store).
# INPUTS: {"event": "dict {name, payload, ts}"}
# OUTPUTS: {"jsonl": "logs/workflow_events.jsonl", "read_events": "list[dict]"}
# DEPENDENCIES: [json, threading, atlasgeo_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import atexit
import contextlib
import json
import threading
import weakref
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import activity_events_path
from atlasgeo_ai.tools.config_store import atomic_write_text, file_lock

EVENTS_FILENAME = "workflow_events.jsonl"
USAGE_FILENAME = "tool_usage.json"   # contadores por herramienta; sobreviven a la rotacion del JSONL
DEFAULT_FLUSH_INTERVAL_S = 5.0


# Una linea de evento nunca debe superar esto: un payload gigante (resultado de
# una tool) haria crecer/rotar el JSONL a cada append.
MAX_EVENT_LINE_BYTES = 64 * 1024


def events_path() -> Path:
    return activity_events_path()


def _num(value: Any, default: float = 0.0) -> float:
    """float tolerante: un perfil/archivo corrupto no debe romper el volcado."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if out == out and out not in (float("inf"), float("-inf")) else default


class ActivityStore:
    """Escritor JSONL con rotacion (conserva la segunda mitad al superar max_bytes)."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        max_bytes: int = 1_000_000,
        flush_interval_s: float = DEFAULT_FLUSH_INTERVAL_S,
    ) -> None:
        self.path = Path(path) if path else events_path()
        self.max_bytes = max_bytes
        self.flush_interval_s = max(0.0, float(flush_interval_s))
        self._lock = threading.Lock()
        # Incrementos de uso aun no volcados a disco: clave -> fila delta.
        self._pending: dict[str, dict[str, Any]] = {}
        self._timer: threading.Timer | None = None
        ref = weakref.ref(self)
        atexit.register(lambda: (st := ref()) is not None and st.flush_usage())

    @property
    def usage_path(self) -> Path:
        return self.path.with_name(USAGE_FILENAME)

    def _bump_usage(self, event: dict[str, Any]) -> None:
        """Acumula en MEMORIA llamadas/ok/error/latencia por `servidor/tool`
        (llamar con el lock tomado); el volcado a disco es `flush_usage`."""
        p = event.get("payload") or {}
        if event.get("name") != "tool_called" or not p.get("tool"):
            return
        key = f"{p.get('server', '?')}/{p['tool']}"
        row = self._pending.setdefault(
            key, {"server": p.get("server", "?"), "tool": p["tool"],
                  "calls": 0, "ok": 0, "fail": 0, "total_ms": 0.0, "last": None}
        )
        row["calls"] += 1
        row["ok" if p.get("success") else "fail"] += 1
        row["total_ms"] += float(p.get("duration_ms") or 0)
        row["last"] = str(event.get("ts", ""))
        self._schedule_flush()

    def _schedule_flush(self) -> None:
        if self._timer is not None:
            return
        if self.flush_interval_s <= 0:
            return  # solo volcado explicito / atexit
        timer = threading.Timer(self.flush_interval_s, self.flush_usage)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def flush_usage(self) -> None:
        """Vuelca los incrementos pendientes a tool_usage.json, mezclandolos con
        lo que haya en disco (varios procesos suman, no se pisan). Nunca lanza."""
        with self._lock:
            pending, self._pending = self._pending, {}
            self._timer = None
        if not pending:
            return
        try:
            with file_lock(self.usage_path):
                data: dict[str, Any] = {}
                with contextlib.suppress(OSError, ValueError):
                    loaded = json.loads(self.usage_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data = loaded
                for key, delta in pending.items():
                    row = data.get(key)
                    if not isinstance(row, dict):
                        row = {"server": delta["server"], "tool": delta["tool"],
                               "calls": 0, "ok": 0, "fail": 0, "total_ms": 0.0, "last": None}
                        data[key] = row
                    for field in ("calls", "ok", "fail"):
                        row[field] = int(_num(row.get(field))) + delta[field]
                    row["total_ms"] = round(_num(row.get("total_ms")) + delta["total_ms"], 1)
                    row["last"] = delta["last"]
                atomic_write_text(self.usage_path, json.dumps(data, ensure_ascii=False))
        except Exception:  # noqa: BLE001 - la telemetria no rompe nada; se reintenta
            with self._lock:
                for key, delta in pending.items():
                    cur = self._pending.get(key)
                    if cur is None:
                        self._pending[key] = delta
                    else:
                        for field in ("calls", "ok", "fail", "total_ms"):
                            cur[field] += delta[field]

    def append(self, event: dict[str, Any]) -> None:
        """Nunca lanza: la telemetria no debe romper una llamada de tool."""
        with contextlib.suppress(Exception):
            line = json.dumps(event, ensure_ascii=False, default=str)
            if len(line) > MAX_EVENT_LINE_BYTES:
                # Se conserva el evento (nombre/ts) pero se descarta el payload enorme.
                slim = {k: v for k, v in event.items() if k != "payload"}
                slim["payload"] = {"truncado": True, "bytes": len(line)}
                line = json.dumps(slim, ensure_ascii=False, default=str)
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
        atomic_write_text(self.path, "\n".join(keep) + "\n")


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
        # RecursionError: una linea con anidamiento hostil no debe tumbar la lectura.
        with contextlib.suppress(ValueError, RecursionError):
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
    if not isinstance(data, dict):
        return []
    rows = []
    for row in data.values():
        if not isinstance(row, dict):
            continue
        calls = int(_num(row.get("calls")))
        rows.append({
            **row,
            "tool": str(row.get("tool", "")),
            "calls": calls,
            "avg_ms": round(_num(row.get("total_ms")) / calls, 1) if calls else 0.0,
        })
    rows.sort(key=lambda r: (-r["calls"], r["tool"]))
    return rows[:limit]
