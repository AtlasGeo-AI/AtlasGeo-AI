# ==============================================================================
# SCRIPT_ID: qgis_tools_project_tests
# DESCRIPTION: Herramientas de proyecto: guardar/exportar respetan la guarda de rutas y listado de tareas.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from qgis_testkit import Q, run

def test_save_project_y_exportes_respetan_la_guarda(monkeypatch, ws, tmp_path):
    called = []

    async def fake_send(cmd, params=None):
        called.append(cmd)
        return {"result": {"status": "ok"}, "status": "success"}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    fuera = str(tmp_path / "fuera" / "p.qgz")
    assert run(Q.server.save_project(fuera))["status"] == "error"
    assert "error" in run(Q.server.export_map_image(str(tmp_path / "fuera" / "m.png")))
    assert "error" in run(Q.server.export_qgis_layout(str(tmp_path / "fuera" / "l.pdf")))
    assert "error" in run(Q.server.export_layers_to_gpkg(str(tmp_path / "fuera" / "g.gpkg"), [{"layer_id": "a", "name": "n"}]))
    assert called == [] and not (tmp_path / "fuera").exists()
    assert run(Q.server.save_project(str(ws / "p.qgz")))["status"] == "success"          # dentro del workspace pasa


def test_list_active_tasks_vacio_devuelve_estructura(monkeypatch):
    async def fake_send(cmd, params=None):
        return []

    monkeypatch.setattr(Q.connection, "send", fake_send)
    assert run(Q.server.list_active_tasks()) == {"tasks": [], "count": 0}
