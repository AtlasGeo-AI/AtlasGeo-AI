# ==============================================================================
# SCRIPT_ID: qgis_confirmation_tests
# DESCRIPTION: Acciones destructivas: sin elicitation falla cerrado y exige confirm=True explicito.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest  # noqa: F401
from qgis_testkit import Q, run

def test_remove_layer_cancelado_no_envia_nada(fake, monkeypatch):
    c = fake()

    async def no(ctx, msg, confirm=False):
        return False

    monkeypatch.setattr(Q.confirmation, "confirm_destructive", no)
    out = run(Q.server.remove_layer(None, "capa_1"))
    assert out["status"] == "cancelled" and c.sent == []


def test_remove_layer_confirmado_se_envia(fake, monkeypatch):
    c = fake({"status": "success", "result": {"removed": "capa_1"}})

    async def si(ctx, msg, confirm=False):
        return True

    monkeypatch.setattr(Q.confirmation, "confirm_destructive", si)
    assert run(Q.server.remove_layer(None, "capa_1")) == {"removed": "capa_1"}
    assert c.sent[0][0] == "remove_layer"


def test_delete_file_exige_confirmacion(fake, monkeypatch, ws):
    c = fake()

    async def no(ctx, msg, confirm=False):
        return False

    monkeypatch.setattr(Q.confirmation, "confirm_destructive", no)
    assert run(Q.server.delete_file(None, str(ws / "x.tif")))["status"] == "cancelled"
    assert c.sent == []


def test_delete_file_fuera_del_workspace_rechazado(fake, ws, tmp_path):
    c = fake({"status": "success", "result": {"status": "success"}})
    out = run(Q.server.delete_file(None, str(tmp_path / "fuera.qgz"), confirm=True))
    assert "error" in out and c.sent == []


def test_sin_elicitation_falla_cerrado_y_exige_confirm_explicito(fake, ws):
    """Claude Code no soporta elicitation: sin confirm=True NO se borra nada."""
    c = fake({"status": "success", "result": {"status": "success"}})
    target = str((ws / "x.qgz").resolve())
    assert run(Q.server.delete_file(None, target))["status"] == "cancelled"
    assert run(Q.server.remove_layer(None, "capa_1"))["status"] == "cancelled"
    assert c.sent == []
    assert run(Q.server.delete_file(None, target, confirm=True)) == {"status": "success"}
    assert c.sent == [("delete_file", {"path": target, "confirm": True})]


def test_con_elicitation_manda_la_respuesta_del_usuario_no_el_parametro(fake, ws):
    class Resp:
        action = "decline"
        data = None

    class Ctx:
        async def elicit(self, message, schema):
            return Resp()

    c = fake()
    assert run(Q.server.delete_file(Ctx(), str(ws / "x.qgz"), confirm=True))["status"] == "cancelled"
    assert c.sent == []
