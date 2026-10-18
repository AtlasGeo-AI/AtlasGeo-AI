# ==============================================================================
# SCRIPT_ID: webui_static_audit_tests
# DESCRIPTION: Inspeccion estatica del front: el token de sesion se envia en las
#   peticiones que cambian estado, localStorage no revienta la UI y las vistas
#   asincronas no dejan timers vivos al cambiar de pestana.
# INPUTS: {}
# OUTPUTS: {"asserts": "patrones de seguridad/robustez presentes en static/js"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path

JS = Path(__file__).resolve().parent.parent / "static" / "js"


def _src(name: str) -> str:
    return (JS / name).read_text(encoding="utf-8")


def test_fetch_envia_token_de_sesion():
    s = _src("app.js")
    assert "meta[name=\"atlasgeo-token\"]" in s
    assert "X-AtlasGeo-Token" in s and "window.fetch = function" in s


def test_local_storage_de_app_va_protegido():
    s = _src("app.js")
    # fuera de los helpers lsGet/lsSet no debe haber accesos directos
    cuerpo = re.sub(r"function ls(Get|Set)\(.*\n", "", s)
    assert "localStorage." not in cuerpo


def test_cerebro_invalida_arranques_asincronos_viejos():
    s = _src("brain2d.js")
    assert "brainTok" in s and "tok !== brainTok" in s


def test_vista_descarta_respuestas_viejas():
    s = _src("app.js")
    assert "seq !== _viewSeq" in s


def test_sin_selector_interpolado_en_edicion():
    s = _src("app.js")
    assert "querySelector('option[value=" not in s
