# ==============================================================================
# SCRIPT_ID: gateway_daemon_reload_tests
# DESCRIPTION: Recarga en caliente por el puerto de control (`{"cmd": "reload"}`): exige token, devuelve el
#   informe de Gateway.reload() y un fallo de la recarga NO tumba el daemon. Tambien el comando CLI
#   `atlasgeo gateway reload` y la recarga automatica.
# INPUTS: {}
# OUTPUTS: {"asserts": "control reload, CLI, auto-recarga"}
# DEPENDENCIES: [pytest, asyncio]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import daemon  # noqa: E402
from atlasgeo_ai.gateway.tests.test_daemon_auth import _FakeGateway, _start_daemon, _stop_daemon  # noqa: E402,F401
from atlasgeo_ai.views.cli import handlers  # noqa: E402
from atlasgeo_ai.views.cli.parser import build_parser  # noqa: E402

REPORT = {"estado": "ok", "iniciados": ["supabase_mcp"], "reiniciados": [], "detenidos": [],
          "mantenidos": ["qgis", "gee"], "errores": []}


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))


class _ReloadGateway(_FakeGateway):
    def __init__(self, *, fail: bool = False) -> None:
        super().__init__()
        self.fail, self.reloads = fail, 0

    async def reload(self) -> dict:
        self.reloads += 1
        if self.fail:
            raise RuntimeError("config corrupta")
        return REPORT


def test_reload_exige_token_y_devuelve_el_informe() -> None:
    async def _run() -> None:
        gw = _ReloadGateway()
        port, token, task = await _start_daemon(gw)
        try:
            assert await daemon.send_control_command(port, {"cmd": "reload"}, token="") is None   # ni lo intenta
            reader, writer = await asyncio.open_connection("127.0.0.1", port)          # directo, sin token
            writer.write(b'{"cmd": "reload", "token": ""}\n')
            await writer.drain()
            assert b'"ok": false' in (await reader.readline()).lower() and gw.reloads == 0
            writer.close()
            ok = await daemon.send_control_command(port, {"cmd": "reload"}, token=token)
            assert ok and ok["ok"] and ok["reload"]["iniciados"] == ["supabase_mcp"]
            assert gw.reloads == 1 and not task.done()
        finally:
            await _stop_daemon(task)

    asyncio.run(_run())


def test_reload_fallido_no_tumba_el_daemon() -> None:
    async def _run() -> None:
        gw = _ReloadGateway(fail=True)
        port, token, task = await _start_daemon(gw)
        try:
            r = await daemon.send_control_command(port, {"cmd": "reload"}, token=token)
            assert r and r["ok"] is False and "config corrupta" in r["error"]
            assert not task.done()
            st = await daemon.send_control_command(port, {"cmd": "status"}, token=token)
            assert st and st["ok"]
        finally:
            await _stop_daemon(task)

    asyncio.run(_run())


def test_parser_y_comando_cli_reload(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    assert build_parser().parse_args(["gateway", "reload"]).gateway_cmd == "reload"
    monkeypatch.setattr(handlers, "_request_reload", lambda timeout=180.0: {"ok": True, "reload": REPORT})
    handlers._cmd_gateway_reload(None)
    out = capsys.readouterr().out
    assert "Gateway recargado" in out and "supabase_mcp" in out and "2 sin tocar" in out


def test_reload_sin_daemon_avisa_sin_fallar(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(handlers, "_request_reload", lambda timeout=180.0: None)
    handlers._cmd_gateway_reload(None)
    assert "No hay daemon compartido vivo" in capsys.readouterr().out
    # tras una recarga automatica el aviso de "sin daemon" no debe ensuciar la salida
    assert handlers._print_reload(None, announce_missing=False) is False
    assert capsys.readouterr().out == ""


def test_mcp_list_es_de_solo_lectura_y_no_recarga(monkeypatch: pytest.MonkeyPatch) -> None:
    from atlasgeo_ai.commands import mcp_cmd

    llamadas = []
    monkeypatch.setattr(handlers, "_request_reload", lambda timeout=180.0: llamadas.append("reload") or {"ok": True})
    monkeypatch.setattr(mcp_cmd, "cmd_list", lambda a: llamadas.append("list"))
    handlers._cmd_mcp(build_parser().parse_args(["mcp", "list"]))
    assert llamadas == ["list"]

