# ==============================================================================
# SCRIPT_ID: internal_call_tests
# DESCRIPTION: Canal interno gateway -> servidores: solo vale la firma del mismo codigo con la clave del gateway;
#   "gateway:" escrito a mano no cuenta, y sin clave (gateway antiguo) se informa como legado.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools.internal_call"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.tools import internal_call as ic

CODE = "class Tool: pass\n"


def test_solo_vale_la_firma_del_mismo_codigo(monkeypatch):
    monkeypatch.setenv(ic.KEY_ENV, "clave-del-gateway")
    reason = ic.sign(CODE, "validate_script guarda una tool")
    assert ic.check(CODE, reason) == ic.SIGNED
    assert ic.check(CODE + " ", reason) == ic.BAD_SIGNATURE                    # firma de otro codigo
    assert ic.check(CODE, "gateway: lo guardo yo") == ic.BAD_SIGNATURE         # prefijo escrito a mano
    assert ic.check(CODE, "un motivo cualquiera") == ic.NOT_INTERNAL


def test_sin_clave_el_prefijo_es_legado(monkeypatch):
    monkeypatch.delenv(ic.KEY_ENV, raising=False)
    assert ic.sign(CODE, "x") == "gateway: x"
    assert ic.check(CODE, "gateway: x") == ic.LEGACY
    ic.ensure_key()
    assert ic.check(CODE, ic.sign(CODE, "x")) == ic.SIGNED
