# ==============================================================================
# SCRIPT_ID: gateway_control_large_reply_tests
# DESCRIPTION: Un comando de control con una respuesta grande (p. ej. el catalogo del editor de workflows con los
#   esquemas de todas las herramientas, > 64 KiB) llega entero; antes se perdia y parecia que no habia daemon.
# INPUTS: {}
# OUTPUTS: {"asserts": "transport.send_control_command"}
# DEPENDENCIES: [pytest, asyncio]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json

from atlasgeo_ai.gateway import transport


def test_respuesta_de_control_mayor_a_64_kib():
    big = {"ok": True, "servers": [{"server": "x", "tools": ["t" * 1000] * 300}]}       # ~300 KB en una linea

    async def handle(reader, writer):
        challenge = json.loads(await reader.readline())                  # el cliente verifica al daemon primero
        writer.write((json.dumps({"ok": True, "proof": transport.daemon_proof("tk", challenge["nonce"])}) + "\n").encode())
        await reader.readline()
        writer.write((json.dumps(big) + "\n").encode())
        await writer.drain()
        writer.close()

    async def go():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            return await transport.send_control_command(port, {"cmd": "catalog"}, timeout=10, token="tk")

    res = asyncio.run(go())
    assert res is not None and len(res["servers"][0]["tools"]) == 300
