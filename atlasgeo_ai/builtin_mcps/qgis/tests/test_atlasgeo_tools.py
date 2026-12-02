# ==============================================================================
# SCRIPT_ID: qgis_atlasgeo_tools_tests
# DESCRIPTION: Tools del grupo AtlasGeo-AI (QGIS simulado): nombre y codigo validos, solo el gateway puede guardar,
#   la tool se instala con su ficha solo si funciona en QGIS, versiona la anterior y recarga el grupo si QGIS
#   esta abierto.
# INPUTS: {}
# OUTPUTS: {"asserts": "atlasgeo_tools y save_atlasgeo_tool"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json

import pytest
from qgis_testkit import Q, run

CODE = "class AreaPoligonos(QgsProcessingAlgorithm):\n    def name(self):\n        return 'area_poligonos'\n"
REPORT = {"status": "ok", "name": "area_poligonos", "display_name": "Area de poligonos",
          "description": "Agrega area_ha", "parameters": [{"name": "INPUT", "type": "source"}],
          "outputs": [{"name": "OUTPUT", "type": "outputVector"}], "result": {"OUTPUT": "memoria"}}


@pytest.fixture()
def tools(tmp_path, monkeypatch):
    folder = tmp_path / "tools" / "qgis"
    monkeypatch.setattr(Q.atlasgeo_tools, "QGIS_TOOLS_PATH", folder)
    state = {"report": REPORT, "listening": False, "sent": [], "snippets": []}

    async def fake_snippet(code):
        state["snippets"].append(code)
        return state["report"]

    async def listening():
        return state["listening"]

    async def send(command, params=None):
        state["sent"].append(command)
        return {"algorithms": ["atlasgeoai:area_poligonos"], "errors": {}}

    monkeypatch.setattr(Q.snippet_runner, "run_snippet", fake_snippet)
    monkeypatch.setattr(Q.connection, "plugin_listening", listening)
    monkeypatch.setattr(Q.connection, "send", send)
    state["folder"] = folder
    return state


def test_nombre_y_codigo_de_una_tool():
    assert Q.atlasgeo_tools.name_problem("area_poligonos", CODE) is None
    assert "minusculas" in Q.atlasgeo_tools.name_problem("Area", CODE)
    assert "PyQGIS suelto" in Q.atlasgeo_tools.name_problem("area_poligonos", "print(1)")


def test_instala_la_tool_con_su_ficha_solo_si_funciona(tools):
    out = run(Q.atlasgeo_tools.save("area_poligonos", CODE, {"INPUT": "C:/datos/p.gpkg"}))
    assert out["saved"] is True and out["tool_id"] == "atlasgeoai:area_poligonos" and "toolbox" not in out
    card = json.loads((tools["folder"] / "area_poligonos.json").read_text(encoding="utf-8"))
    assert card["run_tool"] == "run_processing" and card["parameters"] == REPORT["parameters"]
    assert "'parameters': {'INPUT': 'C:/datos/p.gpkg'}" in tools["snippets"][0]   # se valido con los de prueba
    assert sorted(p.name for p in tools["folder"].iterdir()) == ["area_poligonos.json", "area_poligonos.py"]

    again = run(Q.atlasgeo_tools.save("area_poligonos", CODE, {}))
    assert again["saved"] is False and "overwrite" in again["error"]

    tools["listening"] = True                                   # QGIS abierto: el grupo se recarga
    replaced = run(Q.atlasgeo_tools.save("area_poligonos", CODE + "# v2\n", {}, overwrite=True))
    assert replaced["replaced_version"] and tools["sent"] == ["refresh_atlasgeo_tools"]
    assert replaced["toolbox"]["algorithms"] == ["atlasgeoai:area_poligonos"]


def test_una_tool_que_falla_no_se_instala(tools):
    tools["report"] = {"error": "NameError: name 'cero' is not defined"}
    out = run(Q.atlasgeo_tools.save("area_poligonos", CODE, {}))
    assert out == {"saved": False, "error": "NameError: name 'cero' is not defined"}
    assert not tools["folder"].exists()


def test_solo_el_gateway_puede_guardar_tools(tools, monkeypatch):
    out = run(Q.server.save_atlasgeo_tool(CODE, "area_poligonos", {}, reason="la guardo yo"))
    assert out["saved"] is False and "validate_script" in out["error"] and tools["snippets"] == []
    monkeypatch.setattr(Q.code_policy, "is_internal_call", lambda code, reason: True)
    assert run(Q.server.save_atlasgeo_tool(CODE, "area_poligonos", {}))["saved"] is True


def test_la_plantilla_es_una_tool_valida():
    import ast

    out = run(Q.server.atlasgeo_tool_template())
    tree = ast.parse(out["template"])
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert len(classes) == 1 and classes[0].bases[0].id == "QgsProcessingAlgorithm"
    assert Q.atlasgeo_tools.name_problem("nombre_de_la_tool", out["template"]) is None


def test_una_tool_que_la_ventana_no_conoce_se_recarga_y_reintenta(monkeypatch):
    sent = []

    async def send(command, params=None):
        sent.append((command, (params or {}).get("algorithm")))
        if command == "run_processing" and sent.count(("run_processing", params["algorithm"])) == 1:
            raise RuntimeError(f"Processing error: Algorithm '{params['algorithm']}' not found")
        return {"OUTPUT": "capa"}

    async def listening():
        return True

    monkeypatch.setattr(Q.connection, "send", send)
    monkeypatch.setattr(Q.connection, "plugin_listening", listening)
    assert run(Q.atlasgeo_tools.run("atlasgeoai:area_poligonos", {})) == {"OUTPUT": "capa"}
    assert [c for c, _ in sent] == ["run_processing", "refresh_atlasgeo_tools", "run_processing"]

    sent.clear()                                                    # un algoritmo nativo no se reintenta
    with pytest.raises(RuntimeError, match="not found"):
        run(Q.atlasgeo_tools.run("native:no_existe", {}))
    assert [c for c, _ in sent] == ["run_processing"]


def test_el_servidor_y_el_plugin_usan_el_mismo_id_de_grupo():
    import re

    provider = (Q.atlasgeo_tools.Path(Q.atlasgeo_tools.__file__).resolve().parents[2]
                / "plugin_mcp_qgis" / "atlasgeo_provider.py").read_text(encoding="utf-8")
    assert re.search(r'^PROVIDER_ID = "([^"]+)"', provider, re.M).group(1) == Q.atlasgeo_tools.PROVIDER_ID


def test_el_grupo_de_qgis_es_de_un_nivel(tools):
    tools["report"] = {**REPORT, "group": "Hidrologia"}
    out = run(Q.atlasgeo_tools.save("area_poligonos", CODE, {}))
    assert out["saved"] is True and out["card"]["group"] == "Hidrologia"
    tools["report"] = {**REPORT, "group": "Hidrologia/Cuencas"}
    out = run(Q.atlasgeo_tools.save("area_poligonos", CODE, {}, overwrite=True))
    assert out["saved"] is False and "un solo nivel" in out["error"]
