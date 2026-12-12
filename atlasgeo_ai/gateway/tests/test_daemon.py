# ==============================================================================
# SCRIPT_ID: gateway_daemon_tests
# DESCRIPTION: Tests del daemon compartido del gateway (N ventanas, un solo
#   arbol de backends): lock file, exclusividad del bind TCP (resuelve la
#   carrera daemon vs relay sin mutex adicional), framing JSON-RPC sobre
#   socket (transport.py) y el watchdog de inactividad. No arranca backends
#   reales (Gateway.start_backends/shutdown no cambian, ya sin cobertura de
#   tests directa hoy).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de gateway/daemon.py y gateway/transport.py"}
# DEPENDENCIES: [pytest, asyncio, anyio, mcp]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import daemon  # noqa: E402
from atlasgeo_ai.gateway.transport import stream_pair_from_asyncio  # noqa: E402
from mcp.shared.message import SessionMessage  # noqa: E402
from mcp.types import JSONRPCMessage  # noqa: E402


def _fake_gw() -> object:
    class _FakeGw:
        logger = logging.getLogger("test_gateway_daemon")

    return _FakeGw()


class _FakeGateway:
    """Doble de Gateway para probar run_daemon sin arrancar backends reales
    (Gateway.start_backends/shutdown no cambiaron, no hace falta recorrerlos)."""

    class _FakeRouter:
        def health(self) -> dict:
            return {"backends": [], "tool_count": 0}

        def list_tools(self) -> list:
            return []

        async def call_tool(self, name: str, arguments: dict) -> dict:
            return {}

    def __init__(self) -> None:
        self.router = self._FakeRouter()
        self.logger = logging.getLogger("test_fake_gateway")
        self.start_backends_calls = 0
        self.shutdown_calls = 0

    async def start_backends(self) -> None:
        self.start_backends_calls += 1

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


# --------------------------------------------------------------- Lock file


def test_lock_file_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))

    assert daemon.read_lock_file() is None

    daemon.write_lock_file(pid=os.getpid(), port=8791, token="tok")
    lock = daemon.read_lock_file()
    assert lock is not None
    assert lock["pid"] == os.getpid()
    assert lock["port"] == 8791
    assert lock["token"] == "tok"
    assert "started" in lock

    daemon.remove_lock_file()
    assert daemon.read_lock_file() is None


# ------------------------------------------------- run_daemon: bind antes que backends


def test_run_daemon_loser_fails_fast_without_starting_backends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regresión del bug real de 2026-09-21: run_daemon() arrancaba
    start_backends() ANTES de intentar el bind, así que con dos ventanas a la
    vez ambas arrancaban el árbol completo de backends (~90s, duplicado) y
    recién al final una de las dos perdía la carrera del puerto -- crasheando
    sin limpiar nada. Ahora el bind es lo primero: el perdedor nunca llega a
    tocar start_backends()."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))

    async def _run() -> None:
        probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = probe.sockets[0].getsockname()[1]
        probe.close()
        await probe.wait_closed()

        gw1 = _FakeGateway()
        winner_task = asyncio.create_task(daemon.run_daemon(gw1, port))
        deadline = asyncio.get_running_loop().time() + 5
        while gw1.start_backends_calls == 0 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
        assert gw1.start_backends_calls == 1, "el ganador debe arrancar backends"

        gw2 = _FakeGateway()
        with pytest.raises(daemon.DaemonPortTaken):
            await daemon.run_daemon(gw2, port)
        assert gw2.start_backends_calls == 0, "el perdedor NUNCA debe tocar start_backends()"

        winner_task.cancel()
        await winner_task  # run_daemon absorbe su propia cancelación y limpia
        assert gw1.shutdown_calls == 1

    asyncio.run(_run())


def test_stop_cierra_las_sesiones_abiertas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regresion del 2026-12-02: tras `gateway restart` el daemon viejo seguia vivo atendiendo a las ventanas ya
    conectadas (server.wait_closed() espera a que se cierren), con su codigo viejo. `stop` debe cortarlas y apagarse."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))

    async def _run() -> None:
        probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = probe.sockets[0].getsockname()[1]
        probe.close()
        await probe.wait_closed()

        gw = _FakeGateway()
        task = asyncio.create_task(daemon.run_daemon(gw, port))
        deadline = asyncio.get_running_loop().time() + 5
        while gw.start_backends_calls == 0 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
        reader, writer = await daemon._open_session(port)              # una ventana conectada

        assert (await daemon.send_control_command(port, {"cmd": "stop"}))["stopping"] is True
        await asyncio.wait_for(task, timeout=5)                         # no queda colgado esperando a la ventana
        assert gw.shutdown_calls == 1
        assert await asyncio.wait_for(reader.read(), timeout=5) == b""   # la ventana ve el corte
        writer.close()

    asyncio.run(_run())


# ------------------------------------------------------- Exclusividad del bind


