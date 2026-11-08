# ==============================================================================
# SCRIPT_ID: qgis_outguard_tests
# DESCRIPTION: Guarda de rutas de salida: solo se escribe dentro de los workspaces, con un error uniforme.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest
from qgis_testkit import Q

def test_sin_workspace_ni_raices_no_se_escribe_nada(monkeypatch, tmp_path):
    monkeypatch.setattr(Q.outguard, "allowed_roots", lambda: [])
    with pytest.raises(Q.outguard.PathAccessError, match="ningun workspace"):
        Q.outguard.confine(str(tmp_path / "x.tif"))


def test_salidas_fuera_de_los_workspaces_se_rechazan_con_un_error_uniforme(monkeypatch, tmp_path):
    monkeypatch.setenv(Q.outguard.ENV_ALLOWED_ROOTS, str(tmp_path))
    ok, rejected = Q.outguard.confined_output(str(tmp_path / "out" / "a.png"))
    assert rejected is None and ok.endswith("a.png")
    _, rejected = Q.outguard.confined_output(str(tmp_path.parent / "fuera.png"))
    assert "Ruta de salida rechazada" in rejected["error"]
