"""Caja AtlasGeo-AI de ArcGIS Pro (sin arcpy real): la caja carga solo las tools validas, el guardado valida con el
worker e instala la tool con su ficha, solo el gateway puede guardar y run_arcpy_tool(toolbox='atlasgeoai') ejecuta
la tool de la caja instalada con las mismas guardas de rutas."""

from __future__ import annotations

import asyncio
import json
import runpy

import pytest

from arcgis_mcp import atlasgeo_tools as T
from arcgis_mcp import live_bridge, server

CODE = T.template().replace("nombre_de_la_tool", "copia_conteo")
REPORT = {"status": "ok", "name": "copia_conteo", "display_name": "Copia", "description": "Copia y cuenta",
          "parameters": [{"name": "in_features", "type": "Feature Layer", "optional": False, "direction": "Input"}],
          "outputs": [{"name": "out_features", "type": "Feature Class", "optional": False, "direction": "Output"}],
          "result": {"output_0": "memory\\atlasgeoai_out_features"}, "messages": "Entidades copiadas: 25"}


@pytest.fixture(autouse=True)
def _sin_pro_abierto(monkeypatch):
    """Por defecto no hay ArcGIS Pro abierto (los latidos reales del perfil no deben decidir el modo)."""
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: None)


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    return tmp_path / "perfil" / "tools" / "arcgispro"


def _worker(calls, result):
    async def call(action, params, timeout):
        calls.append((action, params))
        return result
    return call


def test_la_caja_carga_solo_las_tools_validas(tmp_path):
    (tmp_path / "AtlasGeo-AI.pyt").write_text(T.TOOLBOX_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "buena.py").write_text("class buena(object):\n    def getParameterInfo(self):\n        return []\n"
                                       "    def execute(self, parameters, messages):\n        pass\n", encoding="utf-8")
    (tmp_path / "sin_execute.py").write_text("class sin_execute(object):\n    def getParameterInfo(self):\n"
                                             "        return []\n", encoding="utf-8")
    (tmp_path / "otro_nombre.py").write_text("class Distinta(object):\n    pass\n", encoding="utf-8")
    (tmp_path / "rota.py").write_text("import modulo_que_no_existe\n", encoding="utf-8")
    loaded = runpy.run_path(str(tmp_path / "AtlasGeo-AI.pyt"))
    assert [t.__name__ for t in loaded["TOOLS"]] == ["buena"] and loaded["buena"] is loaded["TOOLS"][0]
    assert set(loaded["ERRORS"]) == {"sin_execute.py", "otro_nombre.py", "rota.py"}
    assert loaded["Toolbox"]().alias == "atlasgeoai" and loaded["Toolbox"]().label == "AtlasGeo-AI"
    assert not (tmp_path / "__pycache__").exists()


def test_nombre_y_codigo_de_una_tool():
    assert T.name_problem("copia_conteo", CODE) is None
    assert "minusculas" in T.name_problem("Copia", CODE)
    assert "run_arcpy_code" in T.name_problem("copia_conteo", "import arcpy\nprint(1)")
    assert "run_arcpy_code" in T.name_problem("otra_tool", CODE)                # la clase no se llama como la tool


def test_instala_la_tool_con_su_ficha_y_la_caja(perfil):
    calls = []
    out = asyncio.run(T.save("copia_conteo", CODE, {"in_features": "C:/d.gpkg/capa"}, _worker(calls, {"status": "ok", "result": REPORT})))
    assert out["saved"] is True and out["tool_id"] == "atlasgeoai:copia_conteo"
    action, params = calls[0]
    assert action == "validate_atlasgeo_tool" and params["alias"] == "atlasgeoai"
    assert params["parameters"] == {"in_features": "C:/d.gpkg/capa"}
    assert sorted(p.name for p in perfil.iterdir()) == ["AtlasGeo-AI.pyt", "copia_conteo.json", "copia_conteo.py"]
    card = json.loads((perfil / "copia_conteo.json").read_text(encoding="utf-8"))
    assert card["run_tool"] == "run_arcpy_tool" and "toolbox='atlasgeoai'" in card["run_with"]
    again = asyncio.run(T.save("copia_conteo", CODE, {}, _worker(calls, {"status": "ok", "result": REPORT})))
    assert again["saved"] is False and "overwrite" in again["error"]


def test_una_tool_que_falla_no_se_instala(perfil):
    failed = {"status": "error", "error_type": "ArcpyExecutionError", "message": "copia_conteo fallo: NameError"}
    out = asyncio.run(T.save("copia_conteo", CODE, {}, _worker([], failed)))
    assert out["saved"] is False and "NameError" in out["error"] and not perfil.exists()


def test_solo_el_gateway_puede_guardar_tools(perfil, monkeypatch):
    from atlasgeo_ai.tools import internal_call

    monkeypatch.setenv(internal_call.KEY_ENV, "clave")
    out = asyncio.run(server.save_atlasgeo_tool_arcgis(CODE, "copia_conteo", {}, reason="gateway: la guardo yo"))
    assert out["saved"] is False and "validate_script" in out["error"]
    calls = []
    monkeypatch.setattr(server, "_call_worker", _worker(calls, {"status": "ok", "result": REPORT}))
    signed = internal_call.sign(CODE, "validate_script guarda una tool")
    assert asyncio.run(server.save_atlasgeo_tool_arcgis(CODE, "copia_conteo", {}, reason=signed))["saved"] is True


