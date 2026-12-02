# ==============================================================================
# SCRIPT_ID: tools_overview_tests
# DESCRIPTION: La WebUI muestra las tools del gateway como las ve el LLM: por servidor, con su forma de llamada
#   (directa / atlas_call / solo directa), parametros y protecciones de confirmacion.
# INPUTS: {}
# OUTPUTS: {"asserts": "resumen del router, comando del daemon, ruta y vista de la WebUI"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import logging

import pytest
from mcp.types import Tool

from atlasgeo_ai.gateway import daemon, lazy_catalog
from atlasgeo_ai.gateway.router import Router


def _router() -> Router:
    r = Router(logging.getLogger("t"))

    async def ok(args):
        return {"isError": False, "content": [{"type": "text", "text": "ok"}]}

    def tool(name, desc, props, required=()):
        return Tool(name=name, description=desc, inputSchema={"type": "object", "properties": props, "required": list(required)})

    r.register_local(tool("spatial_db_write", "Escribe en una BD.", {"db": {}, "sql": {}, "confirm_destructive": {}}, ["db", "sql"]), ok)
    r.register_local(tool("spatial_db_query", "Lee de una BD.\n   con saltos", {"db": {}, "sql": {}}, ["db", "sql"]), ok)
    r.register_local(tool("db_migrate", "Migra.", {"source": {}, "target": {}}, ["source", "target"]), ok)
    r.register_local(tool("atlas_call", "meta", {"name": {}}), ok)
    return r


def _by_name(overview):
    return {t["name"]: t for s in overview["servers"] for t in s["tools"]}


def test_resumen_clasifica_la_forma_de_llamada_y_marca_las_protecciones(monkeypatch):
    monkeypatch.setenv("ATLASGEO_TOOL_EXPOSURE", "lazy")
    ov = lazy_catalog.tools_overview(_router())
    t = _by_name(ov)
    assert ov["mode"] == "lazy" and ov["total"] == 4
    assert t["spatial_db_write"]["access"] == "atlas_call" and "confirm_destructive" in t["spatial_db_write"]["protection"]
    assert t["db_migrate"]["access"] == "solo_directa" and t["db_migrate"]["protection"]
    assert t["atlas_call"]["access"] == "directa" and t["spatial_db_query"]["protection"] == ""
    assert t["spatial_db_query"]["description"] == "Lee de una BD. con saltos"                      # espacios colapsados
    assert t["spatial_db_write"]["params"] == [
        {"name": "db", "required": True}, {"name": "sql", "required": True}, {"name": "confirm_destructive", "required": False}]


def test_en_modo_full_todo_es_directo_salvo_lo_peligroso(monkeypatch):
    monkeypatch.setenv("ATLASGEO_TOOL_EXPOSURE", "full")
    t = _by_name(lazy_catalog.tools_overview(_router()))
    assert t["spatial_db_write"]["access"] == "directa" and t["db_migrate"]["access"] == "solo_directa"


def test_la_descripcion_larga_se_recorta(monkeypatch):
    r = _router()
    r.register_local(Tool(name="larga", description="x" * 900, inputSchema={"type": "object"}), r._local_handlers["db_migrate"])
    d = _by_name(lazy_catalog.tools_overview(r))["larga"]["description"]
    assert len(d) <= 281 and d.endswith("…")


def test_el_daemon_responde_al_comando_tools():
    class W:
        def __init__(self):
            self.data = b""

        def write(self, b):
            self.data += b

        async def drain(self):
            return None

    class GW:
        router = _router()

    class State:
        def request_shutdown(self):
            raise AssertionError("tools no apaga el daemon")

    w = W()
    asyncio.run(daemon._handle_control({"cmd": "tools"}, w, State(), GW()))
    resp = json.loads(w.data.decode().strip().splitlines()[-1])
    assert resp["ok"] is True and resp["total"] == 4 and resp["servers"]


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    return TestClient(server.app)


def test_la_webui_pide_las_tools_al_daemon(client, monkeypatch):
    async def fake_ok(port, cmd, timeout=5.0):
        assert cmd == {"cmd": "tools"}
        return {"ok": True, "auth": True, "mode": "lazy", "total": 1, "servers": [{"server": "__local__", "description": "", "tools": []}]}

    monkeypatch.setattr(daemon, "send_control_command", fake_ok)
    body = client.get("/api/gateway/tools").json()
    assert body["online"] is True and body["total"] == 1 and "auth" not in body and "ok" not in body


def test_sin_daemon_la_webui_avisa_en_vez_de_fallar(client, monkeypatch):
    async def boom(port, cmd, timeout=5.0):
        raise ConnectionRefusedError()

    monkeypatch.setattr(daemon, "send_control_command", boom)
    body = client.get("/api/gateway/tools").json()
    assert body["online"] is False and "gateway" in body["message"].lower()
    monkeypatch.setattr(daemon, "send_control_command", lambda *a, **k: asyncio.sleep(0, result=None))
    assert client.get("/api/gateway/tools").json()["online"] is False


def test_la_pestana_herramientas_esta_registrada_y_en_el_menu(client):
    keys = [v["key"] for v in client.get("/api/views").json()]
    assert "tools" in keys
    html = client.get("/api/view/tools").json()["html"]
    assert 'id="tools-root"' in html and 'id="tools-list"' in html
    js = client.get("/static/js/app.js").text
    assert "views: ['system', 'config', 'tools', 'atlastools']" in js and "initTools" in js
    assert "atlastools" in keys and 'id="atlastools-root"' in client.get("/api/view/atlastools").json()["html"]
    assert "initAtlasTools" in js
