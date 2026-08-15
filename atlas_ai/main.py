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
import signal

from pathlib import Path

from atlas_ai.gateway.client import BackendClient
from atlas_ai.gateway.config import get_server_registry
from atlas_ai.gateway.local_tools import build_local_tools
from atlas_ai.gateway.process import ManagedProcess
from atlas_ai.gateway.router import Router
from atlas_ai.executor.sandbox import Sandbox
from atlas_ai.gateway.server import GatewayFastMCP
from atlas_ai.gateway.vault import VaultManager
from atlas_ai.builtin_mcps import get_logger

logger = get_logger("atlas.supervisor", server_name="gateway")


class Gateway:
    """Orquestador: ciclos de vida de proceso + cliente + enrutador + servidor."""

    def __init__(self) -> None:
        self.logger = logger
        self.router = Router(logger)
        self.sandbox = Sandbox(logger=logger)
        self.vault = VaultManager(logger=logger)
        self.managed: dict[str, ManagedProcess] = {}
        self.clients: dict[str, BackendClient] = {}
        self._super_tasks: dict[str, asyncio.Task] = {}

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

        self.vault.ensure_structure()
        self._ensure_self_describing_config()
        for tool, handler in build_local_tools(self.router, self.sandbox, self.vault, self.logger, reload=self.reload):
            self.router.register_local(tool, handler)

    def _ensure_self_describing_config(self) -> None:
        """Persiste en atlas_config.json la ruta física de la bóveda y de los
        cerebros (idempotente). Así cualquier cliente que lea el archivo (p. ej.
        un LLM inspeccionando la config) sabe DÓNDE está la bóveda en disco y
        dónde se guarda el conocimiento, no solo la URL de red de Obsidian."""
        from atlas_ai.gateway.config import OBSIDIAN_VAULT_PATH
        from atlas_ai.tools.config_store import AtlasConfig
        from atlas_ai.tools.knowledge import config_brains

        with contextlib.suppress(Exception):
            cfg = AtlasConfig()
            data = cfg.load()
            obs = data.setdefault("obsidian", {})
            if not obs.get("vault_path"):
                obs["vault_path"] = str(Path(OBSIDIAN_VAULT_PATH))
                cfg.save(data)
            config_brains()

    # ----------------------------------------------------- Recarga en caliente

    async def reload(self) -> dict[str, Any]:
        """Re-sincroniza los backends MCP con el registro actual SIN reiniciar.

        Re-evalúa get_server_registry() (lee de nuevo .env y atlas_config.json,
        incluidos los MCPs dinámicos de ~/.atlasai/mcps/), arranca los backends
        nuevos, detiene los que ya no están y mantiene los que no cambiaron.
        Las tools de config (BDs espaciales, PostGIS, workspaces, skills) ya se
        releen en cada llamada, así que esto cubre el único hueco que exigía
        reiniciar el proceso.
        """
        from atlas_ai.gateway.config import get_server_registry

        specs = get_server_registry()
        by_name = {s.name: s for s in specs}
        started: list[str] = []
        stopped: list[str] = []
        kept: list[str] = []
        errors: list[dict[str, str]] = []

        # 1) Backends nuevos (registro sí, gateway no) -> arrancar y conectar.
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
                started.append(spec.name)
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
            f"[gateway] reload: iniciados={started} detenidos={stopped} "
            f"mantenidos={kept} errores={len(errors)}"
        )
        return {
            "estado": "ok",
            "iniciados": started,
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

        async def on_exit(rc: int) -> None:
            self.logger.warning(
                f"[gateway] '{name}' salió (rc={rc}); reconectando session"
            )
            with contextlib.suppress(Exception):
                await client.disconnect()
            with contextlib.suppress(Exception):
                await client.connect()
                self.router.register(client)

        await self.managed[name].supervise(on_exit=on_exit)
        self.logger.warning(f"[gateway] supervisor de '{name}' finalizado")

    # ------------------------------------------------------ Servidor MCP

    async def serve(self) -> None:
        """Expone el gateway como servidor MCP stdio (FastMCP)."""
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


def main() -> None:
    gw = Gateway()
    shutdown_event = asyncio.Event()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

    async def _run() -> None:
        await gw.start_backends()
        serve_task = asyncio.create_task(gw.serve())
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


if __name__ == "__main__":
    main()
