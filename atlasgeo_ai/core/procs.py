"""Procesos externos: buscar programas abiertos y terminar un proceso con TODOS sus hijos.

Unico sitio con `taskkill`/`tasklist` (Windows) y `killpg` (POSIX): el gateway, la CLI y los servidores MCP (ENVI,
Metashape, QGIS sin ventana, PDAL) lo reutilizan. Siempre con tope de tiempo: se usa tambien al salir (atexit) y
durante una cancelacion, donde un comando colgado bloquearia el cierre.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
from typing import Any

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0   # creationflags: sin consola propia
KILL_TIMEOUT_S = 15.0
WAIT_AFTER_KILL_S = 5.0
LIST_TIMEOUT_S = 15.0


def list_processes() -> list[tuple[str, int]]:
    """(nombre de imagen, pid) de los procesos en marcha. Solo Windows; en otros sistemas, lista vacia."""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                             timeout=LIST_TIMEOUT_S, creationflags=NO_WINDOW, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[1].isdigit():
            found.append((parts[0], int(parts[1])))
    return found


def running(names: tuple[str, ...], exclude: set[int] | None = None) -> list[dict[str, Any]]:
    """Procesos cuya imagen es alguno de `names` (sin distinguir mayusculas), salvo los PID de `exclude`."""
    wanted = {n.lower() for n in names}
    skip = exclude or set()
    return [{"name": name, "pid": pid} for name, pid in list_processes()
            if name.lower() in wanted and pid not in skip]


def kill_tree(pid: int, timeout: float = KILL_TIMEOUT_S) -> bool:
    """Termina el proceso `pid` y sus hijos (taskkill /T en Windows; su grupo en POSIX). True si se pudo."""
    try:
        if os.name == "nt":
            res = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False,
                                 timeout=timeout, creationflags=NO_WINDOW)
            return res.returncode == 0
        group = os.getpgid(pid)
        if group != os.getpgid(0):        # su propio grupo (start_new_session): se van tambien los nietos
            os.killpg(group, signal.SIGKILL)
        else:                             # mismo grupo que quien llama: solo ese proceso (no matarse a si mismo)
            os.kill(pid, signal.SIGKILL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def kill_popen(proc: subprocess.Popen, timeout: float = KILL_TIMEOUT_S) -> None:
    """Termina un `Popen` con su arbol y lo recoge (sin `wait`, en POSIX quedaba zombie)."""
    if proc.poll() is None:
        kill_tree(proc.pid, timeout)
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        proc.wait(timeout=WAIT_AFTER_KILL_S)


async def kill_async(proc: asyncio.subprocess.Process, timeout: float = KILL_TIMEOUT_S) -> None:
    """`kill_popen` para un proceso de asyncio. Segura durante una cancelacion: nunca tapa la excepcion original."""
    if proc.returncode is None and proc.pid:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(kill_tree, proc.pid, timeout)
    with contextlib.suppress(ProcessLookupError, OSError):
        proc.kill()
    with contextlib.suppress(BaseException):
        await asyncio.wait_for(proc.wait(), timeout=WAIT_AFTER_KILL_S)


async def communicate_or_kill(proc: asyncio.subprocess.Process, payload: bytes | None,
                              timeout: float) -> tuple[bytes, bytes]:
    """`proc.communicate(payload)` con tope de tiempo. Si vence (asyncio.TimeoutError) o la llamada se cancela, el
    proceso y todos sus hijos se terminan antes de propagar la excepcion: un worker nunca queda huerfano."""
    try:
        return await asyncio.wait_for(proc.communicate(payload), timeout=timeout)
    except BaseException:
        await kill_async(proc)
        raise
