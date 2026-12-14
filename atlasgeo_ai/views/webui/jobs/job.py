"""Un Job de la WebUI: su buffer de salida, su estado y el registro en system.log."""

from __future__ import annotations

import asyncio
import os
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from atlasgeo_ai.paths import system_log_path


class _SystemLog:
    """Escritor de system.log: un handle abierto (linea a linea, sin abrir/cerrar
    por cada emit) con rotacion simple a system.log.1 al superar `max_bytes`."""

    def __init__(self, max_bytes: int = 5 * 1024 * 1024) -> None:
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._fh: Any = None
        self._path: Path | None = None
        self._size = 0

    def _close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
        self._fh = None

    def write(self, line: str) -> None:
        try:
            with self._lock:
                path = system_log_path()
                if self._fh is None or self._path != path or not path.exists():
                    self._close()
                    path.parent.mkdir(parents=True, exist_ok=True)
                    self._fh = path.open("a", encoding="utf-8", buffering=1)
                    self._path = path
                    try:
                        self._size = path.stat().st_size
                    except OSError:
                        self._size = 0
                elif self._size >= self.max_bytes:
                    self._close()
                    try:
                        os.replace(path, path.with_name("system.log.1"))
                    except OSError:
                        pass
                    self._fh = path.open("a", encoding="utf-8", buffering=1)
                    self._size = 0
                self._fh.write(line)
                self._size += len(line.encode("utf-8", errors="replace"))
        except (OSError, ValueError):
            self._close()


_SYSTEM_LOG = _SystemLog()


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
        _SYSTEM_LOG.write(f"[{row['ts']}] [{row['stream']}] {row['text']}\n")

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
