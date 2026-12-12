"""Procesos de ENVI/IDL: matar el arbol de un proceso y detectar otras instancias (licencia de una sesion)."""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Any

RUN_LOCK = threading.Lock()  # un pedido a ENVI a la vez (licencia, RAM y un solo hilo de IDL)

# Procesos que son un ENVI abierto. `idl.exe` no esta: un IDL suelto no ocupa la licencia de ENVI.
ENVI_PROCS = ("envi.exe", "envi_idl.exe", "envi_classic.exe", "envi_classic_idl.exe", "idlrt.exe")
# Para saber si una sesion conectada sigue viva mientras esta ocupada (sin latido) basta con que quede IDL corriendo.
IDL_PROCS = (*ENVI_PROCS, "idl.exe")

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0   # creationflags: sin consola propia
_TASKLIST_TIMEOUT_S = 15
_KILL_TIMEOUT_S = 15
_WAIT_AFTER_KILL_S = 5


def kill_tree(proc: subprocess.Popen) -> None:
    """Mata el proceso y sus hijos y lo recoge. Con tope de tiempo: se usa tambien al salir (atexit)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False,
                           timeout=_KILL_TIMEOUT_S, creationflags=NO_WINDOW)
        else:
            proc.kill()
        proc.wait(timeout=_WAIT_AFTER_KILL_S)       # sin esto, en POSIX el hijo quedaba zombie
    except (OSError, subprocess.SubprocessError):
        pass


def running(names: tuple[str, ...] = ENVI_PROCS, exclude: set[int] | None = None) -> list[dict[str, Any]]:
    """Procesos con alguno de esos nombres, salvo los PID de `exclude` (los de AtlasGeo)."""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                             timeout=_TASKLIST_TIMEOUT_S, creationflags=NO_WINDOW, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    skip = exclude or set()
    found = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() in names and parts[1].isdigit() and int(parts[1]) not in skip:
            found.append({"name": parts[0], "pid": int(parts[1])})
    return found
