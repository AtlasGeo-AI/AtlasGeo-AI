# ==============================================================================
# SCRIPT_ID: atlas_gateway_main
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
import os
import signal
from typing import Any


from atlas_ai.core.activity_store import ActivityStore
from atlas_ai.core.event_bus import EventBus
from atlas_ai.core.job_orchestrator import JobOrchestrator
from atlas_ai.gateway.client import BackendClient
from atlas_ai.gateway.config import get_server_registry
from atlas_ai.gateway import daemon
from atlas_ai.gateway.local_tools import build_local_tools
from atlas_ai.gateway.process import ManagedProcess
from atlas_ai.gateway.router import Router
from atlas_ai.executor.sandbox import Sandbox
from atlas_ai.gateway.server import GatewayFastMCP
from atlas_ai.brain.vault_adapter import BrainVault
from atlas_ai.builtin_mcps import get_logger

logger = get_logger("atlas.supervisor", server_name="gateway")


class Gateway:
    """Orquestador: ciclos de vida de proceso + cliente + enrutador + servidor."""

    def __init__(self) -> None:
        self.logger = logger
        self.event_bus = EventBus(logger=logger, store=ActivityStore())
        self.router = Router(logger, event_bus=self.event_bus)
        self.sandbox = Sandbox(logger=logger)
        self.vault = BrainVault(logger=logger)
        self.orchestrator = JobOrchestrator(
            self.event_bus, vault=self.vault, logger=logger, report_hook=self._auto_report
        )
        self.managed: dict[str, ManagedProcess] = {}
        self.clients: dict[str, BackendClient] = {}
        self._super_tasks: dict[str, asyncio.Task] = {}

    async def _auto_report(self, job) -> str | None:
        """Reporte profesional automático al terminar un job con productos (F3)."""
        from atlas_ai.reporting.job_report import export_job_report

        path = await export_job_report(job.to_dict())
        return str(path)

    # ---------------------------------------------------------- Arranque

    async def start_backends(self) -> None:
        """Lanza cada MCP backend, conecta el cliente y registra sus tools."""
        specs = get_server_registry()
        if not specs:
            self.logger.warning("[gateway] no hay servidores MCP registrados")

        for spec in specs:
            mp = ManagedProcess(spec, self.logger)
            await mp.start()
            self.managed[spec.name] = mp

            client = BackendClient(mp, self.logger)
            try:
                await client.connect()
            except Exception as exc:  # noqa: BLE001
                self.logger.error(f"[gateway] fallo al conectar '{spec.name}': {exc}")
                with contextlib.suppress(Exception):
                    await mp.stop()
                await self.event_bus.publish("backend_down", {"server": spec.name, "reason": str(exc)})
                continue

            self.clients[spec.name] = client
            self.router.register(client)
            self._super_tasks[spec.name] = asyncio.create_task(
                self._supervise(spec.name, client), name=f"supervise-{spec.name}"
            )
            self.logger.info(
                f"[gateway] backend '{spec.name}' listo "
                f"({len(client.tools)} herramientas)"
            )
            await self.event_bus.publish(
                "backend_up", {"server": spec.name, "tools": len(client.tools)}
            )

        self.vault.ensure_structure()
        self._ensure_self_describing_config()
        for tool, handler in build_local_tools(
            self.router, self.sandbox, self.vault, self.logger,
            reload=self.reload, orchestrator=self.orchestrator,
        ):
            self.router.register_local(tool, handler)

    def _ensure_self_describing_config(self) -> None:
        """Persiste en atlas_config.json la ruta física de la bóveda y de los
        cerebros (idempotente). Así cualquier cliente que lea el archivo (p. ej.
        un LLM inspeccionando la config) sabe DÓNDE está la bóveda en disco y
        dónde se guarda el conocimiento, no solo la URL de red de Obsidian."""
        from atlas_ai.tools.knowledge import config_brains

        with contextlib.suppress(Exception):
            config_brains()

    # ----------------------------------------------------- Recarga en caliente

    async def reload(self) -> dict[str, Any]:
        """Re-sincroniza los backends MCP con el registro actual SIN reiniciar.

        Re-evalúa get_server_registry() (lee de nuevo .env y atlas_config.json,
        incluidos los MCPs dinámicos de ~/.atlasai/mcps/), arranca los backends
        nuevos, REINICIA los que ya estaban corriendo pero cuyo ServerSpec cambió
        (comando/args/env — p. ej. una variable de entorno nueva como
        ARCGIS_MCP_ALLOWED_ROOTS o ARCPY_PYTHON_PATH), detiene los que ya no
        están, y deja intactos los que no cambiaron. Las tools de config (BDs
        espaciales, PostGIS, workspaces, skills) ya se releen en cada llamada,
        así que esto cubre el único hueco que exigía reiniciar el proceso.

        Dos bugs corregidos aquí (ambos hacían que un cambio en .env quedara
        invisible sin reiniciar el proceso del gateway por completo, pese a que
        el propósito explícito de esta tool es evitar justo eso):
        1. `atlas_ai.gateway.config` carga `.env` con `load_dotenv()` SOLO al
           importarse por primera vez (nivel de módulo) — reimportar el módulo
           no vuelve a ejecutar esa línea (Python cachea módulos en
           sys.modules). Ahora se fuerza la relectura con override=True antes
           de re-evaluar get_server_registry().
        2. `ManagedProcess.start()` pasa a cada subproceso `{**os.environ.copy(),
           **spec.env}` — TODO el entorno del gateway, no solo lo que está
           explícito en `spec.env`. Variables como ARCGIS_MCP_ALLOWED_ROOTS
           nunca aparecen en `ServerSpec.env` (solo viajan vía herencia de
           `os.environ`), así que comparar `ServerSpec` antes/después NO
           detecta este caso: los specs son idénticos aunque el valor real que
           heredaría el subproceso cambió. Por eso ahora se compara el propio
           archivo .env (valores antes/después de `load_dotenv`) y, si CUALQUIER
           variable cambió, se reinician TODOS los backends ya corriendo (no
           solo los que aparentan cambiar de spec) para garantizar que el
           subproceso nuevo herede el entorno actualizado. Es más conservador
           que intentar adivinar qué backend depende de qué variable.
        """
        from dotenv import dotenv_values, load_dotenv

        from atlas_ai.gateway.config import get_server_registry, repo_root

        env_path = repo_root() / ".env"
        before = {k: os.environ.get(k) for k in dotenv_values(env_path)}
        load_dotenv(env_path, override=True)
        env_changed = any(os.environ.get(k) != v for k, v in before.items())

        specs = get_server_registry()
        by_name = {s.name: s for s in specs}
        started: list[str] = []
        stopped: list[str] = []
        kept: list[str] = []
        restarted: list[str] = []
        errors: list[dict[str, str]] = []

        # 0) Si .env cambió, reinicia TODOS los backends ya corriendo que sigan
        # en el registro (para que hereden el entorno nuevo); si no cambió,
        # nada que hacer aquí — se preservan tal cual (comportamiento previo).
        changed: set[str] = set()
        if env_changed:
            changed = {name for name in list(self.managed) if name in by_name}
            for name in changed:
                await self._stop_backend(name)  # ya hace self.managed.pop(name, ...)

        # 1) Backends nuevos (registro sí, gateway no) o recién reiniciados arriba
        # -> arrancar y conectar con el ServerSpec actual.
        for spec in specs:
            if spec.name in self.managed:
                kept.append(spec.name)
                continue
            mp = ManagedProcess(spec, self.logger)
            try:
                await mp.start()
                client = BackendClient(mp, self.logger)
                await client.connect()
                self.managed[spec.name] = mp
                self.clients[spec.name] = client
                self.router.register(client)
                self._super_tasks[spec.name] = asyncio.create_task(
                    self._supervise(spec.name, client), name=f"supervise-{spec.name}"
                )
                (restarted if spec.name in changed else started).append(spec.name)
            except Exception as exc:  # noqa: BLE001
                errors.append({spec.name: str(exc)})
                with contextlib.suppress(Exception):
                    await mp.stop()
                self.managed.pop(spec.name, None)

        # 2) Backends que ya no están en el registro -> detener y desregistrar.
        for name in [n for n in list(self.managed) if n not in by_name]:
            await self._stop_backend(name)
            stopped.append(name)

        self.logger.info(
            f"[gateway] reload: iniciados={started} reiniciados={restarted} "
            f"detenidos={stopped} mantenidos={kept} errores={len(errors)}"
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
                    f"[gateway] '{name}' salió (rc={rc}) y agotó los reinicios; "
                    "queda desconectado hasta un reload manual"
                )
                return
            self.logger.warning(
                f"[gateway] '{name}' salió (rc={rc}); proceso reiniciado, reconectando session"
            )
            try:
                await client.connect()
                self.router.register(client)
                await self.event_bus.publish("backend_up", {"server": name, "tools": len(client.tools)})
            except Exception as exc:  # noqa: BLE001
                self.logger.error(
                    f"[gateway] no se pudo reconectar '{name}' tras el reinicio: {exc}"
                )

        await self.managed[name].supervise(on_exit=on_exit)
        self.logger.warning(f"[gateway] supervisor de '{name}' finalizado")

    # ------------------------------------------------------ Servidor MCP

    async def serve_stdio(self) -> None:
        """Expone el gateway como servidor MCP stdio directo (FastMCP): un
        proceso = todos los backends. Usado en modo daemon (ATLAS_GATEWAY_ROLE
        no aplica ahí, ver daemon.run_daemon) y en el escape hatch
        ATLAS_GATEWAY_NO_DAEMON=1 (ver main())."""
        mcp = GatewayFastMCP(self.router)
        self.logger.info(
            f"[gateway] AtlasAI Gateway listo: {len(self.router.routes)} herramientas, "
            f"{len(self.clients)} backends"
        )
        await mcp.run_stdio_async()

    # ----------------------------------------------------------- Apagado

    async def shutdown(self) -> None:
        self.logger.info("[gateway] apagando AtlasAI Gateway")
        for task in self._super_tasks.values():
            task.cancel()
        for client in self.clients.values():
            with contextlib.suppress(Exception):
                await client.disconnect()
        for mp in self.managed.values():
            with contextlib.suppress(Exception):
                await mp.stop()
        self.logger.info("[gateway] apagado completo")


