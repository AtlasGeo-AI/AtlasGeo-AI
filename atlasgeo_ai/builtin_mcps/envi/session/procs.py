"""Procesos de ENVI/IDL: sus nombres, el lock de una sesion y atajos a `core.procs` (matar el arbol, buscar
otras instancias que ocupan la licencia)."""

from __future__ import annotations

import subprocess
import threading
from typing import Any

from atlasgeo_ai.core.procs import NO_WINDOW, kill_popen  # noqa: F401 - NO_WINDOW lo usan manager/headless
from atlasgeo_ai.core.procs import running as core_running

RUN_LOCK = threading.Lock()  # un pedido a ENVI a la vez (licencia, RAM y un solo hilo de IDL)

# Procesos que son un ENVI abierto. `idl.exe` no esta: un IDL suelto no ocupa la licencia de ENVI.
ENVI_PROCS = ("envi.exe", "envi_idl.exe", "envi_classic.exe", "envi_classic_idl.exe", "idlrt.exe")
# Para saber si una sesion conectada sigue viva mientras esta ocupada (sin latido) basta con que quede IDL corriendo.
IDL_PROCS = (*ENVI_PROCS, "idl.exe")


def kill_tree(proc: subprocess.Popen) -> None:
    """Mata ENVI/IDL y sus hijos y lo recoge (con tope de tiempo: se usa tambien al salir)."""
    kill_popen(proc)


def running(names: tuple[str, ...] = ENVI_PROCS, exclude: set[int] | None = None) -> list[dict[str, Any]]:
    """Procesos con alguno de esos nombres, salvo los PID de `exclude` (los de AtlasGeo)."""
    return core_running(names, exclude)
