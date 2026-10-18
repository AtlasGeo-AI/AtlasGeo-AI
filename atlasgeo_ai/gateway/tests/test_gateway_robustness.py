# ==============================================================================
# SCRIPT_ID: gateway_robustness_tests
# DESCRIPTION: Auditoria de robustez del gateway: settings con nan/inf, cortes
#   abruptos y lineas gigantes en el transporte, handshake sobredimensionado en
#   el daemon, telemetria que falla en el router y timeout None en el cliente.
# INPUTS: {}
# OUTPUTS: {"asserts": "ningun caso tumba el proceso ni deja llamadas colgadas"}
# DEPENDENCIES: [pytest, asyncio]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import daemon, settings  # noqa: E402
from atlasgeo_ai.gateway.router import Router  # noqa: E402
from atlasgeo_ai.gateway.transport import stream_pair_from_asyncio  # noqa: E402


# ------------------------------------------------------------------ settings


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "abc", "-1"])
def test_get_float_valores_raros_caen_al_default(monkeypatch, raw):
    monkeypatch.setenv("ATLASGEO_BACKEND_RESTART_BACKOFF_S", raw)
    assert settings.get_float("ATLASGEO_BACKEND_RESTART_BACKOFF_S") == 1.0


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e999"])
def test_get_int_no_lanza_con_nan_inf(monkeypatch, raw):
    monkeypatch.setenv("ATLASGEO_CIRCUIT_THRESHOLD", raw)
    assert settings.get_int("ATLASGEO_CIRCUIT_THRESHOLD") == 5


def test_call_timeout_nan_e_inf(monkeypatch):
    monkeypatch.setenv("ATLASGEO_QGIS_CALL_TIMEOUT_S", "nan")
    monkeypatch.delenv("ATLASGEO_BACKEND_CALL_TIMEOUT_S", raising=False)
    assert settings.call_timeout_for("qgis") == 3600.0
    monkeypatch.setenv("ATLASGEO_QGIS_CALL_TIMEOUT_S", "inf")
    assert settings.call_timeout_for("qgis") is None


# ----------------------------------------------------------------- transporte


class _BadReader:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def readline(self) -> bytes:
        raise self._exc


class _NullWriter:
    def write(self, data: bytes) -> None:
        pass

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    "exc", [ConnectionResetError("rst"), ValueError("Separator is found, but chunk is longer than limit")]
)
def test_sock_reader_corte_abrupto_es_eof_no_excepcion(exc):
    async def run() -> int:
        async with stream_pair_from_asyncio(_BadReader(exc), _NullWriter()) as (rs, _ws):
            n = 0
            async for _ in rs:
                n += 1
            return n

    assert asyncio.run(asyncio.wait_for(run(), 5)) == 0


def test_linea_gigante_no_tumba_la_conexion_del_daemon():
    """Un peer que manda una linea > STREAM_LIMIT debe cerrarse limpio."""

    async def run() -> None:
        async def handler(reader, writer):
            async with stream_pair_from_asyncio(reader, writer) as (rs, _ws):
                async for _ in rs:
                    pass
            writer.close()

        server = await asyncio.start_server(handler, "127.0.0.1", 0, limit=1024)
        port = server.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(b"x" * 100_000 + b"\n")
        await w.drain()
        assert await asyncio.wait_for(r.read(), 5) == b""
        w.close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


# --------------------------------------------------------------------- daemon


def test_handshake_sobredimensionado_cierra_sin_traceback(monkeypatch):
    class _GW:
        logger = logging.getLogger("t")

    async def run() -> bytes:
        state = daemon._DaemonState()
        server = await asyncio.start_server(
            lambda r, w: daemon._handle_connection(r, w, None, state, _GW()), "127.0.0.1", 0, limit=1024
        )
        port = server.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(b"y" * 50_000 + b"\n")
        await w.drain()
        data = await asyncio.wait_for(r.read(), 5)
        w.close()
        server.close()
        await server.wait_closed()
        return data

    assert asyncio.run(run()) == b""


# --------------------------------------------------------------------- router


class _BoomBus:
    async def publish(self, *_a, **_k) -> None:
        raise OSError("disco lleno")


def test_router_telemetria_que_falla_no_rompe_la_llamada():
    from mcp.types import Tool

    router = Router(logging.getLogger("t"), event_bus=_BoomBus())

    async def handler(args):
        return {"content": [{"type": "text", "text": "ok"}]}

    router.register_local(Tool(name="mi_tool_local", description="x", inputSchema={"type": "object"}), handler)
    out = asyncio.run(router.call_tool("mi_tool_local", {"a": 1}))
    assert out["content"][0]["text"] == "ok"
