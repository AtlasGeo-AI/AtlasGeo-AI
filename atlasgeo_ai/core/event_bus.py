# ==============================================================================
# SCRIPT_ID: core_event_bus
# DESCRIPTION: Bus de eventos interno async (Fase 1.3 del plan de desarrollo).
#   Desacopla el gateway (router, jobs, backends) de sus consumidores (WebUI vía
#   WebSocket, JobOrchestrator, futuras métricas) sin que estos tengan que
#   hacer polling. Publicar es "fire and forget": si nadie está suscrito al
#   patrón, el evento simplemente se descarta.
# INPUTS: {"event": "str (nombre, admite glob '*')", "payload": "dict"}
# OUTPUTS: {"Event": "name, payload, ts"}
# DEPENDENCIES: [asyncio, fnmatch]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import fnmatch
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class Event:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    ts: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "payload": self.payload, "ts": self.ts}


class EventBus:
    """Publish/subscribe async en memoria (un solo proceso, sin persistencia).

    Eventos usados por el gateway: ``tool_called``, ``job_started``,
    ``job_step``, ``job_done``, ``backend_up``, ``backend_down``,
    ``script_saved``. Los suscriptores pueden filtrar por un patrón glob
    (p. ej. ``"job_*"`` recibe ``job_started``/``job_step``/``job_done``).
    """

    def __init__(self, *, max_queue: int = 1000, logger: Any = None, store: Any = None) -> None:
        self._subscribers: list[tuple[str, asyncio.Queue[Event]]] = []
        self._max_queue = max_queue
        # El gateway y la WebUI corren en procesos SEPARADOS (atlasgeo-gateway vs
        # atlasgeo ui): un EventBus en memoria no cruza ese límite. Si se pasa
        # un logger, cada evento también se escribe en gateway.log, que la
        # WebUI YA tailea en vivo por SSE en el panel Consola (ver
        # `atlasgeo_ai/views/webui/server.py::_all_log_rows`/`_MCP_RE`) — así la
        # visibilidad en tiempo real funciona entre procesos sin inventar un
        # canal nuevo (WebSocket) que un solo proceso no podría alimentar.
        self.logger = logger
        # ActivityStore opcional (JSONL): puente estructurado hacia WebUI/CLI (F1).
        self.store = store

    async def publish(self, event: str, payload: dict[str, Any] | None = None) -> None:
        evt = Event(name=event, payload=payload or {})
        self._log(evt)
        if self.store is not None:
            self.store.append(evt.to_dict())
        for pattern, queue in list(self._subscribers):
            if fnmatch.fnmatch(event, pattern):
                if queue.full():
                    with contextlib.suppress(asyncio.QueueEmpty):
                        queue.get_nowait()  # descarta el más viejo: nunca bloquear al publisher
                queue.put_nowait(evt)

    def _log(self, evt: Event) -> None:
        if self.logger is None:
            return
        p = evt.payload
        if evt.name == "tool_called":
            state = "ok" if p.get("success") else ("circuito abierto" if p.get("circuit_open") else "fail")
            line = "[gateway] call_tool '%s' -> '%s' (%s, %sms)"
            args = [p.get('tool'), p.get('server'), state, p.get('duration_ms')]
            if p.get("error"):
                line += ": %s"
                args.append(" ".join(str(p["error"]).split()))   # en una sola linea: el log se lee linea a linea
            self.logger.info(line, *args)
        elif evt.name == "tool_started":
            self.logger.info("[gateway] tool_started '%s' -> '%s'", p.get('tool'), p.get('server'))
        elif evt.name == "backend_up":
            self.logger.info("[gateway] '%s' up (%s herramientas)", p.get('server'), p.get('tools'))
        elif evt.name == "backend_down":
            self.logger.warning("[gateway] '%s' down (rc=%s): %s", p.get('server'), p.get('rc'), p.get('reason', ''))
        else:
            self.logger.info("[event] %s %s", evt.name, p)

    @contextlib.asynccontextmanager
    async def subscribe(self, pattern: str = "*"):
        """``async with bus.subscribe("job_*") as events: async for e in events: ...``"""
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._max_queue)
        entry = (pattern, queue)
        self._subscribers.append(entry)
        try:
            yield self._drain(queue)
        finally:
            with contextlib.suppress(ValueError):
                self._subscribers.remove(entry)

    async def _drain(self, queue: asyncio.Queue[Event]) -> AsyncIterator[Event]:
        while True:
            yield await queue.get()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)
