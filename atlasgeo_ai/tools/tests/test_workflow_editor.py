"""Editor visual de workflows: lista de herramientas de procesamiento coherente con HERRAMIENTAS.md, catalogo del
gateway (esquemas, campos que devuelven, sin las prohibidas), llave `layout` de la receta, leer y guardar una
receta desde el editor (nueva en la carpeta de workflows, existente en su mismo archivo) y la API de la WebUI
(/api/wfe/*) con el gateway apagado."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from atlasgeo_ai.tools import recipes, workflow_folder, workflows
from atlasgeo_ai.core import config_store
from atlasgeo_ai.tools.tool_outputs import PROCESSING_TOOLS

REPO = Path(__file__).resolve().parents[3]
RECIPE = {"steps": [{"id": "dem", "tool": "generate_dem", "server": "lidar",
                     "arguments": {"input_path": "${inputs.nube}", "output_path": "${workspace.path}/mdt.tif"}},
                    {"id": "slope", "tool": "run_processing", "server": "qgis",
                     "arguments": {"algorithm": "native:slope",
                                   "parameter": {"INPUT": "${steps.dem.output_path}"}}}],
          "inputs": {"nube": {"type": "path"}},
          "layout": {"nodes": {"dem": {"x": 40, "y": 40}, "slope": {"x": 300, "y": 40}}, "links": [["dem", "slope"]]}}


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    return tmp_path


@pytest.mark.skipif(not (REPO / "HERRAMIENTAS.md").is_file(), reason="HERRAMIENTAS.md no viaja en el paquete")
def test_herramientas_de_procesamiento_coinciden_con_la_documentacion():
    doc = (REPO / "HERRAMIENTAS.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^### `([a-z0-9_]+)`", doc, re.M))
    assert documented == set(PROCESSING_TOOLS)
    assert not set(PROCESSING_TOOLS) & recipes.FORBIDDEN_TOOLS


def test_catalogo_del_gateway():
    from atlasgeo_ai.gateway import workflow_catalog

    def tool(name, props):
        return SimpleNamespace(name=name, description=f"  {name}  hace\n algo ",
                               inputSchema={"type": "object", "properties": props, "required": list(props)[:1]})

    router = SimpleNamespace(
        routes={"generate_dem": "lidar", "run_processing": "qgis", "run_qgis_code": "qgis", "atlasgeo_reload": "__local__"},
        _schemas={"generate_dem": tool("generate_dem", {"input_path": {"type": "string"}}),
                  "run_processing": tool("run_processing", {"algorithm": {"type": "string"}})})
    cat = workflow_catalog.catalog(router)
    names = {t["name"]: t for s in cat["servers"] for t in s["tools"]}
    assert set(names) == {"generate_dem", "run_processing", "run_qgis_code"} and cat["total"] == 3   # sin internas
    assert "code_file" in names["run_qgis_code"]["schema"]["properties"]                # el script de un archivo
    assert names["generate_dem"]["fields"][0] == "output_path"
    assert names["run_processing"]["schema"]["required"] == ["algorithm"]
    assert names["generate_dem"]["description"] == "generate_dem hace algo"
    assert [s["server"] for s in cat["servers"]] == ["lidar", "qgis"]


def test_llave_layout():
    base = {recipes.FORMAT_KEY: 1, **RECIPE}
    assert recipes.check(base) == []
    assert "'layout' debe ser un objeto" in " ".join(recipes.check({**base, "layout": []}))
    assert "llave desconocida 'zoom'" in " ".join(recipes.check({**base, "layout": {"zoom": 1}}))


def test_leer_y_guardar_desde_el_editor(perfil):
    assert "carpeta de workflows" in workflows.write_recipe("Pendiente", RECIPE)["error"]
    workflow_folder.set_folder(str(perfil / "wf"))
    res = workflows.write_recipe("Pendiente", RECIPE)
    assert res["estado"] == "ok" and res["problemas"] == []
    path = Path(res["path"])
    assert path.parent == (perfil / "wf" / "atlas").resolve() and path.is_file()
    leida = workflows.read_recipe("Pendiente")
    assert leida["recipe"]["layout"]["links"] == [["dem", "slope"]] and leida["recipe"]["name"] == "Pendiente"
    otra = {**RECIPE, "description": "con descripcion"}
    assert workflows.write_recipe("Pendiente", otra)["path"] == str(path)                 # misma receta, mismo archivo
    assert workflows.info("Pendiente")["version"] == 2
    borrador = workflows.write_recipe("Borrador", {"steps": [{"id": "x", "tool": "run_processing",
                                                              "arguments": {"a": "${steps.nada.b}"}}]})
    assert borrador["estado"] == "ok" and borrador["problemas"]                            # se guarda con problemas
    (perfil / "m.model3").write_text('<!DOCTYPE model>\n<Option type="Map"/>\n', encoding="utf-8")
    workflows.add(str(perfil / "m.model3"), "Modelo")
    assert "se edita en su programa" in workflows.read_recipe("Modelo")["error"]
    assert "usa otro nombre" in workflows.write_recipe("Modelo", RECIPE)["error"]


def test_api_de_la_webui(perfil, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server
    from atlasgeo_ai.views.webui.routes import workflow_editor

    async def sin_gateway():
        return None

    monkeypatch.setattr(workflow_editor, "_daemon_catalog", sin_gateway)
    client = TestClient(server.app)
    r = client.get("/api/wfe/catalog").json()
    assert r["online"] is False and r["servers"] == [] and "gateway" in r["message"]
    cache = workflow_editor._cache_path()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"servers": [{"server": "lidar", "tools": []}], "total": 0}), encoding="utf-8")
    assert client.get("/api/wfe/catalog").json()["servers"][0]["server"] == "lidar"     # ultima copia guardada
    probs = client.post("/api/wfe/validate", json={"recipe": {"steps": [{"id": "a", "tool": "validate_script"}]}}).json()
    assert any("no se permite" in p for p in probs["problemas"])
    workflow_folder.set_folder(str(perfil / "wf"))
    r = client.post("/api/wfe/save", json={"name": "Pendiente", "recipe": RECIPE})
    assert r.status_code == 200 and r.json()["estado"] == "ok"
    assert client.get("/api/wfe/recipes").json()["recipes"] == [{"nombre": "Pendiente", "estado": "ok"}]
    assert client.get("/api/wfe/recipe", params={"name": "Pendiente"}).json()["recipe"]["steps"][1]["id"] == "slope"
    assert client.get("/api/wfe/recipe", params={"name": "nada"}).status_code == 400
    assert client.get("/api/view/wfeditor").status_code == 404                     # el editor vive en Workflows
    html = client.get("/api/view/workflows").json()["html"]
    for piece in ('id="wfe-root"', 'id="wfe-drawflow"', 'class="wfa-menubar"', 'class="wfa-toolbar"', 'data-wfe-act="openfile"',
                  'id="wfe-pal"', 'id="wfe-right"', 'data-ptab="recipe"', 'data-ptab="step"', 'data-wfe-act="new"',
                  'data-wfe-act="save"', 'data-wfe-act="validate"', 'data-wfe-act="inputs"', 'data-wfe-act="problems"',
                  'data-wfe-act="fit"', 'data-wfe-act="left"', 'data-wfe-act="right"',
                  'data-wfe-menu="config"', 'data-wfe-menu="duplicate"', 'data-wfe-menu="delete"',
                  'data-modal-tpl="tpl-wf-list"', '<template id="tpl-wf-list">', '<template id="tpl-wf-register">',
                  '<template id="tpl-wf-folder">', 'id="wfe-status"', 'id="wfe-count"'):
        assert piece in html, piece
    assert "wf-mode" not in html and 'class="card"' not in html and "<aside" not in html   # vista limpia
    assert 'data-wfe-open="Pendiente"' in html                                       # boton Editar de la receta


def test_copia_guardada_del_catalogo_sin_servidores_retirados(perfil, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.tools import gateway_activity
    from atlasgeo_ai.views.webui import server
    from atlasgeo_ai.views.webui.routes import workflow_editor

    async def sin_gateway():
        return None

    monkeypatch.setattr(workflow_editor, "_daemon_catalog", sin_gateway)
    monkeypatch.setattr(gateway_activity, "_catalog_cache", None)
    cache = workflow_editor._cache_path()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"servers": [{"server": "lidar", "tools": [{"name": "las_info"}]},
                                             {"server": "servidor_retirado", "tools": [{"name": "x"}, {"name": "y"}]}],
                                 "total": 3}), encoding="utf-8")
    r = TestClient(server.app).get("/api/wfe/catalog").json()
    assert [s["server"] for s in r["servers"]] == ["lidar"] and r["total"] == 1
