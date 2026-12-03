# ==============================================================================
# SCRIPT_ID: gateway_process_manager
# DESCRIPTION: Lanza, monitorea y reinicia los subprocesos MCP backend mediante
#   asyncio.create_subprocess_exec. Aplica Pilar 1 (reintentos acotados con
#   backoff exponencial; el contador se resetea tras un periodo estable) y cierre
#   ordenado (EOF stdin -> terminate/taskkill /T -> kill) del ARBOL de procesos
#   (Job Object KILL_ON_JOB_CLOSE en Windows).
# INPUTS: {"specs": "list[ServerSpec]"}
# OUTPUTS: {"dict[str, ManagedProcess]": "Procesos vivos por nombre"}
# DEPENDENCIES: [mcp]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
import time
from typing import Any, Callable

from atlasgeo_ai.gateway import settings
from atlasgeo_ai.gateway.config import ServerSpec

# Valores por defecto (se pueden sobreescribir por entorno, ver gateway/settings.py).
_DEFAULT_MAX_RESTARTS = int(settings.DEFAULTS["ATLASGEO_BACKEND_MAX_RESTARTS"])
_DEFAULT_TERMINATION_TIMEOUT = float(settings.DEFAULTS["ATLASGEO_BACKEND_TERMINATION_TIMEOUT_S"])
# Límite del StreamReader de stdout. El default de asyncio (2**16 = 64 KiB)
# revienta con backends que devuelven catálogos grandes en una sola línea
# JSON-RPC (p. ej. list_arcpy_toolboxes de arcgispro, cientos de tools):
# readline() lanza "Separator is found, but chunk is longer than limit",
# el reader task muere y la conexión queda "Connection closed" para
# siempre (incluso health_check) hasta reiniciar el gateway.
_DEFAULT_STDOUT_LIMIT = int(settings.DEFAULTS["ATLASGEO_BACKEND_STDOUT_LIMIT"])

# Backends que abren/controlan software de escritorio: su PID se anota en
# launched_pids.json para que la WebUI pueda "Matar programa" (solo PIDs de AtlasGeo).
_SOFTWARE_BACKENDS = ("qgis", "envi", "metashape", "arcgispro")


class _JobObject:
    """Job Object de Windows con KILL_ON_JOB_CLOSE: al cerrar el handle (o al morir
    el gateway) el SO mata a TODO el arbol asignado. No-op fuera de Windows o si
    la API falla (el cierre cae a taskkill /T)."""

    def __init__(self) -> None:
        self._handle: Any = None
        self._kernel32: Any = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes

            class _BASIC(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class _IO(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class _EXT(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BASIC),
                    ("IoInfo", _IO),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = k32.CreateJobObjectW(None, None)
            if not handle:
                return
            info = _EXT()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info))
            if not ok:
                k32.CloseHandle(handle)
                return
            self._handle, self._kernel32 = handle, k32
        except Exception:  # noqa: BLE001 - sin Job Object se usa taskkill /T
            self._handle = None

    @property
    def active(self) -> bool:
        return self._handle is not None

    def assign(self, pid: int) -> bool:
        if self._handle is None or not pid:
            return False
        try:
            k32 = self._kernel32
            # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            proc = k32.OpenProcess(0x0100 | 0x0001, False, int(pid))
            if not proc:
                return False
            try:
                return bool(k32.AssignProcessToJobObject(self._handle, proc))
            finally:
                k32.CloseHandle(proc)
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        """Cierra el handle: el SO mata lo que siga vivo dentro del job."""
        handle, self._handle = self._handle, None
        if handle is not None:
            with contextlib.suppress(Exception):
                self._kernel32.CloseHandle(handle)