# ---------------------------------------------------------------------------


def _run_single_process() -> None:
    """Comportamiento previo al daemon compartido: un proceso = todos los
    backends + servidor MCP directo por stdio. Escape hatch de depuración
    (ATLAS_GATEWAY_NO_DAEMON=1) -- nunca se usa por defecto."""
    gw = Gateway()
    shutdown_event = asyncio.Event()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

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
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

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
            gw.logger.info(f"[gateway] {exc}; este proceso sigue como relay")
            await _run_relay_process(port)
            return
        raise exc

    with contextlib.suppress(BaseException):
        await daemon_task


async def _run_relay_process(port: int) -> None:
    """Rol por defecto de cada ventana de un cliente LLM: NO toca backends,
    solo reenvía MCP entre su stdio y el daemon compartido (arrancándolo
    desacoplado si todavía no existe). Ver daemon.run_relay."""
    if not await daemon.probe_daemon(port):
        daemon.spawn_detached_daemon(port)
        if not await daemon.wait_for_daemon(port):
            raise RuntimeError(
                f"[gateway] no se pudo arrancar el daemon compartido en el puerto "
                f"{port} a tiempo; revisa ~/.atlasai/logs/gateway.log"
            )
    await daemon.run_relay(port)


def main() -> None:
    if daemon.no_daemon_mode():
        _run_single_process()
        return

    port = daemon.daemon_port()
    is_daemon_role = os.getenv(daemon.ENV_ROLE, "").strip().lower() == "daemon"
    try:
        if is_daemon_role:
            asyncio.run(_run_daemon_process(port))
        else:
            asyncio.run(_run_relay_process(port))
    except Exception:
        # El rol daemon corre DESACOPLADO (stderr a DEVNULL, ver
        # daemon.spawn_detached_daemon): sin esto, un crash inesperado sería
        # invisible por completo. Se deja constancia en gateway.log antes de
        # que el proceso muera, y se relanza para que main() imprima el
        # traceback normal en stderr si hay consola (rol relay).
        with contextlib.suppress(Exception):
            logger.exception(f"[gateway] proceso terminó con error (rol daemon={is_daemon_role})")
        raise


if __name__ == "__main__":
    main()
