# ==============================================================================
# SCRIPT_ID: brain_api_tests
# DESCRIPTION: Tests de la API y la vista del Cerebro 3D (B4): grafo compacto,
#   cambios incrementales (tiempo real), detalle de nodo con conexiones, busqueda,
#   y la regla de que en produccion NUNCA se dibuja la capa BASE. Cerebro en tmp.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de views/webui/brain_api.py y la vista brain"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi.testclient import TestClient  # noqa: E402

from atlasgeo_ai.brain import Brain, GraphStore  # noqa: E402


def _script(brain, name: str, server: str, body: str = "") -> None:
    """Un script del cerebro colgado de su servidor (como lo deja brain.references)."""
    brain.add("script", name, node_id=f"script:{name}", body=body)
    brain.link(f"script:{name}", brain._ensure(f"mcp:{server}", "mcp", server), "part_of")


@pytest.fixture()
def api(tmp_path, monkeypatch):
    brain = Brain(learning=GraphStore(tmp_path / "learning", "learning"),
                  base=GraphStore(tmp_path / "base", "base", writable=False))
    monkeypatch.setattr("atlasgeo_ai.brain.get_brain", lambda: brain)
    monkeypatch.setattr("atlasgeo_ai.views.webui.brain_api.get_brain", lambda: brain)
    from atlasgeo_ai.views.webui import server

    return TestClient(server.app), brain


def test_grafo_vacio(api):
    client, _ = api
    d = client.get("/api/brain/graph").json()
    assert d["layer"] == "base+learning" and d["nodes"] == [] and d["edges"] == [] and d["stats"]["nodes"] == 0


def test_grafo_compacto_sin_cuerpo(api):
    client, brain = api
    _script(brain, "ndvi", "executor", body="x" * 5000)
    d = client.get("/api/brain/graph").json()
    assert {n["id"] for n in d["nodes"]} == {"script:ndvi", "mcp:executor"}
    assert all("body" not in n for n in d["nodes"])
    assert d["edges"] == [{"src": "script:ndvi", "dst": "mcp:executor", "rel": "part_of", "weight": 1.0}]


def test_changes_entrega_solo_lo_nuevo_en_tiempo_real(api):
    client, brain = api
    brain.note("Primera", "a")
    first = client.get("/api/brain/changes?since=0").json()
    assert len(first["nodes"]) == 1
    seq = first["seq"]
    assert client.get(f"/api/brain/changes?since={seq}").json()["nodes"] == []
    brain.note("Segunda", "b")
    _script(brain, "s", "qgis")
    nxt = client.get(f"/api/brain/changes?since={seq}").json()
    assert {n["title"] for n in nxt["nodes"]} == {"Segunda", "s", "qgis"} and nxt["edges"]
    assert nxt["stats"]["nodes"] == 4


def test_detalle_de_nodo_con_conexiones(api):
    client, brain = api
    _script(brain, "ndvi", "executor", body="Calcula NDVI")
    d = client.get("/api/brain/node", params={"id": "script:ndvi"}).json()
    assert "Calcula NDVI" in d["body"] and d["links"][0]["title"] == "executor" and d["links"][0]["dir"] == "out"
    assert client.get("/api/brain/node", params={"id": "nada"}).status_code == 404


def test_busqueda(api):
    client, brain = api
    brain.note("Trampa de CRS", "no mezcles EPSG")
    assert client.get("/api/brain/search", params={"q": "crs"}).json()["results"][0]["title"] == "Trampa de CRS"
    assert client.get("/api/brain/search", params={"q": "  "}).json() == {"results": []}


def test_con_el_base_de_solo_lectura_tambien_se_dibuja(api):
    client, brain = api
    brain.base.writable = True
    brain.base.upsert_node(type="lesson", title="Secreto del desarrollador", body="x")
    brain.base.writable = False                       # instalacion del paquete: BASE solo lectura, pero visible
    brain.note("Aprendido por el usuario", "y")
    d = client.get("/api/brain/graph").json()
    assert {n["title"] for n in d["nodes"]} == {"Secreto del desarrollador", "Aprendido por el usuario"}
    assert d["base_writable"] is False and d["stats"]["layers"] == {"base": 1, "learning": 1}
    assert client.get("/api/brain/search", params={"q": "secreto"}).json()["results"]


def test_en_desarrollo_se_ve_el_cerebro_que_se_entrena(tmp_path, monkeypatch):
    brain = Brain(learning=GraphStore(tmp_path / "l", "learning"), base=GraphStore(tmp_path / "b", "base"))
    monkeypatch.setattr("atlasgeo_ai.views.webui.brain_api.get_brain", lambda: brain)
    from atlasgeo_ai.views.webui import server

    brain.add("skill", "Skill del desarrollador", layer="base")
    brain.add("lesson", "Lo aprendido por el usuario", layer="learning")
    d = TestClient(server.app).get("/api/brain/graph").json()
    assert d["base_writable"] is True and d["layer"] == "base+learning"
    assert {n["layer"] for n in d["nodes"]} == {"base", "learning"} and d["stats"]["layers"] == {"base": 1, "learning": 1}
    ch = TestClient(server.app).get("/api/brain/changes", params={"since": 0}).json()
    assert {n["layer"] for n in ch["nodes"]} == {"base", "learning"}


def test_vista_y_estaticos_disponibles(api):
    client, _ = api
    assert any(v["key"] == "brain" for v in client.get("/api/views").json())
    html = client.get("/api/view/brain").json()["html"]
    assert 'id="brain-graph"' in html and 'id="brain-legend"' in html and "brain-search" in html
    js = client.get("/static/js/brain2d.js")
    assert js.status_code == 200 and b"class BrainCanvas" in js.content      # canvas propio, sin librerias de terceros
    assert client.get("/static/js/brain3d.js").status_code == 404            # el motor 3D (three.js) ya no se sirve
