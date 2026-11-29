# ==============================================================================
# SCRIPT_ID: qgis_script_persistence_tests
# DESCRIPTION: Guardado de scripts reutilizables: solo lo sustancial y no repetido, id estable y sin guardar fallidos o internos.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest
from qgis_testkit import LARGO, Q, aislar_cerebro, run

# ---- scripts persistidos y comandos internos del gateway -------------------------------------------------------
def test_scripts_distintos_con_mismo_reason_no_se_versionan_como_uno(fake, strict, monkeypatch):
    aislar_cerebro(monkeypatch)
    c = fake(*({"status": "success", "result": {"n": 1}} for _ in range(2)))
    reason = "calculo sintetico largo que ninguna herramienta curada cubre"
    otro = LARGO.replace("* 2", "* 3")
    a = run(Q.server.run_qgis_code(LARGO, reason=reason))
    b = run(Q.server.run_qgis_code(otro, reason=reason))
    assert a["script"]["saved"] is True and b["script"]["saved"] is True
    assert a["script"]["script_id"] != b["script"]["script_id"]
    assert len(list((strict / "qgis").glob("*.py"))) == 2
    assert not list((strict / "qgis").glob("_versions/*"))
    assert c.sent[0][0] == "run_qgis_code"


def test_script_name_explicito_define_el_id(fake, strict, monkeypatch):
    aislar_cerebro(monkeypatch)
    fake({"status": "success", "result": {"n": 1}})
    out = run(Q.server.run_qgis_code(LARGO, reason="calculo sintetico largo que ninguna herramienta cubre", script_name="Mi Calculo NDVI"))
    assert out["script"]["script_id"] == "qgis_mi_calculo_ndvi"


def test_reason_gateway_no_persiste(fake, strict, monkeypatch):
    registered = aislar_cerebro(monkeypatch)
    fake({"status": "success", "result": {"n": 1}})
    out = run(Q.server.run_qgis_code(LARGO, reason="gateway: validate_script"))
    assert "script" not in out and not (strict / "qgis").exists() and registered == []


def test_run_qgis_code_solo_guarda_lo_sustancial_y_no_repetido(fake, strict, monkeypatch):
    registered = aislar_cerebro(monkeypatch)
    c = fake(*({"status": "success", "result": {"n": 48}} for _ in range(3)))
    reason = "calculo sintetico largo que ninguna herramienta curada cubre"

    corto = run(Q.server.run_qgis_code("a = 1" + chr(10) + "_result = {'a': a}", reason=reason))       # < 20 lineas: no se guarda
    assert "script" not in corto and not (strict / "qgis").exists()

    out = run(Q.server.run_qgis_code(LARGO, reason=reason))
    assert out["script"]["saved"] is True and c.sent[-1][0] == "run_qgis_code"
    saved = list((strict / "qgis").glob("*.py"))
    assert len(saved) == 1 and "# SCRIPT_ID:" in saved[0].read_text(encoding="utf-8")
    assert registered == [out["script"]["script_id"]]                                # quedo en el cerebro

    otra = run(Q.server.run_qgis_code(LARGO, reason="otro motivo distinto para el mismo codigo"))   # mismo codigo
    assert otra["script"]["saved"] is False       # mismo codigo => mismo id: no se reescribe ni se versiona
    assert otra["script"].get("script_id") == out["script"]["script_id"]
    assert len(list((strict / "qgis").glob("*.py"))) == 1


def test_run_qgis_code_fallido_no_se_guarda(fake, strict, monkeypatch):
    aislar_cerebro(monkeypatch)
    fake({"status": "success", "result": {"error": "Error de ejecucion: NameError"}})
    with pytest.raises(RuntimeError, match="NameError"):
        run(Q.server.run_qgis_code(LARGO, reason="calculo sintetico largo que ninguna herramienta cubre"))
    assert not (strict / "qgis").exists()
