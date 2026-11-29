# ==============================================================================
# SCRIPT_ID: qgis_connection_tests
# DESCRIPTION: Conexion con QGIS: desempaquetado de respuestas, reintentos, timeouts y comandos no idempotentes.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest
from qgis_testkit import Q, run

def test_send_devuelve_el_resultado_desempaquetado(fake):
    c = fake({"status": "success", "result": {"layers": 3}})
    assert run(Q.connection.send("get_project_context", {})) == {"layers": 3}
    assert c.sent == [("get_project_context", {})]


def test_send_convierte_error_de_qgis_en_excepcion(fake):
    fake({"status": "error", "message": "algoritmo no existe"})
    with pytest.raises(RuntimeError, match="algoritmo no existe"):
        run(Q.connection.send("run_processing", {}))


def test_send_reintenta_ante_error_de_conexion_y_se_recupera(fake):
    c = fake(ConnectionResetError("roto"), {"status": "success", "result": {"ok": True}})
    assert run(Q.connection.send("ping")) == {"ok": True}
    assert len(c.sent) == 2


def test_send_agota_reintentos_y_propaga(fake):
    n = Q.connection._MAX_RETRIES
    fake(*[ConnectionResetError("roto")] * n)
    with pytest.raises(ConnectionResetError):
        run(Q.connection.send("ping"))


# ---- timeouts, errores de negocio y reintentos ------------------------------------------------------------
def test_error_de_negocio_en_result_se_lanza(fake):
    fake({"status": "success", "result": {"error": "Layer not found: x"}})
    with pytest.raises(RuntimeError, match="Layer not found"):
        run(Q.connection.send("remove_layer", {"layer_id": "x"}))


def test_error_de_ejecucion_incluye_traceback(fake):
    fake({"status": "success", "result": {"error": "Error de ejecucion: boom", "traceback": "Traceback...\nNameError"}})
    with pytest.raises(RuntimeError, match="NameError"):
        run(Q.connection.send("run_qgis_code", {"code": "x"}))


def test_no_idempotentes_no_se_reenvian_tras_corte(fake):
    for cmd in ("run_qgis_code", "run_processing", "save_project", "delete_file"):
        c = fake(ConnectionResetError("roto"), {"status": "success", "result": {"ok": True}})
        with pytest.raises(ConnectionResetError):
            run(Q.connection.send(cmd, {}))
        assert len(c.sent) == 1, cmd


def test_timeout_no_se_reintenta_ni_deja_conexion(fake, monkeypatch):
    c = fake(TimeoutError("lento"), {"status": "success", "result": {"ok": True}})
    invalidated = []

    async def inval(client=None):
        invalidated.append(client)

    monkeypatch.setattr(Q.connection, "invalidate_connection", inval)
    with pytest.raises(TimeoutError):
        run(Q.connection.send("ping"))
    assert len(c.sent) == 1 and invalidated == [c]


def test_timeouts_por_comando():
    assert Q.connection._timeout_for("run_processing") == Q.connection.TIMEOUT_LONG
    assert Q.connection._timeout_for("ping") == Q.connection.TIMEOUT_DEFAULT
    assert Q.connection._is_idempotent("get_project_context") and not Q.connection._is_idempotent("run_qgis_code")
