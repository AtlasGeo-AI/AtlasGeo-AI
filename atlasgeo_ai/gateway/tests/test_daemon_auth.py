# ==============================================================================
# SCRIPT_ID: gateway_daemon_auth_tests
# DESCRIPTION: Seguridad del daemon compartido: handshake con token (correcto,
#   incorrecto, ausente), `stop` sin token rechazado, primera linea con timeout,
#   lock file con token/pid vivo, foco de workspace POR SESION y Check-First por
#   sesion. No arranca backends reales.
# INPUTS: {}
# OUTPUTS: {"asserts": "autenticacion y aislamiento por sesion de daemon.py"}
# DEPENDENCIES: [pytest, asyncio, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import check_first, daemon, session, workspace  # noqa: E402
from atlasgeo_ai.gateway.transport import handshake, stream_pair_from_asyncio  # noqa: E402


class _FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []
        self.check_first = check_first.CheckFirst()

    def health(self) -> dict:
        return {"backends": [], "tool_count": 0}

    def list_tools(self) -> list:
        return []

    async def call_tool(self, name: str, arguments: dict) -> dict:
        sess = session.current()
        self.calls.append((sess.id if sess else None, workspace.focus_workspace()))
        return {}


class _FakeGateway:
    def __init__(self) -> None:
        self.router = _FakeRouter()
        self.logger = logging.getLogger("test_daemon_auth")
        self.shutdown_calls = 0

    async def start_backends(self) -> None:
        pass

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


async def _free_port() -> int:
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    return port


async def _start_daemon(gw: _FakeGateway) -> tuple[int, str, asyncio.Task]:
    port = await _free_port()
    task = asyncio.create_task(daemon.run_daemon(gw, port))
    deadline = asyncio.get_running_loop().time() + 5
    while asyncio.get_running_loop().time() < deadline:
        lock = daemon.read_lock_file()
        if lock and lock.get("token") and lock.get("port") == port:
            return port, lock["token"], task
        await asyncio.sleep(0.02)
    raise AssertionError("el daemon no escribio su lock")


async def _stop_daemon(task: asyncio.Task) -> None:
    task.cancel()
    await task


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))


def test_lock_con_pid_muerto_es_obsoleto_y_env_tolerante(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    daemon.write_lock_file(pid=proc.pid, port=8791, token="abc")
    assert daemon.read_lock_file() is None                       # el pid ya no vive
    assert daemon.read_lock_file(validate_pid=False)["token"] == "abc"
    assert daemon.daemon_token() == ""

    monkeypatch.setenv(daemon.ENV_PORT, "no-es-un-numero")
    assert daemon.daemon_port() == daemon.DEFAULT_PORT
    monkeypatch.setenv(daemon.ENV_IDLE_TIMEOUT, "xx")
    assert daemon.idle_timeout_s() == daemon.DEFAULT_IDLE_TIMEOUT_S


def test_handshake_token_correcto_incorrecto_y_ausente() -> None:
    async def _run() -> None:
        gw = _FakeGateway()
        port, _token, task = await _start_daemon(gw)
        try:
            ok = await daemon.send_control_command(port, {"cmd": "status"})   # token del lock
            assert ok and ok["ok"] and ok["auth"]
            assert await daemon.probe_daemon(port) is True

            # Con otro token el cliente no puede verificar al daemon (desafio-respuesta) y ni siquiera le manda nada.
            assert await daemon.send_control_command(port, {"cmd": "status"}, token="otro") is None
            assert await daemon.send_control_command(port, {"cmd": "status"}, token="") is None
            assert await daemon.probe_daemon(port, token="otro") is False

            # Un cliente que habla directo (sin desafio) con un token falso sigue siendo rechazado por el daemon.
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b'{"cmd": "status", "token": "otro"}\n')
            await writer.drain()
            assert b'"ok": false' in (await reader.readline()).lower()
            writer.close()
        finally:
            await _stop_daemon(task)

    asyncio.run(_run())


def test_stop_sin_token_es_rechazado_y_con_token_apaga() -> None:
    async def _run() -> None:
        gw = _FakeGateway()
        port, token, task = await _start_daemon(gw)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b'{"cmd": "stop", "token": ""}\n')
        await writer.drain()
        assert b'"ok": false' in (await reader.readline()).lower()
        writer.close()
        await asyncio.sleep(0.1)
        assert not task.done(), "stop sin token NO debe apagar el daemon"

        accepted = await daemon.send_control_command(port, {"cmd": "stop"}, token=token)
        assert accepted and accepted["ok"] and accepted["stopping"]
        await asyncio.wait_for(task, timeout=5)
        assert gw.shutdown_calls == 1
        assert daemon.read_lock_file(validate_pid=False) is None

    asyncio.run(_run())


