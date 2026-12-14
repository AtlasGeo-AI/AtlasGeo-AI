"""Eventos del gateway (llamadas a tools, jobs, backends). El gateway, la WebUI y la CLI son procesos distintos: un
evento se escribe en el log del gateway (la consola en vivo de la WebUI lo lee) y en el registro de actividad JSONL
(``ActivityStore``) del que leen la WebUI y la CLI. Publicar nunca bloquea al que publica."""

from __future__ import annotations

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
    """Destino de los eventos del gateway: ``tool_called``, ``tool_started``, ``job_started``, ``job_step``,
    ``job_done``, ``backend_up``, ``backend_down``, ``script_saved``.

    ``logger``: cada evento queda en gateway.log en una linea legible (lo lee la consola en vivo de la WebUI,
    ``views/webui/routes/logs.py``). ``store``: ``ActivityStore`` donde queda estructurado (paneles de la WebUI y CLI)."""

    def __init__(self, *, logger: Any = None, store: Any = None) -> None:
        self.logger = logger
        self.store = store

    async def publish(self, event: str, payload: dict[str, Any] | None = None) -> None:
        evt = Event(name=event, payload=payload or {})
        self._log(evt)
        if self.store is not None:
            self.store.append(evt.to_dict())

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
