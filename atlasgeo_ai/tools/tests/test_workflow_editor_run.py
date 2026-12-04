# ==============================================================================
# SCRIPT_ID: workflow_editor_run_tests
# DESCRIPTION: Fases 2 y 3 del editor visual de workflows: parametros dinamicos de QGIS / ENVI / RustGIS normalizados
#   a un mismo formato, consulta al gateway (describe), lanzar una receta desde la WebUI en un workspace (con su
#   sesion, para que los pasos usen ese workspace) y la API de la WebUI para ver el avance, cancelar y la ultima corrida.
# INPUTS: {}
# OUTPUTS: {"asserts": "gateway/workflow_catalog.py (describe/run_recipe) y routes/workflow_editor.py"}
# DEPENDENCIES: [pytest, fastapi.testclient]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from atlasgeo_ai.gateway import workflow_catalog
from atlasgeo_ai.tools import config_store, recipe_runner, workflow_folder, workflows


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    monkeypatch.setattr(recipe_runner, "WAIT_POLL_S", 0.0)
    return tmp_path


def _reply(payload):
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload)}]}


def test_parametros_dinamicos_normalizados():
    qgis = workflow_catalog.normalize_details("run_processing", {"parameters": [
        {"name": "INPUT", "description": "Capa", "type": "raster", "default_value": None},
        {"name": "Z_FACTOR", "description": "Factor", "type": "number", "default_value": 1.0},
        {"name": "OUTPUT", "description": "Pendiente", "type": "rasterDestination", "default_value": None}]})
    assert [(p["name"], p["type"], p["output"]) for p in qgis] == [
        ("INPUT", "string", False), ("Z_FACTOR", "number", False), ("OUTPUT", "string", True)]
    assert qgis[1]["default"] == 1.0 and "default" not in qgis[0]
    assert qgis[0]["required"] and not qgis[1]["required"]                          # sin defecto = obligatorio
    envi = workflow_catalog.normalize_details("run_envi_task", {"parameters": [
        {"name": "INPUT_RASTER", "type": "ENVIRASTER", "direction": "INPUT", "required": True},
        {"name": "NUMBER_OF_CLASSES", "type": "INT", "direction": "INPUT", "required": False, "default": 5},
        {"name": "METHOD", "type": "STRING", "direction": "INPUT", "choice_list": ["a", "b"]},
        {"name": "OUTPUT_RASTER", "type": "ENVIRASTER", "direction": "OUTPUT", "required": True}]})
    assert envi[0]["required"] and envi[1]["type"] == "integer" and envi[1]["default"] == 5
    assert envi[2]["choices"] == ["a", "b"] and envi[3]["output"] and not envi[3]["required"]
    assert envi[3]["ref"] == "outputs.output_raster.path" and "ref" not in envi[0]


def test_la_salida_de_envi_se_encuentra_en_el_resultado_del_servidor():
    from atlasgeo_ai.builtin_mcps.envi.idl import results

    outputs, _, _ = results.parse_lines(["OUT\tOUTPUT_RASTER\tC:/o/toa.dat\t10x10x7", "OUT\tN_CLASSES\t5", "DONE"])
    res = {"outputs": outputs}

    def walk(ref):
        value = res
        for part in ref.split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        return value

    assert walk(workflow_catalog.envi_output_ref("OUTPUT_RASTER", "ENVIRaster")) == "C:/o/toa.dat"
    assert walk(workflow_catalog.envi_output_ref("N_CLASSES", "UInt")) == 5
    rust = workflow_catalog.normalize_details("rustgis_run_tool", {"params": [
        {"name": "input", "kind": "RasterLayer", "required": True, "default": "", "help": "Raster"},
        {"name": "number_zones", "kind": "Number", "required": False, "default": ""},
        {"name": "slice_type", "kind": {"choice": ["equal_interval", "natural_breaks"]}, "required": False}]})
    assert rust[0]["required"] and "capa por nombre" in rust[0]["description"] and "default" not in rust[0]
    assert rust[1]["type"] == "number" and rust[2]["choices"] == ["equal_interval", "natural_breaks"]


def test_describe_consulta_al_programa_conectado():
    calls = []

    class Router:
        async def call_tool(self, name, args):
            calls.append((name, args))
            return _reply({"id": "native:slope", "parameters": [{"name": "INPUT", "type": "raster"}]})

    res = asyncio.run(workflow_catalog.describe(Router(), "run_processing", "native:slope"))
    assert calls == [("get_algorithm_details", {"alg_id": "native:slope"})] and res["params"][0]["name"] == "INPUT"
    assert "no tiene parametros dinamicos" in asyncio.run(workflow_catalog.describe(Router(), "gee_search", "x"))["error"]
    assert "Indica primero" in asyncio.run(workflow_catalog.describe(Router(), "run_processing", ""))["error"]
    cat = workflow_catalog.catalog(SimpleNamespace(routes={"run_processing": "qgis"}, _schemas={}))
    assert cat["servers"][0]["tools"][0]["dynamic"] == {"id_arg": "algorithm", "object_arg": "parameter",
                                                        "describe": True, "search": True}