def test_run_arcpy_tool_ejecuta_la_tool_de_la_caja(perfil, tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))
    server._path_guard_singleton = None
    calls = []
    monkeypatch.setattr(server, "_call_worker", _worker(calls, {"status": "ok", "result": {"tool": "copia_conteo"}}))
    out = asyncio.run(server.run_arcpy_tool("atlasgeoai", "copia_conteo", {"in_features": str(tmp_path / "d.gpkg")}))
    action, job = calls[0]
    assert out["status"] == "ok" and out["mode"] == "headless" and action == "curated:run_toolbox_tool"
    assert job["alias"] == "atlasgeoai" and job["toolbox"].endswith("AtlasGeo-AI.pyt") and (perfil / "AtlasGeo-AI.pyt").is_file()
    rejected = asyncio.run(server.run_arcpy_tool("atlasgeoai", "copia_conteo", {"in_features": "C:/fuera/d.gpkg"}))
    assert rejected["error_type"] == "PathAccessError" and len(calls) == 1      # misma guarda de rutas
    server._path_guard_singleton = None


def _pro_abierto(monkeypatch, version):
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: {"pid": 77, "bridge_version": version})


def test_con_pro_abierto_la_tool_corre_dentro_de_la_sesion(perfil, tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))
    server._path_guard_singleton = None
    live = []

    async def run_code_live(code, args, pid, timeout):
        live.append((code, args, pid))
        return {"status": "ok", "mode": "live", "result": {"added_to_map": ["memory\\copia"]}}

    monkeypatch.setattr(server, "_run_code_live", run_code_live)
    monkeypatch.setattr(server, "_call_worker", _worker([], {"status": "ok"}))
    _pro_abierto(monkeypatch, "1.9.0")
    out = asyncio.run(server.run_arcpy_tool("atlasgeoai", "copia_conteo", {"in_features": str(tmp_path / "d.gpkg")}))
    code, args, pid = live[0]
    assert out["mode"] == "live" and pid == 77 and code == T.live_run_code()
    assert args["tool"] == "copia_conteo" and args["alias"] == "atlasgeoai" and args["toolbox"].endswith(T.TOOLBOX_NAME)
    _pro_abierto(monkeypatch, "1.7.0")                          # puente sin run_code: sin ventana
    out = asyncio.run(server.run_arcpy_tool("atlasgeoai", "copia_conteo", {"in_features": str(tmp_path / "d.gpkg")}))
    assert out["mode"] == "headless" and len(live) == 1
    server._path_guard_singleton = None


def test_al_guardar_se_recarga_la_caja_en_pro_si_esta_abierto(perfil, monkeypatch):
    from atlasgeo_ai.tools import internal_call

    monkeypatch.setenv(internal_call.KEY_ENV, "clave")
    signed = internal_call.sign(CODE, "validate_script guarda una tool")
    actions = []

    async def live_action(action, payload, pid, timeout):
        actions.append((action, pid))
        return {"status": "ok", "result": {"ok": True}}

    monkeypatch.setattr(server, "_run_live_action", live_action)
    monkeypatch.setattr(server, "_call_worker", _worker([], {"status": "ok", "result": REPORT}))
    out = asyncio.run(server.save_atlasgeo_tool_arcgis(CODE, "copia_conteo", {}, reason=signed))
    assert out["saved"] is True and "arcgis_pro" not in out and actions == []          # Pro cerrado
    _pro_abierto(monkeypatch, "1.9.0")
    out = asyncio.run(server.save_atlasgeo_tool_arcgis(CODE, "copia_conteo", {}, overwrite=True, reason=signed))
    assert actions == [("refresh_atlasgeo_toolbox", 77)] and out["arcgis_pro"]["status"] == "ok"
    _pro_abierto(monkeypatch, "1.8.0")                                                 # puente anterior
    out = asyncio.run(server.save_atlasgeo_tool_arcgis(CODE, "copia_conteo", {}, overwrite=True, reason=signed))
    assert out["arcgis_pro"]["status"] == "skipped" and len(actions) == 1


def test_el_grupo_es_un_conjunto_de_herramientas_de_dos_niveles(tmp_path, perfil):
    (tmp_path / "AtlasGeo-AI.pyt").write_text(T.TOOLBOX_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "agrupada.py").write_text(
        "class agrupada(object):\n    group = 'Hidrologia'\n    def getParameterInfo(self):\n"
        "        return []\n    def execute(self, parameters, messages):\n        pass\n", encoding="utf-8")
    (tmp_path / "en_init.py").write_text(
        "class en_init(object):\n    def __init__(self):\n        self.label = 'x'\n        self.group = 'Medicion'\n"
        "    def getParameterInfo(self):\n        return []\n    def execute(self, parameters, messages):\n"
        "        pass\n", encoding="utf-8")
    loaded = runpy.run_path(str(tmp_path / "AtlasGeo-AI.pyt"))
    assert loaded["agrupada"].category == "Hidrologia"                   # conjunto de herramientas de Pro
    assert loaded["en_init"]().category == "Medicion"                    # como la plantilla: self.group en __init__

    calls = []
    out = asyncio.run(T.save("copia_conteo", CODE, {}, _worker(calls, {"status": "ok",
                                                                         "result": {**REPORT, "group": "Vectorial"}})))
    assert out["saved"] is True and out["card"]["group"] == "Vectorial"
    out = asyncio.run(T.save("copia_conteo", CODE, {}, _worker(calls, {"status": "ok",
                                                                         "result": {**REPORT, "group": "Vectorial/Areas"}}),
                             overwrite=True))
    assert out["saved"] is False and "un solo nivel" in out["error"]
