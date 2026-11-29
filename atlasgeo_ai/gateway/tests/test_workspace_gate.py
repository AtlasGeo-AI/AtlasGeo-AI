# ==============================================================================
# SCRIPT_ID: gateway_workspace_gate_tests
# DESCRIPTION: Sin workspace elegido la sesion del daemon solo puede elegir/crear uno;
#   despues el resto de herramientas funcionan. Fuera de una sesion no hay compuerta.
# INPUTS: {}
# OUTPUTS: {"asserts": "bloqueo, seleccion, ATLASGEO_WORKSPACE del handshake, desactivacion"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging

import pytest
from mcp.types import Tool

from atlasgeo_ai.gateway import session, workspace, workspace_gate
from atlasgeo_ai.gateway.router import Router


@pytest.fixture(autouse=True)
def _workspaces(monkeypatch):
    monkeypatch.setattr(workspace, "list_workspaces", lambda: {"Rio_Santa": {"path": "D:/p"}, "Lima": {"path": "D:/l"}})
    monkeypatch.delenv("ATLASGEO_REQUIRE_WORKSPACE", raising=False)


def _router() -> Router:
    r = Router(logging.getLogger("t"))

    async def ok(args):
        return {"isError": False, "content": [{"type": "text", "text": "ok"}]}

    for name in ("spatial_db_list", "workspace_list"):
        r.register_local(Tool(name=name, description=name, inputSchema={"type": "object"}), ok)
    return r


def _call(r, name):
    return asyncio.run(r.call_tool(name, {}))


def test_sesion_sin_workspace_rechaza_y_lista_los_existentes():
    r = _router()
    with session.bind(session.SessionInfo("s1")):
        res = _call(r, "spatial_db_list")
    assert res["isError"] and "WORKSPACE REQUERIDO" in res["content"][0]["text"]
    assert "/Lima" in res["content"][0]["text"]


def test_elegir_y_crear_siempre_estan_permitidos():
    r = _router()
    with session.bind(session.SessionInfo("s1")):
        assert not _call(r, "workspace_list")["isError"]


def test_select_acepta_barras_y_desbloquea_solo_esa_sesion():
    r = _router()
    a, b = session.SessionInfo("a"), session.SessionInfo("b")
    with session.bind(a):
        assert workspace_gate.select("//rio_santa")["workspace"] == "Rio_Santa"
        assert not _call(r, "spatial_db_list")["isError"]
    with session.bind(b):
        assert _call(r, "spatial_db_list")["isError"]


def test_select_de_un_workspace_inexistente_no_desbloquea():
    with session.bind(session.SessionInfo("s")):
        assert workspace_gate.select("/nada")["estado"] == "no_registrado"
        assert workspace_gate.block_message("spatial_db_list")


def test_atlasgeo_workspace_del_handshake_ya_cuenta_como_elegido():
    with session.bind(session.SessionInfo("s", "Lima")):
        assert workspace_gate.block_message("spatial_db_list") is None


def test_fuera_del_daemon_y_desactivada_no_hay_compuerta(monkeypatch):
    assert workspace_gate.block_message("spatial_db_list") is None
    monkeypatch.setenv("ATLASGEO_REQUIRE_WORKSPACE", "0")
    with session.bind(session.SessionInfo("s")):
        assert workspace_gate.block_message("spatial_db_list") is None


def test_consultar_el_cerebro_no_exige_workspace():
    with session.bind(session.SessionInfo("s")):
        for tool in ("search_memory", "read_memory", "buscar_en_cerebro", "find_tool_for_task", "list_generated_scripts"):
            assert workspace_gate.block_message(tool) is None
        assert workspace_gate.block_message("run_qgis_code")
