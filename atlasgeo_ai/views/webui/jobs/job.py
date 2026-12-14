"""Un Job de la WebUI: su buffer de salida, su estado y el registro en system.log."""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from datetime import datetime
from typing import Any
from uuid import uuid4

from atlasgeo_ai.core.logs import write_system_line


class JobCancelled(Exception):
    """El usuario detuvo el Job (POST /api/jobs/<id>/cancel)."""


class Job:
    """Un trabajo en ejecución: buffer de líneas + cola para SSE."""

    def __init__(self, kind: str, title: str) -> None:
        self.id = uuid4().hex[:10]
        self.kind = kind
        self.title = title
        self.status = "running"
        self.error: str | None = None
        self.created_at = datetime.now().isoformat(timespec="seconds")
        self.finished_at: str | None = None
        self.lines: deque[dict[str, str]] = deque(maxlen=500)
        self._seq = 0                            # nº de línea (creciente): el stream SSE lo usa para no perder ni repetir líneas
        self._seq_lock = threading.Lock()        # emit() se llama tambien desde hilos (progreso LiDAR)
        self.cancel_event = threading.Event()
        self.task: asyncio.Task | None = None

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit(self, stream: str, text: str) -> None:
        with self._seq_lock:
            self._seq += 1
            row = {
                "ts": datetime.now().strftime("%H:%M:%S"),
                "stream": stream,
                "text": str(text),
                "n": self._seq,
            }
            self.lines.append(row)
        self._write_log(row)

    @staticmethod
    def _write_log(row: dict[str, str]) -> None:
        """Persiste cada línea en el log centralizado ~/.atlasgeo/logs/system.log
        (Regla de Centralización de Registros): la UI lo muestra en vivo."""
        write_system_line(f"[{row['ts']}] [{row['stream']}] {row['text']}")

    def finish(self, status: str, error: str | None = None) -> None:
        self.status = status
        self.error = error
        self.finished_at = datetime.now().isoformat(timespec="seconds")

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "lines": list(self.lines),
        }
