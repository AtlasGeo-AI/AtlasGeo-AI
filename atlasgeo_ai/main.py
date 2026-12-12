# ==============================================================================
# SCRIPT_ID: atlasgeo_gateway_main
# DESCRIPTION: Punto de entrada del gateway. Lanza y monitoriza los subprocesos
#   MCP (qgis, spatialite, obsidian, ...), conecta el cliente stdio unificado a
#   cada uno (list_tools), construye el enrutador central y expone el servidor
#   MCP del gateway (FastMCP) por stdio para que los LLM clients se conecten a
#   UN solo MCP.
# INPUTS: {"cli": "sin argumentos (usa .env / registro por defecto)"}
# OUTPUTS: {"stdio": "Servidor MCP del gateway"}
# DEPENDENCIES: [mcp, anyio]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
from typing import Any

from atlasgeo_ai.brain.vault_adapter import BrainVault
from atlasgeo_ai.core import event_loop
from atlasgeo_ai.core.activity_store import ActivityStore
from atlasgeo_ai.core.event_bus import EventBus
from atlasgeo_ai.core.job_orchestrator import JobOrchestrator
from atlasgeo_ai.core.logs import setup_process_logging
from atlasgeo_ai.executor.sandbox import Sandbox
from atlasgeo_ai.gateway import daemon
from atlasgeo_ai.gateway.client import BackendClient
from atlasgeo_ai.gateway.config import ServerSpec, get_server_registry
from atlasgeo_ai.gateway.local_tools import build_local_tools
from atlasgeo_ai.gateway.process import ManagedProcess
from atlasgeo_ai.gateway.router import LOCAL, Router
from atlasgeo_ai.gateway.server import GatewayFastMCP

SERVER_ID = "gateway"
logger = logging.getLogger("atlasgeo.supervisor")

ENV_BACKEND_START_TIMEOUT = "ATLASGEO_BACKEND_START_TIMEOUT_S"
DEFAULT_BACKEND_START_TIMEOUT_S = 180.0


def _backend_start_timeout() -> float:
    """Tope TOTAL para arrancar todos los backends en paralelo (env tolerante)."""
    try:
        value = float(os.getenv(ENV_BACKEND_START_TIMEOUT, "").strip() or DEFAULT_BACKEND_START_TIMEOUT_S)
    except ValueError:
        return DEFAULT_BACKEND_START_TIMEOUT_S
    return value if value > 0 else DEFAULT_BACKEND_START_TIMEOUT_S


def _install_shutdown_signals(loop: asyncio.AbstractEventLoop, event: asyncio.Event) -> None:
    """SIGINT/SIGTERM (y SIGBREAK en Windows) piden el apagado ordenado.
    add_signal_handler no existe en el loop de Windows: se cae a signal.signal
    (el handler corre en el hilo principal y despierta el loop con threadsafe)."""

    def _request(*_a: Any) -> None:
        with contextlib.suppress(RuntimeError):  # loop ya cerrado
            loop.call_soon_threadsafe(event.set)

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            loop.add_signal_handler(sig, event.set)
        except (NotImplementedError, RuntimeError, ValueError):
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, _request)