def test_bind_race_resolves_to_one_winner() -> None:
    """El bind de un puerto TCP es atómico a nivel de SO: si el daemon ya
    ganó el puerto, un segundo intento de bindear ese mismo puerto falla, y
    ese es exactamente el mecanismo que usa main.py para decidir daemon vs
    relay sin necesitar un mutex/lock adicional."""

    async def _run() -> None:
        winner = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = winner.sockets[0].getsockname()[1]
        try:
            with pytest.raises(OSError):
                await asyncio.start_server(lambda r, w: None, "127.0.0.1", port)
        finally:
            winner.close()
            await winner.wait_closed()

    asyncio.run(_run())


# --------------------------------------------------------------- Transport


def test_stream_pair_from_asyncio_roundtrip() -> None:
    """Un JSONRPCMessage enviado por un lado del socket llega íntegro al
    otro lado a través de stream_pair_from_asyncio (el framing que reusan
    tanto el daemon -- por conexión aceptada -- como el relay)."""

    async def _run() -> None:
        received: list[SessionMessage] = []

        async def on_connect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            async with stream_pair_from_asyncio(reader, writer) as (read_stream, _write_stream):
                async with read_stream:
                    async for msg in read_stream:
                        received.append(msg)
                        return

        server = await asyncio.start_server(on_connect, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            client_reader, client_writer = await asyncio.open_connection("127.0.0.1", port)
            message = JSONRPCMessage.model_validate_json(
                '{"jsonrpc":"2.0","id":1,"method":"ping","params":{}}'
            )
            async with stream_pair_from_asyncio(client_reader, client_writer) as (
                _read_stream,
                write_stream,
            ):
                await write_stream.send(SessionMessage(message))

            await asyncio.sleep(0.2)  # deja correr al handler del servidor

        assert len(received) == 1
        assert received[0].message == message

    asyncio.run(_run())


def test_stream_pair_seed_line_is_processed_first() -> None:
    """seed_line (la primera línea ya leída y espiada para distinguir control
    de MCP, ver daemon._handle_connection) no se pierde: llega como el primer
    mensaje del read_stream."""

    async def _run() -> None:
        class _NullWriter:
            def write(self, _data: bytes) -> None:
                pass

            async def drain(self) -> None:
                pass

            def close(self) -> None:
                pass

        class _EmptyReader:
            async def readline(self) -> bytes:
                return b""

        seed = '{"jsonrpc":"2.0","id":7,"method":"ping","params":{}}'
        async with stream_pair_from_asyncio(_EmptyReader(), _NullWriter(), seed_line=seed) as (
            read_stream,
            _write_stream,
        ):
            async with read_stream:
                first = await read_stream.receive()
        assert first.message == JSONRPCMessage.model_validate_json(seed)

    asyncio.run(_run())


# ----------------------------------------------------------------- Watchdog


def test_idle_watchdog_shuts_down_after_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(daemon, "_WATCHDOG_POLL_S", 0.05)
    monkeypatch.setenv(daemon.ENV_IDLE_TIMEOUT, "0.1")

    async def _run() -> None:
        state = daemon._DaemonState()
        state.serve_task = asyncio.create_task(asyncio.sleep(30))

        await asyncio.wait_for(daemon._idle_watchdog(state, _fake_gw()), timeout=5)

        # request_shutdown() ya pidió la cancelación; awaitear la task es lo
        # que la hace efectiva (y confirma que efectivamente se pidió).
        with pytest.raises(asyncio.CancelledError):
            await state.serve_task

    asyncio.run(_run())


def test_idle_watchdog_no_apaga_con_recetas_en_curso(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin ventana LLM pero con una receta de la WebUI corriendo, el daemon sigue vivo."""
    from atlasgeo_ai.tools import recipe_runner

    monkeypatch.setattr(daemon, "_WATCHDOG_POLL_S", 0.05)
    monkeypatch.setenv(daemon.ENV_IDLE_TIMEOUT, "0.1")
    busy = {"n": 1}
    monkeypatch.setattr(recipe_runner, "running_jobs", lambda: busy["n"])

    async def _run() -> None:
        state = daemon._DaemonState()
        state.serve_task = asyncio.create_task(asyncio.sleep(30))
        watchdog = asyncio.create_task(daemon._idle_watchdog(state, _fake_gw()))
        await asyncio.sleep(0.4)
        assert not watchdog.done() and not state.serve_task.cancelled()
        busy["n"] = 0                                    # termino la receta: ahora si cuenta la inactividad
        await asyncio.wait_for(watchdog, timeout=5)
        with pytest.raises(asyncio.CancelledError):
            await state.serve_task

    asyncio.run(_run())


def test_idle_watchdog_does_not_fire_with_connected_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(daemon, "_WATCHDOG_POLL_S", 0.05)
    monkeypatch.setenv(daemon.ENV_IDLE_TIMEOUT, "0.1")

    async def _run() -> None:
        state = daemon._DaemonState()
        state.client_connected()  # nunca queda "idle_since" puesto
        state.serve_task = asyncio.create_task(asyncio.sleep(0.5))

        watchdog = asyncio.create_task(daemon._idle_watchdog(state, _fake_gw()))
        await asyncio.sleep(0.3)
        assert not state.serve_task.done()
        watchdog.cancel()
        with pytest.raises(asyncio.CancelledError):
            await watchdog
        state.serve_task.cancel()

    asyncio.run(_run())
