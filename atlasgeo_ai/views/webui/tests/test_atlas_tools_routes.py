# ==============================================================================
# SCRIPT_ID: webui_atlas_tools_routes_tests
# DESCRIPTION: Rutas /api/atlas-tools de la WebUI: listar las tools de la caja AtlasGeo-AI por programa y grupo,
#   revisar un .py antes de importarlo (programa, clases, parametros declarados), importarlo por el daemon del
#   gateway (solo con confirmacion) y quitar una tool.
# INPUTS: {}
# OUTPUTS: {"asserts": "views.webui.routes.atlas_tools"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from atlasgeo_ai.tools import tool_import

RUSTGIS = ("class contar:\n    label = 'Contar'\n    parameters = [{'name': 'capa', 'kind': 'layer'}, "
           "{'name': 'n', 'kind': 'number', 'default': 2}]\n    def execute(self, ctx, params):\n        return ''\n")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    from atlasgeo_ai.views.webui import server

    return TestClient(server.app)


def _install(tmp_path, server, name, group=""):
    folder = tmp_path / "perfil" / "tools" / server
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text("x = 1\n", encoding="utf-8")
    (folder / f"{name}.json").write_text(json.dumps({
        "tool_id": f"atlasgeoai:{name}", "name": name, "server": server, "display_name": name, "group": group,
        "description": "d", "parameters": [{"name": "capa", "type": "layer", "optional": False}],
        "run_with": f"run(tool='{name}')"}), encoding="utf-8")


def test_lista_las_tools_con_su_programa_y_grupo(client, tmp_path):
    _install(tmp_path, "rustgis", "area_por_clase", "Areas")
    _install(tmp_path, "qgis", "densidad")
    d = client.get("/api/atlas-tools").json()
    by_id = {(t["server"], t["tool_id"]): t for t in d["tools"]}
    assert by_id[("rustgis", "atlasgeoai:area_por_clase")]["group"] == "Areas"
    assert by_id[("qgis", "atlasgeoai:densidad")]["group"] == ""
    assert d["servers"]["rustgis"] == "RustGIS" and d["servers"]["arcgispro"] == "ArcGIS Pro"


def test_revisar_un_archivo_antes_de_importarlo(client, tmp_path):
    path = tmp_path / "contar.py"
    path.write_text(RUSTGIS, encoding="utf-8")
    d = client.post("/api/atlas-tools/inspect", json={"path": str(path)}).json()
    assert d["server"] == "rustgis" and d["name"] == "contar" and "code" not in d
    assert [p["name"] for p in d["parameters"]] == ["capa", "n"] and d["parameters"][1]["required"] is False
    suelto = tmp_path / "suelto.py"
    suelto.write_text("print(1)\n", encoding="utf-8")
    r = client.post("/api/atlas-tools/inspect", json={"path": str(suelto)})
    assert r.status_code == 400 and "forma de una tool" in r.json()["error"]


def test_importar_exige_confirmacion_y_usa_el_daemon(client, tmp_path, monkeypatch):
    path = tmp_path / "contar.py"
    path.write_text(RUSTGIS, encoding="utf-8")
    body = {"path": str(path), "test_parameters": {"capa": "C:/d.gpkg"}}
    assert client.post("/api/atlas-tools/import", json=body).status_code == 400          # sin confirmar

    sent = []

    async def request(name, code, server, test, overwrite):
        sent.append((name, server, test, overwrite))
        return {"saved": True, "tool_id": "atlasgeoai:contar", "card": {"run_with": "x"}, "test_result": {"m": 1}}

    monkeypatch.setattr(tool_import, "request_import", request)
    d = client.post("/api/atlas-tools/import", json={**body, "confirmed": True}).json()
    assert d["tool_id"] == "atlasgeoai:contar" and sent == [("contar", "rustgis", {"capa": "C:/d.gpkg"}, False)]

    async def failed(*a):
        return {"saved": False, "error": "la tool fallo"}

    monkeypatch.setattr(tool_import, "request_import", failed)
    r = client.post("/api/atlas-tools/import", json={**body, "confirmed": True})
    assert r.status_code == 422 and r.json()["error"] == "la tool fallo"

    async def no_gateway(*a):
        return None

    monkeypatch.setattr(tool_import, "request_import", no_gateway)
    r = client.post("/api/atlas-tools/import", json={**body, "confirmed": True})
    assert r.status_code == 503 and "gateway start" in r.json()["error"]


def test_quitar_una_tool(client, tmp_path):
    _install(tmp_path, "qgis", "densidad")
    assert client.post("/api/atlas-tools/remove", json={"tool_id": "atlasgeoai:densidad", "server": "qgis"}).status_code == 200
    assert client.get("/api/atlas-tools").json()["tools"] == []
    assert client.post("/api/atlas-tools/remove", json={"tool_id": "atlasgeoai:nada"}).status_code == 404


def test_dato_de_prueba_desde_una_base_registrada(client, tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import spatial
    from atlasgeo_ai.tools import layer_extract

    calls = []

    async def extract(source, name, table, workspace, *, schema="public", where="", intersects="", output="", replace=False):
        calls.append((source, name, table))
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text("", encoding="utf-8")
        return {"path": str(output), "features": 8, "source": f"{name}.{table}"}

    monkeypatch.setattr(layer_extract, "extract", extract)
    monkeypatch.setattr(spatial, "resolve_db_path", lambda name: str(tmp_path / "base.gpkg"))
    # QGIS lee la capa de una base local directamente: no se copia nada
    d = client.post("/api/atlas-tools/test-layer", json={"source": "spatial_db", "name": "oxapampa", "table": "distritos",
                                                          "server": "qgis"}).json()
    assert d["copied"] is False and d["path"].endswith("base.gpkg|layername=distritos") and calls == []
    # otro programa (o PostGIS): copia temporal que se borra al terminar la prueba
    d = client.post("/api/atlas-tools/test-layer", json={"source": "spatial_db", "name": "oxapampa", "table": "distritos",
                                                          "server": "rustgis"}).json()
    copy = Path(d["path"])
    assert d["copied"] is True and copy.is_file() and copy.parent.name == "_test_data"

    async def request(*a):
        return {"saved": False, "error": "la tool fallo"}

    monkeypatch.setattr(tool_import, "request_import", request)
    tool = tmp_path / "contar.py"
    tool.write_text(RUSTGIS, encoding="utf-8")
    client.post("/api/atlas-tools/import", json={"path": str(tool), "confirmed": True,
                                                  "test_parameters": {"capa": str(copy)}})
    assert not copy.exists()                                      # salga bien o mal, la copia se borra

    async def failing(*a, **kw):
        raise layer_extract.ExtractError("Indica la base de datos y la tabla.")

    monkeypatch.setattr(layer_extract, "extract", failing)
    r = client.post("/api/atlas-tools/test-layer", json={"source": "postgis"})
    assert r.status_code == 400 and "Indica la base" in r.json()["error"]