class Gateway:
    """Orquestador: ciclos de vida de proceso + cliente + enrutador + servidor."""

    def __init__(self) -> None:
        self.logger = logger
        self.event_bus = EventBus(logger=logger, store=ActivityStore())
        self.router = Router(logger, event_bus=self.event_bus)
        self.sandbox = Sandbox(logger=logger)
        self.vault = BrainVault(logger=logger)
        self.orchestrator = JobOrchestrator(self.event_bus, vault=self.vault, logger=logger)
        self.managed: dict[str, ManagedProcess] = {}
        self.clients: dict[str, BackendClient] = {}
        self._super_tasks: dict[str, asyncio.Task] = {}
        self._specs: dict[str, ServerSpec] = {}  # spec con el que arranco cada backend (para reload)
        self._reload_lock = asyncio.Lock()
        self._local_tools: list[tuple[Any, Any]] = []

    # ---------------------------------------------------------- Arranque

    def _register_local_tools(self) -> None:
        self.vault.ensure_structure()
        self._ensure_self_describing_config()
        self._local_tools = list(
            build_local_tools(
                self.router, self.sandbox, self.vault, self.logger,
                reload=self.reload, orchestrator=self.orchestrator,
            )
        )
        for tool, handler in self._local_tools:
            self.router.register_local(tool, handler)

    async def _start_backend(self, spec: ServerSpec) -> str | None:
        """Arranca, conecta y registra UN backend. Devuelve None si quedo listo o
        el texto del error. Un backend que falla NO queda en `managed` (asi
        `reload()` lo reintenta) y su proceso se detiene."""
        mp = ManagedProcess(spec, self.logger)
        try:
            await mp.start()
            client = BackendClient(mp, self.logger)
            await client.connect()
        except asyncio.CancelledError:
            with contextlib.suppress(BaseException):
                await asyncio.shield(mp.stop())
            raise
        except Exception as exc:  # noqa: BLE001
            self.logger.error("[gateway] fallo al conectar '%s': %s", spec.name, exc)
            with contextlib.suppress(Exception):
                await mp.stop()
            await self.event_bus.publish("backend_down", {"server": spec.name, "reason": str(exc)})
            return str(exc) or type(exc).__name__

        self.managed[spec.name] = mp
        self._specs[spec.name] = spec
        self.clients[spec.name] = client
        self.router.register(client)
        self._super_tasks[spec.name] = asyncio.create_task(
            self._supervise(spec.name, client), name=f"supervise-{spec.name}"
        )
        self.logger.info(
            "[gateway] backend '%s' listo (%s herramientas)", spec.name, len(client.tools)
        )
        await self.event_bus.publish("backend_up", {"server": spec.name, "tools": len(client.tools)})
        return None

    async def start_backends(self) -> None:
        """Registra las tools locales PRIMERO (disponibles de inmediato) y lanza
        todos los backends MCP en paralelo, con un tope total de tiempo."""
        specs = get_server_registry()
        if not specs:
            self.logger.warning("[gateway] no hay servidores MCP registrados")

        self._register_local_tools()
        self._brain_sync = asyncio.create_task(asyncio.to_thread(self._sync_brain))

        if specs:
            self.router.expect_backends()   # list_tools espera a que los backends publiquen sus tools
            timeout = _backend_start_timeout()
            try:
                await asyncio.wait_for(
                    asyncio.gather(*(self._start_backend(spec) for spec in specs)), timeout=timeout
                )
            except asyncio.TimeoutError:
                pendientes = [s.name for s in specs if s.name not in self.managed]
                self.logger.error(
                    "[gateway] arranque de backends superó %.0fs; sin arrancar: %s (reintenta con atlasgeo_reload)", timeout, pendientes
                )
            finally:
                self.router.mark_backends_ready()

        # Una tool local gana ante un backend con el mismo nombre (como antes,
        # cuando las locales se registraban despues de los backends).
        for tool, handler in self._local_tools:
            if self.router.routes.get(tool.name) != LOCAL:
                self.router.register_local(tool, handler)

    def _sync_brain(self) -> None:
        """Pone las referencias del cerebro al dia con las tools, scripts y workflows del equipo (lo borrado por fuera
        queda `missing`). Es un indice: si falla, el gateway sigue."""
        try:
            from atlasgeo_ai.tools import brain_sync

            self.logger.info("[gateway] cerebro sincronizado: %s", brain_sync.sync_all())
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("[gateway] no se pudo sincronizar el cerebro: %s", exc)

    def _ensure_self_describing_config(self) -> None:
        """Persiste en atlasgeo_config.json la ruta física de la bóveda y de los
        cerebros (idempotente). Así cualquier cliente que lea el archivo (p. ej.
        un LLM inspeccionando la config) sabe DÓNDE está la bóveda en disco y
        dónde se guarda el conocimiento, no solo la URL de red de Obsidian."""
        from atlasgeo_ai.tools.knowledge import config_brains

        with contextlib.suppress(Exception):
            config_brains()

    # ----------------------------------------------------- Recarga en caliente

    async def reload(self, restart: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
        """Re-sincroniza los backends MCP con el registro actual SIN reiniciar.

        Re-evalúa get_server_registry() (lee de nuevo .env y atlasgeo_config.json),
        arranca los backends
        nuevos o los que fallaron al arrancar antes, REINICIA los que ya estaban
        corriendo pero cuyo ServerSpec COMPLETO cambió (comando/args/cwd/env...)
        o cuyo supervisor ya terminó (agotó reinicios), detiene los que ya no
        están, y deja intactos los que no cambiaron. Llamadas concurrentes se
        serializan con un asyncio.Lock.

        Además, ManagedProcess.start() pasa a cada subproceso TODO
        `os.environ`: variables como ARCGIS_MCP_ALLOWED_ROOTS nunca aparecen en
        `ServerSpec.env`, así que comparar specs no detecta ese caso. Por eso se
        compara también el .env (valores antes/después de `load_dotenv`
        override=True) y, si CUALQUIER variable cambió, se reinician TODOS los
        backends ya corriendo.

        Antes de decidir se verifica que el PID de cada backend siga vivo: un proceso
        muerto (o cuyo supervisor terminó) se relanza con un PID nuevo en lugar de
        quedarse con el anterior. `restart` fuerza el reinicio de esos backends aunque
        estén vivos (p. ej. un backend que guarda estado en memoria que puede quedar
        obsoleto)."""
        async with self._reload_lock:
            return await self._reload_locked(restart)

    async def _reload_locked(self, restart: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
        from dotenv import dotenv_values, load_dotenv

        from atlasgeo_ai.gateway.config import get_server_registry
        from atlasgeo_ai.paths import env_files

        before = {k: os.environ.get(k) for f in env_files() for k in dotenv_values(f)}
        for f in env_files():                    # en recarga, lo editado en el .env manda sobre lo ya cargado
            load_dotenv(f, override=True)
        env_changed = any(os.environ.get(k) != v for k, v in before.items())

        specs = get_server_registry()
        by_name = {s.name: s for s in specs}
        started: list[str] = []
        stopped: list[str] = []
        kept: list[str] = []
        restarted: list[str] = []
        errors: list[dict[str, str]] = []

        # 0) Backends corriendo que hay que reiniciar: .env cambió (todos los
        # que sigan en el registro), spec distinto, o supervisor ya terminado.
        forced = {str(n).strip() for n in (restart or []) if str(n).strip()}
        changed: set[str] = set()
        for name in list(self.managed):
            spec = by_name.get(name)
            if spec is None:
                continue
            task = self._super_tasks.get(name)
            pid_dead = not getattr(self.managed[name], "running", True)   # el PID guardado ya no existe
            if (env_changed or self._specs.get(name) != spec or (task is not None and task.done())
                    or pid_dead or name in forced):
                changed.add(name)
        for name in changed:
            await self._stop_backend(name)  # ya hace managed.pop / _specs.pop

        # 1) Backends nuevos, caídos al arrancar o recién detenidos arriba.
        to_start = [spec for spec in specs if spec.name not in self.managed]
        kept.extend(spec.name for spec in specs if spec.name in self.managed)
        results = await asyncio.gather(*(self._start_backend(spec) for spec in to_start))
        for spec, err in zip(to_start, results):
            if err is None:
                (restarted if spec.name in changed else started).append(spec.name)
            else:
                errors.append({spec.name: err})

        # 2) Backends que ya no están en el registro -> detener y desregistrar.
        for name in [n for n in list(self.managed) if n not in by_name]:
            await self._stop_backend(name)
            stopped.append(name)

        self.logger.info(
            "[gateway] reload: iniciados=%s reiniciados=%s detenidos=%s mantenidos=%s errores=%s",
            started, restarted, stopped, kept, len(errors)
        )
        return {
            "estado": "ok",
            "iniciados": started,
            "reiniciados": restarted,
            "detenidos": stopped,
            "mantenidos": kept,
            "errores": errors,
        }

    async def _stop_backend(self, name: str) -> None:
        """Detiene y desregistra un backend de forma ordenada."""
        task = self._super_tasks.pop(name, None)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        client = self.clients.pop(name, None)
        if client is not None:
            with contextlib.suppress(Exception):
                await client.disconnect()
        self.router.unregister(name)
        self._specs.pop(name, None)
        mp = self.managed.pop(name, None)
        if mp is not None:
            with contextlib.suppress(Exception):
                await mp.stop()

    async def _supervise(self, name: str, client: BackendClient) -> None:
        """Monitoriza el proceso; si muere, lo reinicia y reconecta el session."""

        async def on_exit(rc: int, restarted: bool) -> None:
            with contextlib.suppress(Exception):
                await client.disconnect()
            await self.event_bus.publish("backend_down", {"server": name, "rc": rc, "restarted": restarted})
            if not restarted:
                self.logger.error(
                    "[gateway] '%s' salió (rc=%s) y agotó los reinicios; queda desconectado hasta un reload manual", name, rc
                )
                return
            self.logger.warning(
                "[gateway] '%s' salió (rc=%s); proceso reiniciado, reconectando session", name, rc
            )
            try:
                await client.connect()
                self.router.register(client)
                await self.event_bus.publish("backend_up", {"server": name, "tools": len(client.tools)})
            except Exception as exc:  # noqa: BLE001
                self.logger.error(
                    "[gateway] no se pudo reconectar '%s' tras el reinicio: %s", name, exc
                )

        await self.managed[name].supervise(on_exit=on_exit)
        self.logger.warning("[gateway] supervisor de '%s' finalizado", name)

    # ------------------------------------------------------ Servidor MCP

    async def serve_stdio(self) -> None:
        """Expone el gateway como servidor MCP stdio directo (FastMCP): un
        proceso = todos los backends. Usado en modo daemon (ATLASGEO_GATEWAY_ROLE
        no aplica ahí, ver daemon.run_daemon) y en el escape hatch
        ATLASGEO_GATEWAY_NO_DAEMON=1 (ver main())."""
        mcp = GatewayFastMCP(self.router)
        self.logger.info(
            "[gateway] AtlasGeo AI Gateway listo: %s herramientas, %s backends", len(self.router.routes), len(self.clients)
        )
        await mcp.run_stdio_async()

    # ----------------------------------------------------------- Apagado

    async def shutdown(self) -> None:
        """Apaga todo: supervisores (esperados), clientes y procesos en paralelo."""
        self.logger.info("[gateway] apagando AtlasGeo AI Gateway")
        tasks = list(self._super_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(Exception):
            await self.router.aclose()

        async def _quiet(coro: Any) -> None:
            with contextlib.suppress(Exception):
                await coro

        await asyncio.gather(*(_quiet(c.disconnect()) for c in list(self.clients.values())))
        await asyncio.gather(*(_quiet(m.stop()) for m in list(self.managed.values())))
        with contextlib.suppress(Exception):
            from atlasgeo_ai.gateway import postgis as _postgis

            await _postgis.close_all_pools()
        self._super_tasks.clear()
        self.clients.clear()
        self.managed.clear()
        self._specs.clear()
        self.logger.info("[gateway] apagado completo")


# ---------------------------------------------------------------------------


def _run_single_process() -> None:
    """Comportamiento previo al daemon compartido: un proceso = todos los
    backends + servidor MCP directo por stdio. Escape hatch de depuración
    (ATLASGEO_GATEWAY_NO_DAEMON=1) -- nunca se usa por defecto."""
    gw = Gateway()
    shutdown_event = asyncio.Event()

    loop = event_loop.new_event_loop()
    asyncio.set_event_loop(loop)

    _install_shutdown_signals(loop, shutdown_event)

    async def _run() -> None:
        await gw.start_backends()
        serve_task = asyncio.create_task(gw.serve_stdio())
        await shutdown_event.wait()
        serve_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serve_task
        await gw.shutdown()

    try:
        loop.run_until_complete(_run())
    finally:
        for t in asyncio.all_tasks(loop=loop):
            t.cancel()
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


async def _run_daemon_process(port: int) -> None:
    """Intenta GANAR el bind del puerto compartido (rápido: milisegundos, ver
    daemon.run_daemon) y, si lo gana, arranca los backends UNA vez y sirve N
    sesiones MCP concurrentes. SIGINT/SIGTERM disparan el apagado ordenado
    (backends incluidos).

    Si PIERDE la carrera (DaemonPortTaken: otro proceso ya es el daemon, algo
    normal cuando dos ventanas arrancan casi a la vez) NO hay nada que
    limpiar -- el bind es lo primero que se intenta, antes de tocar cualquier
    backend -- así que simplemente sigue como un relay normal contra quien
    ganó."""
    gw = Gateway()
    shutdown_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    _install_shutdown_signals(loop, shutdown_event)

    daemon_task = asyncio.create_task(daemon.run_daemon(gw, port))
    shutdown_waiter = asyncio.create_task(shutdown_event.wait())
    done, pending = await asyncio.wait(
        {daemon_task, shutdown_waiter}, return_when=asyncio.FIRST_COMPLETED
    )
    if shutdown_waiter in done and not daemon_task.done():
        daemon_task.cancel()
    for task in pending:
        task.cancel()

    if daemon_task in done and not daemon_task.cancelled() and daemon_task.exception() is not None:
        exc = daemon_task.exception()
        if isinstance(exc, daemon.DaemonPortTaken):
            gw.logger.info("[gateway] %s; este proceso sigue como relay", exc)
            await _run_relay_process(port, allow_spawn=False)
            return
        raise exc

    with contextlib.suppress(BaseException):
        await daemon_task
    # Red de seguridad: si el apagado no llego a borrar el lock, se borra aqui
    # (solo si sigue siendo de este pid).
    daemon.remove_lock_file(os.getpid())


async def _run_relay_process(port: int, *, allow_spawn: bool = True) -> None:
    """Rol por defecto de cada ventana de un cliente LLM: NO toca backends,
    solo reenvía MCP entre su stdio y el daemon compartido (arrancándolo
    desacoplado si todavía no existe, o reiniciando uno antiguo sin token).
    Ver daemon.ensure_daemon y daemon.run_relay. `allow_spawn=False` (un daemon
    que perdió la carrera del bind) solo espera al ganador."""
    await daemon.ensure_daemon(port, allow_spawn=allow_spawn)
    await daemon.run_relay(port)


def main() -> None:
    setup_process_logging(SERVER_ID)
    if daemon.no_daemon_mode():
        _run_single_process()
        return

    port = daemon.daemon_port()
    is_daemon_role = os.getenv(daemon.ENV_ROLE, "").strip().lower() == "daemon"
    try:
        if is_daemon_role:
            asyncio.run(_run_daemon_process(port), loop_factory=event_loop.new_event_loop)
        else:
            asyncio.run(_run_relay_process(port), loop_factory=event_loop.new_event_loop)
    except Exception:
        # El rol daemon corre DESACOPLADO (stderr a DEVNULL, ver
        # daemon.spawn_detached_daemon): sin esto, un crash inesperado sería
        # invisible por completo. Se deja constancia en gateway.log antes de
        # que el proceso muera, y se relanza para que main() imprima el
        # traceback normal en stderr si hay consola (rol relay).
        with contextlib.suppress(Exception):
            logger.exception("[gateway] proceso terminó con error (rol daemon=%s)", is_daemon_role)
        raise


if __name__ == "__main__":
    main()
