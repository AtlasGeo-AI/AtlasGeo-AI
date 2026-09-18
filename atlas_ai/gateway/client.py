# ==============================================================================
# SCRIPT_ID: gateway_client
# DESCRIPTION: Cliente stdio unificado. Conecta un ClientSession MCP al
#   subproceso backend gestionado por ManagedProcess (mismo cableado que
#   stdio_client pero sobre un proceso ya lanzado con create_subprocess_exec)
#   y extrae el catálogo de herramientas con list_tools().
# INPUTS: {"process": "ManagedProcess"}
# OUTPUTS: {"tools": "list[mcp.types.Tool]"}
# DEPENDENCIES: [mcp, anyio]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import anyio
from mcp import ClientSession
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage, Tool

from atlas_ai.gateway.process import ManagedProcess

_ENCODING = "utf-8"

_STOP = object()  # centinela de cola de requests


class BackendDownError(RuntimeError):
    """Un backend MCP está caído o desconectado (app externa cerrada, etc.)."""

    def __init__(self, server: str, reason: str) -> None:
        super().__init__(f"el backend '{server}' está caído o desconectado: {reason}")
        self.server = server


class BackendClient:
    """Cliente MCP para un único servidor backend (session + catálogo de tools).

    El ``ClientSession`` MCP (que internamente crea un task-group con cancel
    scope propio) se ejecuta en UNA task dedicada: se entra y se sale dentro de
    la misma corutina ``_session_runner``. Todas las llamadas (list_tools,
    call_tool) se despachan a esa task mediante una cola. Esto evita que los
    cancel scopes del session cancelen la task del caller (main).
    """

    def __init__(self, managed: ManagedProcess, logger: Any) -> None:
        self.managed = managed
        self.logger = logger
        self.tools: list[Tool] = []
        self._connected = False
        self._ready = asyncio.Event()
        self._requests: asyncio.Queue = asyncio.Queue()
        self._session_task: asyncio.Task | None = None
        self._reader_task: asyncio.Task | None = None
        self._writer_task: asyncio.Task | None = None
        self._stderr_task: asyncio.Task | None = None
        self._read_writer: Any = None
        self._write_reader: Any = None
        self._last_error: Exception | None = None

    # ------------------------------------------------------------------ API

    @property
    def name(self) -> str:
        return self.managed.spec.name

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self, *, max_attempts: int = 5, backoff_cap: float = 30.0) -> list[Tool]:
        """Abre el session stdio con reintentos y backoff exponencial (REGLA 1.2:
        el gateway nunca debe quedar mudo ante un fallo transitorio de conexión,
        p. ej. el backend aún no terminó de arrancar)."""
        delay = 1.0
        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                return await self._connect_once()
            except asyncio.CancelledError:
                # Cancelación real (shutdown, disconnect): limpiar y propagar,
                # nunca tratarla como fallo transitorio a reintentar.
                await self._cleanup_failed_attempt()
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                await self._cleanup_failed_attempt()
                if attempt == max_attempts:
                    break
                self.logger.warning(
                    f"[gateway] '{self.name}' intento {attempt}/{max_attempts} de "
                    f"conexión falló ({exc}); reintentando en {delay:.1f}s"
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, backoff_cap)
        assert last_exc is not None
        raise last_exc

    async def _connect_once(self) -> list[Tool]:
        """Un único intento de abrir el session stdio y extraer las tools."""
        self._last_error = None
        self._ready = asyncio.Event()
        self._requests = asyncio.Queue()

        process = self.managed.process
        if process is None:
            raise RuntimeError(f"[gateway] proceso de '{self.name}' no iniciado")

        read_writer, read_stream = anyio.create_memory_object_stream(0)
        write_stream, write_reader = anyio.create_memory_object_stream(0)
        self._read_writer = read_writer
        self._write_reader = write_reader

        self._reader_task = asyncio.create_task(
            self._stdout_reader(process, read_writer), name=f"reader-{self.name}"
        )
        self._writer_task = asyncio.create_task(
            self._stdin_writer(process, write_reader), name=f"writer-{self.name}"
        )
        self._stderr_task = asyncio.create_task(
            self._stderr_reader(process), name=f"stderr-{self.name}"
        )

        self._session_task = asyncio.create_task(
            self._session_runner(read_stream, write_stream), name=f"session-{self.name}"
        )
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=60)
        except asyncio.TimeoutError as exc:
            raise RuntimeError(
                f"[gateway] timeout inicializando session de '{self.name}'"
            ) from exc

        if self._last_error is not None:
            raise self._last_error
        if not self._connected:
            raise RuntimeError(f"[gateway] '{self.name}' no quedó conectado")

        self.logger.info(
            f"[gateway] '{self.name}': {len(self.tools)} herramientas registradas"
        )
        return self.tools

    async def _cleanup_failed_attempt(self) -> None:
        """Cancela las tareas huérfanas de un intento de conexión fallido antes
        de reintentar (evita fugas de tasks/streams entre reintentos)."""
        self._connected = False
        tasks = [self._session_task, self._reader_task, self._writer_task, self._stderr_task]
        self._session_task = self._reader_task = self._writer_task = self._stderr_task = None
        for task in tasks:
            if task is not None and not task.done():
                task.cancel()
        for task in tasks:
            if task is not None:
                with contextlib.suppress(BaseException):
                    await task
        with contextlib.suppress(Exception):
            if self._read_writer is not None:
                await self._read_writer.aclose()
            if self._write_reader is not None:
                await self._write_reader.aclose()
        self._read_writer = self._write_reader = None

    async def call_tool(self, name: str, arguments: dict[str, Any] | None) -> Any:
        """Reenvía una llamada de herramienta al servidor backend."""
        if not self._connected or self._session_task is None:
            raise BackendDownError(
                self.name,
                "el backend no tiene una sesión MCP inicializada (p. ej. la "
                "app externa está cerrada o el bridge no arrancó)",
            )

        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        await self._requests.put((name, arguments, fut))
        return await fut

    async def disconnect(self) -> None:
        """Cierra session, streams y tareas del cliente (no toca el proceso)."""
        self._connected = False
        self.tools = []

        if self._session_task is not None and not self._session_task.done():
            await self._requests.put(_STOP)
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(self._session_task, timeout=10)
        self._session_task = None

        tasks = [self._reader_task, self._writer_task, self._stderr_task]
        self._reader_task = self._writer_task = self._stderr_task = None
        for task in tasks:
            if task is not None and not task.done():
                task.cancel()
        for task in tasks:
            if task is not None:
                with contextlib.suppress(BaseException):
                    await task

        with contextlib.suppress(Exception):
            if self._read_writer is not None:
                await self._read_writer.aclose()
            if self._write_reader is not None:
                await self._write_reader.aclose()
        self._read_writer = self._write_reader = None

    def describe(self) -> dict[str, Any]:
        return {
            "server": self.name,
            "connected": self._connected,
            "tools": [t.name for t in self.tools],
            "process": self.managed.describe(),
        }

    # ------------------------------------------------------- Worker de session

    async def _session_runner(self, read_stream: Any, write_stream: Any) -> None:
        """Entra el ClientSession en esta task y atiende la cola de requests."""
        try:
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.list_tools()
                self.tools = list(result.tools)
                self._connected = True
                self._ready.set()

                while True:
                    item = await self._requests.get()
                    if item is _STOP:
                        break
                    name, arguments, fut = item
                    try:
                        outcome = await session.call_tool(name, arguments)
                        if not fut.done():
                            fut.set_result(outcome)
                    except Exception as exc:  # noqa: BLE001
                        self.logger.error(
                            f"[gateway] '{self.name}' call_tool('{name}') falló: {exc}"
                        )
                        if not fut.done():
                            fut.set_exception(exc)
        except asyncio.CancelledError:
            self._last_error = asyncio.CancelledError("session cancelada")
            self._ready.set()
            raise
        except Exception as exc:  # noqa: BLE001
            self.logger.error(
                f"[gateway] session runner de '{self.name}' terminó con error: {exc}"
            )
            self._last_error = exc
            self._connected = False
            self._ready.set()

    # ------------------------------------------------------- Lectura/escritura

    async def _stdout_reader(self, process: asyncio.subprocess.Process, read_writer: Any) -> None:
        """Lee stdout del subproceso, parsea JSON-RPC y lo reenvía al session."""
        assert process.stdout is not None
        buffer = ""
        try:
            async with read_writer:
                while True:
                    raw = await process.stdout.readline()
                    if not raw:
                        break
                    chunk = raw.decode(_ENCODING, errors="replace")
                    lines = (buffer + chunk).split("\n")
                    buffer = lines.pop()
                    for line in lines:
                        if not line.strip():
                            continue
                        try:
                            message = JSONRPCMessage.model_validate_json(line)
                        except Exception as exc:  # noqa: BLE001
                            self.logger.debug(
                                f"[gateway] '{self.name}' línea no JSON-RPC: {line[:80]!r}"
                            )
                            await read_writer.send(exc)
                            continue
                        await read_writer.send(SessionMessage(message))
        except (anyio.ClosedResourceError, asyncio.CancelledError):
            await anyio.lowlevel.checkpoint()
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(f"[gateway] '{self.name}' stdout reader: {exc}")

    async def _stdin_writer(self, process: asyncio.subprocess.Process, write_reader: Any) -> None:
        """Envía los mensajes del session hacia el stdin del subproceso."""
        assert process.stdin is not None
        try:
            async with write_reader:
                async for session_message in write_reader:
                    payload = session_message.message.model_dump_json(
                        by_alias=True, exclude_none=True
                    )
                    process.stdin.write((payload + "\n").encode(_ENCODING, errors="replace"))
                    await process.stdin.drain()
        except (anyio.ClosedResourceError, asyncio.CancelledError, BrokenPipeError):
            await anyio.lowlevel.checkpoint()
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(f"[gateway] '{self.name}' stdin writer: {exc}")

    async def _stderr_reader(self, process: asyncio.subprocess.Process) -> None:
        """Reenvía stderr del subproceso al logger (evita llenar el pipe)."""
        assert process.stderr is not None
        try:
            while True:
                raw = await process.stderr.readline()
                if not raw:
                    break
                text = raw.decode(_ENCODING, errors="replace").rstrip()
                if text:
                    self.logger.debug(f"[gateway] [{self.name} stderr] {text}")
        except asyncio.CancelledError:
            await anyio.lowlevel.checkpoint()
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(f"[gateway] '{self.name}' stderr reader: {exc}")