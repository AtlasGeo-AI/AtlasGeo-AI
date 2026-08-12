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
        for tool, handler in build_local_tools(self.router, self.sandbox, self.vault, self.logger):
            self.router.register_local(tool, handler)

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
