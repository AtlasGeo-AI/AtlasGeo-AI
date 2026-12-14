"""Procesos de ENVI/IDL: sus nombres y el lock de una sesion. Buscarlos y terminarlos es de `core.procs`."""

from __future__ import annotations

import threading

RUN_LOCK = threading.Lock()  # un pedido a ENVI a la vez (licencia, RAM y un solo hilo de IDL)

# Procesos que son un ENVI abierto. `idl.exe` no esta: un IDL suelto no ocupa la licencia de ENVI.
ENVI_PROCS = ("envi.exe", "envi_idl.exe", "envi_classic.exe", "envi_classic_idl.exe", "idlrt.exe")
# Para saber si una sesion conectada sigue viva mientras esta ocupada (sin latido) basta con que quede IDL corriendo.
IDL_PROCS = (*ENVI_PROCS, "idl.exe")