class ManagedProcess:
    """Envuelve un subproceso MCP backend con monitorización y auto-reinicio."""

    # Compat: valores por defecto como atributos; el valor efectivo sale de
    # gateway.settings (env) en el momento de uso.
    MAX_RESTARTS = _DEFAULT_MAX_RESTARTS
    TERMINATION_TIMEOUT = _DEFAULT_TERMINATION_TIMEOUT
    STDOUT_LIMIT = _DEFAULT_STDOUT_LIMIT
    # Cada cuanto el supervisor sondea la salud de la sesion MCP (segundos).
    HEALTH_POLL_S = 2.0
    # Sondeos consecutivos "sesion caida con proceso vivo" antes de reiniciar.
    UNHEALTHY_POLLS = 3

    def __init__(self, spec: ServerSpec, logger: Any) -> None:
        self.spec = spec
        self.logger = logger
        self.process: asyncio.subprocess.Process | None = None
        self.restart_count = 0
        self._stopped = False
        self._started_at: float | None = None
        self._job: _JobObject | None = None
        self._recovery: asyncio.Task | None = None
        # ``health_probe() -> bool``: True si la sesion MCP del backend esta viva.
        # Lo asigna el Gateway (client.connected); None = solo se vigila el proceso.
        self.health_probe: Callable[[], bool] | None = None

    # ----------------------------------------------------------- Settings

    def _max_restarts(self) -> int:
        return settings.get_int("ATLASGEO_BACKEND_MAX_RESTARTS", self.MAX_RESTARTS, minimum=0)

    def _termination_timeout(self) -> float:
        return settings.get_float("ATLASGEO_BACKEND_TERMINATION_TIMEOUT_S", self.TERMINATION_TIMEOUT)

    def _stdout_limit(self) -> int:
        return settings.get_int("ATLASGEO_BACKEND_STDOUT_LIMIT", self.STDOUT_LIMIT)

    def _backoff(self, attempt: int) -> float:
        base = settings.get_float("ATLASGEO_BACKEND_RESTART_BACKOFF_S", allow_zero=True)
        cap = settings.get_float("ATLASGEO_BACKEND_RESTART_BACKOFF_CAP_S", allow_zero=True)
        return min(base * (2 ** max(attempt - 1, 0)), cap)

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
            "[gateway] starting '%s' -> %s %s", self.spec.name, self.spec.command, ' '.join(self.spec.args)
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
            limit=self._stdout_limit(),
        )
        self._started_at = time.monotonic()
        self._attach_job()
        self._register_software_pid()
        self.logger.info("[gateway] '%s' up (pid=%s)", self.spec.name, self.pid)

    def _attach_job(self) -> None:
        """Asigna el hijo a un Job Object (cierre de TODO el arbol en Windows)."""
        if os.name != "nt" or self.process is None:
            return
        if self._job is not None:
            self._job.close()
        job = _JobObject()
        if job.active and job.assign(self.process.pid):
            self._job = job
        else:
            job.close()
            self._job = None

    def _register_software_pid(self) -> None:
        """Anota el PID para 'Matar programa' (API de tools.process_control)."""
        name = self.spec.name.lower()
        if name not in _SOFTWARE_BACKENDS or self.pid is None:
            return
        try:
            from atlasgeo_ai.tools.process_control import register_pid

            register_pid(name, int(self.pid), self.spec.command)
        except Exception as exc:  # noqa: BLE001 - el registro es una ayuda, nunca debe romper el arranque
            self.logger.debug("[gateway] register_pid('%s') omitido: %s", name, exc)

    async def wait(self) -> int:
        """Espera a que el proceso termine; devuelve el código de salida."""
        if self.process is None:
            return -1
        return await self.process.wait()

    async def _kill_tree(self, proc: asyncio.subprocess.Process) -> None:
        """Mata el proceso y sus descendientes (taskkill /T /F en Windows)."""
        if os.name == "nt":
            def _run() -> None:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
                )

            with contextlib.suppress(Exception):
                await asyncio.to_thread(_run)
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()

    async def stop(self) -> None:
        """Cierre ordenado del subproceso (Pilar 2: sin dejar temporales vivos)."""
        self._stopped = True
        await self._cancel_recovery()
        proc = self.process
        if proc is None or proc.returncode is not None:
            if self._job is not None:
                self._job.close()
                self._job = None
            return

        timeout = self._termination_timeout()
        self.logger.info("[gateway] stopping '%s' (pid=%s)", self.spec.name, self.pid)
        with contextlib.suppress(Exception):
            proc.stdin.close()
        await asyncio.sleep(0.05)  # deja que el child procese el EOF de stdin

        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except (asyncio.TimeoutError, ProcessLookupError, ConnectionResetError):
            self.logger.warning("[gateway] '%s' no salió a tiempo; terminando el árbol", self.spec.name)
            if os.name == "nt":
                await self._kill_tree(proc)
            else:
                with contextlib.suppress(ProcessLookupError, OSError):
                    proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=timeout)
            except (asyncio.TimeoutError, ProcessLookupError, ConnectionResetError):
                self.logger.error("[gateway] '%s' colgado; forzando cierre", self.spec.name)
                await self._kill_tree(proc)
                with contextlib.suppress(Exception):
                    await proc.wait()
        if self._job is not None:  # lo que siga vivo dentro del job muere con el handle
            self._job.close()
            self._job = None
        self.logger.info("[gateway] '%s' detenido (rc=%s)", self.spec.name, proc.returncode)

    # ------------------------------------------------------- Monitorización

    async def _cancel_recovery(self) -> None:
        task, self._recovery = self._recovery, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task

    def _uptime(self) -> float:
        return 0.0 if self._started_at is None else time.monotonic() - self._started_at

    def _maybe_reset_counter(self) -> None:
        """Un backend estable el tiempo suficiente 'perdona' sus caidas anteriores."""
        if self.restart_count and self._uptime() >= settings.get_float("ATLASGEO_BACKEND_STABLE_RESET_S"):
            self.logger.info(
                "[gateway] '%s' estable %.0fs: contador de reinicios a 0", self.spec.name, self._uptime()
            )
            self.restart_count = 0

    async def _wait_exit_or_unhealthy(self) -> tuple[int | None, bool]:
        """Espera la muerte del proceso O que su sesion MCP muera con el proceso
        vivo. Devuelve (rc, unhealthy). Mientras una reconexion (on_exit) sigue en
        curso no se sondea la salud: connected=False es esperable ahi."""
        assert self.process is not None
        wait_task = asyncio.ensure_future(self.process.wait())
        bad_polls = 0
        try:
            while True:
                done, _ = await asyncio.wait({wait_task}, timeout=self.HEALTH_POLL_S)
                if done:
                    return wait_task.result(), False
                self._maybe_reset_counter()
                recovering = self._recovery is not None and not self._recovery.done()
                probe = self.health_probe
                if probe is None or recovering:
                    bad_polls = 0
                    continue
                try:
                    alive = bool(probe())
                except Exception:  # noqa: BLE001
                    alive = True
                bad_polls = 0 if alive else bad_polls + 1
                if bad_polls >= self.UNHEALTHY_POLLS:
                    return None, True
        finally:
            if not wait_task.done():
                wait_task.cancel()
                with contextlib.suppress(BaseException):
                    await wait_task

    async def _run_on_exit(self, on_exit, rc: int | None, restarted: bool) -> None:
        try:
            await on_exit(rc, restarted)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.logger.error("[gateway] on_exit de '%s' falló: %s", self.spec.name, exc)

    async def _restart_with_backoff(self) -> bool:
        """Relanza el proceso con backoff exponencial. Si ``start()`` lanza, lo
        captura, lo registra y reintenta hasta agotar MAX_RESTARTS. False = agotado."""
        limit = self._max_restarts()
        while not self._stopped:
            if self.restart_count >= limit:
                return False
            self.restart_count += 1
            delay = self._backoff(self.restart_count)
            if delay > 0:
                self.logger.info(
                    "[gateway] '%s' reinicio %s/%s en %.1fs", self.spec.name, self.restart_count, limit, delay
                )
                await asyncio.sleep(delay)
            if self._stopped:
                return False
            try:
                await self.start()
                return True
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.logger.error(
                    "[gateway] '%s' no pudo relanzarse (%s/%s): %s: %s", self.spec.name, self.restart_count, limit, type(exc).__name__, exc
                )
                self.process = None
        return False

    async def supervise(self, on_exit) -> None:
        """Bucle de supervisión: reinicia el subproceso si muere o si su sesión
        MCP muere con el proceso vivo.

        - ``restart_count`` se resetea tras ``ATLASGEO_BACKEND_STABLE_RESET_S`` de
          estabilidad (3 caidas en semanas ya no matan el backend).
        - Backoff exponencial entre reinicios; un ``start()`` que lanza se captura
          y cuenta como intento fallido (la task nunca muere en silencio).
        - ``on_exit(rc, restarted)`` (reconexion de la sesion al proceso NUEVO) se
          ejecuta en su propia task: no bloquea este bucle.
        """
        try:
            while not self._stopped:
                if self.process is None:
                    await asyncio.sleep(0.5)
                    continue

                rc, unhealthy = await self._wait_exit_or_unhealthy()
                if self._stopped:
                    return
                self._maybe_reset_counter()

                if unhealthy:
                    self.logger.warning(
                        "[gateway] '%s': la sesión MCP murió con el proceso vivo (pid=%s); se reinicia el backend",
                        self.spec.name, self.pid
                    )
                    proc = self.process
                    if proc is not None and proc.returncode is None:
                        await self._kill_tree(proc)
                        with contextlib.suppress(Exception):
                            rc = await asyncio.wait_for(proc.wait(), timeout=self._termination_timeout())
                else:
                    self.logger.warning(
                        "[gateway] '%s' terminó (rc=%s, reinicios=%s)", self.spec.name, rc, self.restart_count
                    )

                # Una reconexion anterior aun en curso apunta al proceso muerto.
                await self._cancel_recovery()

                restarted = await self._restart_with_backoff()
                if self._stopped:
                    return
                if not restarted:
                    self.logger.error(
                        "[gateway] '%s' excedió %s reinicios. Se detiene.", self.spec.name, self._max_restarts()
                    )
                    self._stopped = True
                    self.process = None
                    if on_exit is not None:
                        await self._run_on_exit(on_exit, rc, False)
                    return

                if on_exit is not None:
                    self._recovery = asyncio.create_task(
                        self._run_on_exit(on_exit, rc, True), name=f"recover-{self.spec.name}"
                    )
        finally:
            await self._cancel_recovery()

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
