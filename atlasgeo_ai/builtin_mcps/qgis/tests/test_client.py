# ==============================================================================
# SCRIPT_ID: qgis_client_tests
# DESCRIPTION: Cliente TCP real contra un servidor falso: timeouts, peticiones concurrentes y handshake con token.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json as _json
import struct
import struct as _struct

import pytest
from qgis_testkit import Q, _fake_server, _frame, run

def test_cliente_timeout_cierra_la_conexion_y_lanza(monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    """Una respuesta tardia nunca debe leerse como la del comando siguiente."""

    async def scenario():
        async def handler(reader, writer):
            await reader.readexactly(struct.unpack(">I", await reader.readexactly(4))[0])
            await asyncio.sleep(0.5)                       # responde tarde
            writer.write(_frame({"status": "success", "result": {"late": True}}))
            await writer.drain()

        srv = await _fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        client = Q.client.QgisMCPClient(host="127.0.0.1", port=port)
        assert await client.connect()
        with pytest.raises(TimeoutError):
            await client.send_command("ping", {}, timeout=0.1)
        assert client.writer is None and client.reader is None
        with pytest.raises(ConnectionError):               # no hay socket del que leer la respuesta tardia
            await client.send_command("ping", {}, timeout=0.1)
        srv.close()

    run(scenario())


def test_cliente_serializa_peticiones_concurrentes(monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")

    async def scenario():
        async def handler(reader, writer):
            while True:
                try:
                    n = struct.unpack(">I", await reader.readexactly(4))[0]
                    import json

                    cmd = json.loads(await reader.readexactly(n))
                except asyncio.IncompleteReadError:
                    return
                await asyncio.sleep(0.05)
                writer.write(_frame({"status": "success", "result": {"echo": cmd["params"]["i"]}}))
                await writer.drain()

        srv = await _fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        client = Q.client.QgisMCPClient(host="127.0.0.1", port=port)
        assert await client.connect()
        outs = await asyncio.gather(*(client.send_command("x", {"i": i}, timeout=5) for i in range(6)))
        assert [o["result"]["echo"] for o in outs] == list(range(6))     # cada uno recibe SU respuesta
        await client.disconnect()
        srv.close()

    run(scenario())


def _handshake_scenario(monkeypatch, client_token):
    monkeypatch.setenv("QGIS_MCP_TOKEN", client_token)
    seen = []

    async def scenario():
        async def handler(reader, writer):
            n = _struct.unpack(">I", await reader.readexactly(4))[0]
            msg = _json.loads(await reader.readexactly(n))
            seen.append(msg)
            if msg.get("auth") == "secreto":
                writer.write(_frame({"status": "success", "result": {"authenticated": True}}))
                await writer.drain()
            else:
                writer.close()

        srv = await _fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        client = Q.client.QgisMCPClient(host="127.0.0.1", port=port)
        ok = await client.connect()
        await client.disconnect()
        srv.close()
        return ok

    return run(scenario()), seen


def test_cliente_envia_token_en_el_handshake(perfil, monkeypatch):
    ok, seen = _handshake_scenario(monkeypatch, "secreto")
    assert ok is True and seen == [{"auth": "secreto"}]
    ok, seen = _handshake_scenario(monkeypatch, "otro")
    assert ok is False and seen == [{"auth": "otro"}]
