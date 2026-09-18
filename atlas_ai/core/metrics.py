# ==============================================================================
# SCRIPT_ID: core_metrics
# DESCRIPTION: Métricas de salud por backend (Fase 7 del plan de desarrollo):
#   nº de llamadas, éxitos/errores, latencia media y último error. Alimentado
#   por Router._publish_call en cada tool_called. Expuesto al LLM como tool MCP
#   local (no a la WebUI: WebUI y gateway son procesos separados sin memoria
#   compartida — ver obsidian/AtlasAI/Memoria/errores_frecuentes.md).
# INPUTS: {"server": "str", "success": "bool", "duration_ms": "float"}
# OUTPUTS: {"BackendMetrics": "status, tool_calls_total/success/error, avg_latency_ms"}
# DEPENDENCIES: []
# ==============================================================================

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

BackendStatus = Literal["up", "down", "degraded"]


@dataclass
class BackendMetrics:
    name: str
    tool_calls_total: int = 0
    tool_calls_success: int = 0
    tool_calls_error: int = 0
    total_latency_ms: float = 0.0
    last_error: str | None = None
    circuit_state: str = "closed"

    @property
    def avg_latency_ms(self) -> float:
        if self.tool_calls_total == 0:
            return 0.0
        return round(self.total_latency_ms / self.tool_calls_total, 1)

    @property
    def status(self) -> BackendStatus:
        if self.circuit_state == "open":
            return "down"
        if self.tool_calls_total and self.tool_calls_error and self.tool_calls_success == 0:
            return "down"
        if self.circuit_state == "half_open" or (
            self.tool_calls_error and self.tool_calls_error >= self.tool_calls_success
        ):
            return "degraded"
        return "up"

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "status": self.status,
            "tool_calls_total": self.tool_calls_total,
            "tool_calls_success": self.tool_calls_success,
            "tool_calls_error": self.tool_calls_error,
            "avg_latency_ms": self.avg_latency_ms,
            "last_error": self.last_error,
            "circuit_state": self.circuit_state,
        }


class MetricsCollector:
    """Registro en memoria de BackendMetrics, uno por servidor (nombre del
    backend o ``__local__`` para las tools propias del gateway)."""

    def __init__(self) -> None:
        self._metrics: dict[str, BackendMetrics] = {}

    def _get(self, server: str) -> BackendMetrics:
        m = self._metrics.get(server)
        if m is None:
            m = BackendMetrics(name=server)
            self._metrics[server] = m
        return m

    def record(
        self,
        server: str,
        *,
        success: bool,
        duration_ms: float,
        error: str | None = None,
        circuit_state: str | None = None,
    ) -> None:
        m = self._get(server)
        m.tool_calls_total += 1
        m.total_latency_ms += duration_ms
        if success:
            m.tool_calls_success += 1
        else:
            m.tool_calls_error += 1
            if error:
                m.last_error = error
        if circuit_state is not None:
            m.circuit_state = circuit_state

    def snapshot(self) -> list[BackendMetrics]:
        return list(self._metrics.values())
