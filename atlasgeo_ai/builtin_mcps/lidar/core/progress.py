"""Tipo del callback de progreso y la excepción de cancelación que comparten los procesos largos."""

from __future__ import annotations

from typing import Callable


Progress = Callable[[str], None]


def _noop(_: str) -> None:
    return None


class Cancelled(Exception):
    """El usuario detuvo el proceso. `progress("")` es un latido: quien llama lo usa para lanzar Cancelled."""