def test_primera_linea_sin_handshake_o_muda_se_cierra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(daemon, "_HANDSHAKE_TIMEOUT_S", 0.3)

    async def _run() -> None:
        gw = _FakeGateway()
        port, _token, task = await _start_daemon(gw)
        try:
            # JSON-RPC directo (relay viejo / proceso ajeno): rechazado y cerrado.
            r, w = await asyncio.open_connection("127.0.0.1", port)
            w.write(b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n')
            await w.drain()
            first = await asyncio.wait_for(r.readline(), timeout=2)
            assert b'"ok": false' in first
            assert await asyncio.wait_for(r.read(), timeout=2) == b""
            w.close()

            # Conexion muda: el timeout de la 1a linea la cierra.
            r2, w2 = await asyncio.open_connection("127.0.0.1", port)
            assert await asyncio.wait_for(r2.read(), timeout=3) == b""
            w2.close()
        finally:
            await _stop_daemon(task)

    asyncio.run(_run())


def test_foco_de_workspace_y_check_first_son_por_sesion() -> None:
    """Dos ventanas con distinto ATLASGEO_WORKSPACE en el mismo daemon: cada
    sesion ve SU foco (no el de la primera) y sesiones distintas."""
    from mcp import ClientSession

    async def _call_from(port: int, token: str, ws: str) -> None:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        resp = await handshake(reader, writer, token, workspace=ws)
        assert resp and resp["ok"]
        async with stream_pair_from_asyncio(reader, writer) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as client:
                await client.initialize()
                await client.call_tool("cualquiera", {})

    async def _run() -> None:
        gw = _FakeGateway()
        port, token, task = await _start_daemon(gw)
        try:
            await asyncio.wait_for(_call_from(port, token, "proyecto_a"), timeout=15)
            await asyncio.wait_for(_call_from(port, token, "proyecto_b"), timeout=15)
            assert [focus for _sid, focus in gw.router.calls] == ["proyecto_a", "proyecto_b"]
            sessions = {sid for sid, _focus in gw.router.calls}
            assert len(sessions) == 2 and None not in sessions
        finally:
            await _stop_daemon(task)

    asyncio.run(_run())


# ----------------------------------------------- Unidad: session / check_first


def test_check_first_es_por_sesion() -> None:
    cf = check_first.CheckFirst()
    with session.bind(session.SessionInfo("a")):
        cf.note("find_tool_for_task")
        assert cf.block_message("run_qgis_code") is None
    with session.bind(session.SessionInfo("b")):
        assert cf.block_message("run_qgis_code") is not None     # la ventana de "a" no vale
    cf.forget("a")
    with session.bind(session.SessionInfo("a")):
        assert cf.block_message("run_qgis_code") is not None


def test_focus_workspace_prioriza_sesion_sobre_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLASGEO_WORKSPACE", "del_env")
    monkeypatch.setattr(workspace, "active_workspaces", lambda: ["activo"])
    assert workspace.focus_workspace() == "del_env"             # sin sesion: el env del proceso
    assert workspace.focus_is_isolated() is True
    with session.bind(session.SessionInfo("s", "de_sesion")):
        assert workspace.focus_workspace() == "de_sesion"
    with session.bind(session.SessionInfo("s", "")):             # sesion sin foco: no hereda el env
        assert workspace.focus_workspace() == "activo"
        assert workspace.focus_is_isolated() is False


def test_un_impostor_en_el_puerto_no_recibe_el_token() -> None:
    """Si otro proceso ocupa el puerto del daemon y contesta como si lo fuera, el cliente no le manda el token."""
    import json

    async def _run() -> None:
        recibido: list[bytes] = []

        async def impostor(reader, writer):
            while line := await reader.readline():
                recibido.append(line)
                writer.write(b'{"ok": true, "auth": true, "proof": "falsa"}\n')
                await writer.drain()
            writer.close()

        server = await asyncio.start_server(impostor, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            assert await daemon.send_control_command(port, {"cmd": "status"}, token="secreto") is None
        assert recibido and all("secreto" not in json.loads(r).get("token", "") for r in recibido)

    asyncio.run(_run())
