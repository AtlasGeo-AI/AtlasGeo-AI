# ==============================================================================
# SCRIPT_ID: router_gee_workspace_tests
# DESCRIPTION: El gateway pasa el workspace de la SESION a las tools GEE que dependen de el (area/asset activos y
#   carpeta de salida), para que cada workspace maneje lo suyo y no se mezclen.
# INPUTS: {}
# OUTPUTS: {"asserts": "workspace inyectado solo donde corresponde y sin pisar el que indique el LLM"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.gateway import router, workspace


def test_inyecta_el_workspace_de_la_sesion(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Prueba2")
    out = router._with_session_workspace("gee", "gee_export", {"source": "USGS/SRTMGL1_003"})
    assert out == {"source": "USGS/SRTMGL1_003", "workspace": "Prueba2"}
    assert router._with_session_workspace("gee", "gee_status", None) == {"workspace": "Prueba2"}


def test_no_pisa_el_indicado_ni_toca_otras_tools(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Prueba2")
    dado = {"workspace": "Prueba1"}
    assert router._with_session_workspace("gee", "gee_export", dado)["workspace"] == "Prueba1"
    assert router._with_session_workspace("gee", "gee_search", {"a": 1}) == {"a": 1}
    assert router._with_session_workspace("qgis", "gee_export", {"a": 1}) == {"a": 1}


def test_sin_foco_no_inventa_workspace(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "")
    assert router._with_session_workspace("gee", "gee_status", {}) == {}


def test_download_export_recibe_el_workspace_de_la_sesion(monkeypatch):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Prueba2")
    out = router._with_session_workspace("gee", "gee_download_export", {"task_id": "T"})
    assert out == {"task_id": "T", "workspace": "Prueba2"}