def test_ejecutar_desde_la_webui_en_un_workspace(perfil, monkeypatch):
    from atlasgeo_ai.gateway import pathguard, workspace
    from atlasgeo_ai.tools import confirmaciones

    ws = perfil / "ws"
    ws.mkdir()
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: {"ws1": ws})
    monkeypatch.setattr(confirmaciones, "gate", lambda w, n: {"permitido": True, "confirmacion": None})
    workflow_folder.set_folder(str(perfil / "wf"))
    recipe = {"inputs": {"dem": {"type": "path"}},
              "steps": [{"id": "slope", "tool": "run_processing",
                         "arguments": {"algorithm": "native:slope", "parameter": {"INPUT": "${inputs.dem}"}}}]}
    assert workflows.write_recipe("Pendiente", recipe)["estado"] == "ok"
    seen = []

    class Router:
        routes = {"run_processing": "qgis"}

        async def call_tool(self, name, args):
            seen.append((name, args, workspace.focus_workspace()))
            return _reply({"output": {"OUTPUT": "D:/p.tif"}})

    async def go():
        res = await workflow_catalog.run_recipe(Router(), {"name": "Pendiente", "workspace": "ws1",
                                                           "parameters": {"dem": "D:/dem.tif"}})
        await recipe_runner._TASKS[res["job_id"]]
        return res

    res = asyncio.run(go())
    assert seen == [("run_processing", {"algorithm": "native:slope", "parameter": {"INPUT": "D:/dem.tif"}}, "ws1")]
    assert recipe_runner.status(res["job_id"])["state"] == "done"
    assert "No existe el workspace" in asyncio.run(workflow_catalog.run_recipe(Router(), {"name": "x", "workspace": "nada"}))["error"]
    bad = asyncio.run(workflow_catalog.run_recipe(Router(), {"name": "Pendiente", "workspace": "ws1"}))
    assert "dem" in bad["error"]                                                        # falta la entrada obligatoria


def test_api_avance_cancelar_y_ultima_corrida(perfil, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server
    from atlasgeo_ai.views.webui.routes import workflow_editor

    async def sin_gateway(command, timeout=8.0):
        return None

    monkeypatch.setattr(workflow_editor, "daemon_command", sin_gateway)
    client = TestClient(server.app)
    assert client.post("/api/wfe/run", json={"name": "x", "workspace": "y"}).status_code == 503
    assert client.post("/api/wfe/describe", json={"tool": "run_processing", "id": "native:slope"}).status_code == 503
    folder = perfil / "ws" / ".atlasgeo" / "workflow_jobs" / "j1"
    folder.mkdir(parents=True)
    (folder / "progress.json").write_text(json.dumps({"state": "running", "stage": "1/2 a", "steps": []}), encoding="utf-8")
    recipe_runner._register("j1", {"dir": str(folder), "workflow": "Pendiente", "workspace": "ws1", "started_at": "x"})
    workflows._save({"workflows": {"Pendiente": {"path": "p", "software": "atlas", "ultima_corrida": {"job_id": "j1"}}}})
    assert client.get("/api/wfe/job", params={"id": "j1"}).json()["stage"] == "1/2 a"
    assert client.get("/api/wfe/job", params={"id": "nada"}).status_code == 404
    assert client.get("/api/wfe/last", params={"name": "Pendiente"}).json()["job"]["job_id"] == "j1"
    assert client.get("/api/wfe/last", params={"name": "Otra"}).json() == {"job": None}
    assert client.post("/api/wfe/cancel", json={"id": "j1"}).json()["state"] == "cancelando"
    assert Path(folder / "cancel").is_file()


def test_el_usuario_relanza_aunque_la_ultima_corrida_fallara(perfil, monkeypatch):
    """La compuerta 'confirmar tras un fallo' frena al LLM, no al usuario que pulsa Ejecutar en la WebUI."""
    from atlasgeo_ai.gateway import local_tools, pathguard, workspace
    from atlasgeo_ai.tools import confirmaciones

    ws = perfil / "ws"
    ws.mkdir()
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: {"ws1": ws})
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws1")
    monkeypatch.setattr(confirmaciones, "gate", lambda w, n: {"permitido": False, "confirmacion": None,
                                                              "error": "fallo y pide confirmacion"})
    workflow_folder.set_folder(str(perfil / "wf"))
    workflows.write_recipe("R", {"steps": [{"id": "a", "tool": "run_processing", "arguments": {"algorithm": "x"}}]})

    class Router:
        routes = {"run_processing": "qgis"}

        async def call_tool(self, name, args):
            return _reply({"output": {}})

    llm = asyncio.run(local_tools._handle_workflow_run(Router(), {"name": "R"}))
    assert llm["isError"] and "pide confirmacion" in llm["content"][0]["text"]       # el LLM sigue frenado

    async def go():
        res = await workflow_catalog.run_recipe(Router(), {"name": "R", "workspace": "ws1"})
        await recipe_runner._TASKS[res["job_id"]]
        return res

    assert recipe_runner.status(asyncio.run(go())["job_id"])["state"] == "done"      # el usuario si puede
    assert recipe_runner.USER_LAUNCH.get() is False                                  # no queda activado despues
