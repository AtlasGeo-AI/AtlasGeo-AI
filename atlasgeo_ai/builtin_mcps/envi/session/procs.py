"""Procesos de ENVI/IDL: lanzar con consola oculta, matar el arbol y detectar otras instancias (licencia de una sesion)."""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Any

RUN_LOCK = threading.Lock()  # un pedido a ENVI a la vez (licencia, RAM y un solo hilo de IDL)

# Procesos que son un ENVI abierto. `idl.exe` no esta: un IDL suelto no ocupa la licencia de ENVI.
ENVI_PROCS = ("envi.exe", "envi_idl.exe", "envi_classic.exe", "envi_classic_idl.exe", "idlrt.exe")
# Para saber si una sesion conectada sigue viva mientras esta ocupada (sin latido) basta con que quede IDL corriendo.
IDL_PROCS = ENVI_PROCS + ("idl.exe",)


def hidden_console() -> dict[str, Any]:
    """kwargs de Popen: consola propia y oculta (la ventana de ENVI es aparte)."""
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {"startupinfo": si, "creationflags": subprocess.CREATE_NEW_CONSOLE}


def kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def running(names: tuple[str, ...] = ENVI_PROCS, exclude: set[int] | None = None) -> list[dict[str, Any]]:
    """Procesos con alguno de esos nombres, salvo los PID de `exclude` (los de AtlasGeo)."""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             errors="replace", timeout=15,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    skip = exclude or set()
    found = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() in names and parts[1].isdigit() and int(parts[1]) not in skip:
            found.append({"name": parts[0], "pid": int(parts[1])})
    return found
