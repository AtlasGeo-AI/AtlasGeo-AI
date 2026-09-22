# ==============================================================================
# SCRIPT_ID: gateway_process_manager
# DESCRIPTION: Lanza, monitorea y reinicia los subprocesos MCP backend mediante
#   asyncio.create_subprocess_exec. Aplica Pilar 1 (máx 3 reintentos) y
#   cierre ordenado (EOF stdin -> SIGTERM -> SIGKILL).
# INPUTS: {"specs": "list[ServerSpec]"}
# OUTPUTS: {"dict[str, ManagedProcess]": "Procesos vivos por nombre"}
# DEPENDENCIES: [mcp]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
from typing import Any

from atlas_ai.gateway.config import ServerSpec


class ManagedProcess:
    """Envuelve un subproceso MCP backend con monitorización y auto-reinicio."""

    MAX_RESTARTS = 3
    TERMINATION_TIMEOUT = 5.0
    # Límite del StreamReader de stdout. El default de asyncio (2**16 = 64 KiB)
    # revienta con backends que devuelven catálogos grandes en una sola línea
    # JSON-RPC (p. ej. list_arcpy_toolboxes de arcgispro, cientos de tools):
    # readline() lanza "Separator is found, but chunk is longer than limit",
    # el reader task muere y la conexión queda "Connection closed" para
    # siempre (incluso health_check) hasta reiniciar el gateway.
    STDOUT_LIMIT = 16 * 1024 * 1024  # 16 MiB

    def __init__(self, spec: ServerSpec, logger: Any) -> None:
        self.spec = spec
        self.logger = logger
        self.process: asyncio.subprocess.Process | None = None
        self.restart_count = 0
        self._stopped = False

    # ------------------------------------------------------------------ API

    @property
    def pid(self) -> int | None:
        return self.process.pid if self.process else None

    @property
    def running(self) -> bool:
        return bool(self.process) and self.process.returncode is None

    async def start(self) -> None:
        """Lanza el subproceso del MCP backend."""
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        env = {**os.environ.copy(), **self.spec.env}

        self.logger.info(
            f"[gateway] starting '{self.spec.name}' -> {self.spec.command} {' '.join(self.spec.args)}"
        )
        self.process = await asyncio.create_subprocess_exec(
            self.spec.command,
            *self.spec.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.spec.cwd),
            env=env,
            creationflags=creationflags,
            limit=self.STDOUT_LIMIT,
        )
        self.logger.info(f"[gateway] '{self.spec.name}' up (pid={self.pid})")

    async def wait(self) -> int:
        """Espera a que el proceso termine; devuelve el código de salida."""
        if self.process is None:
            return -1
        return await self.process.wait()
    async def stop(self) -> None:
        """Cierre ordenado del subproceso (Pilar 2: sin dejar temporales vivos)."""
        self._stopped = True
        proc = self.process
        if proc is None or proc.returncode is not None:
            return

        self.logger.info(f"[gateway] stopping '{self.spec.name}' (pid={self.pid})")
        with contextlib.suppress(Exception):
            proc.stdin.close()
        await asyncio.sleep(0.05)  # deja que el child procese el EOF de stdin

        try:
            await asyncio.wait_for(proc.wait(), timeout=self.TERMINATION_TIMEOUT)
        except (asyncio.TimeoutError, ProcessLookupError, ConnectionResetError):
            self.logger.warning(f"[gateway] '{self.spec.name}' no salió a tiempo; enviando SIGTERM")
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=self.TERMINATION_TIMEOUT)
            except (asyncio.TimeoutError, ProcessLookupError, ConnectionResetError):
                self.logger.error(f"[gateway] '{self.spec.name}' colgado; enviando SIGKILL")
                with contextlib.suppress(ProcessLookupError, OSError):
                    proc.kill()
                with contextlib.suppress(Exception):
                    await proc.wait()
        self.logger.info(f"[gateway] '{self.spec.name}' detenido (rc={proc.returncode})")

    # ------------------------------------------------------- Monitorización

    async def supervise(self, on_exit) -> None:
        """Bucle de supervisión: reinicia el subproceso si muere (máx 3).

        Args:
            on_exit: corrutina ``on_exit(rc, restarted)`` llamada DESPUÉS de que
                el subproceso se haya reiniciado (o tras agotar los reintentos),
                para que el cliente reconecte el session al proceso NUEVO. Si se
                llamara antes de ``self.start()`` (como ocurría antes), el
                intento de reconexión siempre fallaría contra el proceso muerto
                y el backend quedaría huérfano para siempre tras el primer crash.
        """
        while not self._stopped:
            if self.process is None:
                await asyncio.sleep(0.5)
                continue

            rc = await self.wait()
            if self._stopped:
                return

            self.logger.warning(
                f"[gateway] '{self.spec.name}' terminó (rc={rc}, reinicios={self.restart_count})"
            )

            if self.restart_count >= self.MAX_RESTARTS:
                self.logger.error(
                    f"[gateway] '{self.spec.name}' excedió {self.MAX_RESTARTS} reinicios. Se detiene."
                )
                self._stopped = True
                if on_exit is not None:
                    await on_exit(rc, False)
                return

            self.restart_count += 1
            await self.start()
            if on_exit is not None:
                await on_exit(rc, True)

    # ------------------------------------------------------------- Extras

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.spec.name,
            "pid": self.pid,
            "running": self.running,
            "restarts": self.restart_count,
            "command": [self.spec.command, *self.spec.args],
            "cwd": str(self.spec.cwd),
        }
