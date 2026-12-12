# ==============================================================================
# SCRIPT_ID: gateway_local_tools_errors_tests
# DESCRIPTION: validate_script/run_generated_script no dan exito falso cuando el
#   router devuelve un dict de error; script_id se sanea; el router siempre
#   publica tool_called (aunque el backend lance una excepcion o se cancele).
# INPUTS: {}
# OUTPUTS: {"asserts": "isError dict/objeto, persistencia, saneado, eventos"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.types import Tool

from atlasgeo_ai.gateway import local_tools as lt
from atlasgeo_ai.gateway import tool_results
from atlasgeo_ai.gateway.router import Router

_QGIS_CODE = "x = 1\nprint(x)\n"


class _FakeRouter:
    def __init__(self, result):
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return self.result


def _sandbox():
    return SimpleNamespace(default_timeout=60, logger=logging.getLogger("t"))


@pytest.fixture()
def scripts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(lt, "_scripts_root", lambda: Path(tmp_path))
    from atlasgeo_ai.tools import script_registry, tool_registry

    monkeypatch.setattr(script_registry, "remember", lambda path, server: f"script:{server}_{Path(path).stem}")
    monkeypatch.setattr(tool_registry, "remember", lambda name, server: f"script:{server}_{name}")

    monkeypatch.setattr(script_registry, "record_created", lambda *a, **k: None)
    monkeypatch.setattr(script_registry, "record_run", lambda *a, **k: None)
    return tmp_path


def _validate(router, **args):
    base = {"script": _QGIS_CODE, "script_id": "mi_script", "server": "qgis", "save": True}
    base.update(args)
    return asyncio.run(lt._handle_validate_script(router, _sandbox(), None, base))


# ---- 1. dict vs objeto -----------------------------------------------------

def test_helpers_leen_dict_y_objeto():
    d = {"isError": True, "content": [{"type": "text", "text": "backend caido"}]}
    assert tool_results.is_error(d) and tool_results.text(d) == "backend caido"
    obj = SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text="ok")])
    assert not tool_results.is_error(obj) and tool_results.text(obj) == "ok"
    assert tool_results.is_error(None)


def test_validate_qgis_dict_error_no_persiste(scripts_dir):
    router = _FakeRouter({"isError": True, "content": [{"type": "text", "text": "backend caido"}]})
    res = _validate(router)
    assert res["isError"] is True
    assert '"saved"' not in res["content"][0]["text"]
    assert not list(Path(scripts_dir).rglob("*.py"))
    assert router.calls[0][1]["reason"].startswith("gateway:")


def test_validate_qgis_pyqgis_suelto_se_ejecuta_pero_no_se_guarda(scripts_dir):
    ok = SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text="listo")])
    res = _validate(_FakeRouter(ok), save=False)
    assert res["isError"] is False and "not_saved" not in res["content"][0]["text"]
    router = _FakeRouter(ok)
    res = _validate(router, save=True)
    assert res["isError"] is False and "QgsProcessingAlgorithm" in res["content"][0]["text"]   # dice como guardarlo
    assert [name for name, _ in router.calls] == ["run_qgis_code"]
    assert not list(Path(scripts_dir).rglob("*.py"))


_TOOL_CODE = "class Area(QgsProcessingAlgorithm):\n    def name(self):\n        return 'area_poligonos'\n"


def test_validate_qgis_tool_se_guarda_en_el_toolbox_y_en_el_cerebro(scripts_dir):
    import json as _json

    card = {"tool_id": "atlasgeoai:area_poligonos", "name": "area_poligonos", "description": "Area en ha",
            "parameters": [{"name": "INPUT"}], "outputs": [{"name": "OUTPUT"}],
            "run_with": "run_processing(algorithm='atlasgeoai:area_poligonos', parameter={...})"}
    saved = {"saved": True, "tool_id": card["tool_id"], "path": "C:/perfil/tools/qgis/area_poligonos.py", "card": card}
    router = _FakeRouter(SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=_json.dumps(saved))]))
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": _TOOL_CODE, "script_id": "area_poligonos", "server": "qgis", "save": True,
        "test_parameters": {"INPUT": "C:/datos/p.gpkg"}}))
    name, call = router.calls[0]
    assert name == "save_atlasgeo_tool" and call["test_parameters"] == {"INPUT": "C:/datos/p.gpkg"}
    assert call["reason"].startswith("gateway:")
    assert res["isError"] is False and "run_processing(algorithm='atlasgeoai:area_poligonos'" in res["content"][0]["text"]
    report = _json.loads(res["content"][0]["text"])
    assert report["brain"] == "script:qgis_area_poligonos" and "aviso_descripcion" not in report
    assert not list(Path(scripts_dir).rglob("*.py"))                # nada en generated_scripts


def test_validate_qgis_tool_que_falla_no_se_instala(scripts_dir):
    import json as _json

    failed = {"saved": False, "error": "NameError: name 'cero' is not defined"}
    router = _FakeRouter(SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=_json.dumps(failed))]))
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": _TOOL_CODE, "script_id": "area_poligonos", "server": "qgis", "save": True}))
    text = res["content"][0]["text"]
    assert res["isError"] is True and "cero" in text and "PILAR 1" in text


def test_run_script_qgis_dict_error_no_es_exito(scripts_dir):
    folder = Path(scripts_dir) / "qgis"
    folder.mkdir()
    (folder / "viejo.py").write_text(_QGIS_CODE, encoding="utf-8")
    router = _FakeRouter({"isError": True, "content": [{"type": "text", "text": "check-first"}]})
    res = asyncio.run(lt._handle_run_script(router, _sandbox(), None, {"script_id": "viejo", "server": "qgis"}))
    assert res["isError"] is True
    assert '"success": false' in res["content"][0]["text"]


# ---- 3. saneado de script_id ----------------------------------------------

def test_script_id_con_traversal_se_sanea(scripts_dir):
    router = _FakeRouter(SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text='{"saved": false}')]))
    _validate(router, script="class A(QgsProcessingAlgorithm):\n    pass\n", script_id="../../evil id")
    assert router.calls[0][1]["tool_name"] == "evil_id"         # al servidor de QGIS llega el nombre ya saneado
    assert not (Path(scripts_dir).parent / "evil id.py").exists()


def test_script_id_vacio_tras_sanear_se_rechaza(scripts_dir):
    res = _validate(_FakeRouter({}), script_id="../")
    assert res["isError"] is True


def test_schema_script_id_tiene_pattern():
    from atlasgeo_ai.gateway.local_tool_schemas import RUN_SCRIPT_SCHEMA, VALIDATE_SCRIPT_SCHEMA

    assert VALIDATE_SCRIPT_SCHEMA["properties"]["script_id"]["pattern"]
    assert RUN_SCRIPT_SCHEMA["properties"]["timeout"]["maximum"] == 300


def test_clamp_timeout():
    assert lt._clamp_timeout(9999, 60) == 300
    assert lt._clamp_timeout(None, 60) == 60
    assert lt._clamp_timeout(10, 60) == 10


# ---- 2. router siempre publica tool_called --------------------------------

class _Bus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    async def publish(self, kind, payload):
        self.events.append((kind, payload))


class _Client:
    name = "fake"
    tools = [Tool(name="boom", description="d", inputSchema={"type": "object"})]

    def __init__(self, exc):
        self.exc = exc

    async def call_tool(self, name, arguments):
        raise self.exc


def _router_con_cliente(exc):
    bus = _Bus()
    r = Router(logging.getLogger("t"), event_bus=bus)
    r.register(_Client(exc))
    return r, bus


def test_router_excepcion_generica_publica_tool_called_y_falla_circuito():
    r, bus = _router_con_cliente(RuntimeError("crash"))
    res = asyncio.run(r.call_tool("boom", {}))
    assert res["isError"] is True
    kinds = [k for k, _ in bus.events]
    assert kinds == ["tool_started", "tool_called"]
    assert bus.events[1][1]["success"] is False
    assert r.circuit._failures.get("fake") == 1


def test_router_mcperror_de_validacion_no_abre_el_circuito():
    """Parametros invalidos del LLM: el backend respondio (esta vivo), no debe quedar marcado caido."""
    from mcp.shared.exceptions import McpError
    from mcp.types import ErrorData

    r, _bus = _router_con_cliente(McpError(ErrorData(code=-32602, message="Invalid params")))
    for _ in range(10):
        res = asyncio.run(r.call_tool("boom", {}))
        assert res["isError"] is True and "Invalid params" in res["content"][0]["text"]
    assert r.circuit._failures.get("fake") is None


class _ClientRespuesta(_Client):
    async def call_tool(self, name, arguments):
        return self.exc


def test_router_error_dentro_del_json_cuenta_como_fallo_con_su_motivo():
    from mcp.types import CallToolResult, TextContent

    bus = _Bus()
    r = Router(logging.getLogger("t"), event_bus=bus)
    texto = '{"error": "Tarea \'X\' no encontrada"}'
    r.register(_ClientRespuesta(CallToolResult(content=[TextContent(type="text", text=texto)])))
    asyncio.run(r.call_tool("boom", {}))
    called = bus.events[-1][1]
    assert called["success"] is False and "no encontrada" in called["error"]
    assert r.circuit._failures.get("fake") is None   # el backend respondio: no es una caida


def test_router_handler_local_con_error_publica_su_motivo():
    bus = _Bus()
    r = Router(logging.getLogger("t"), event_bus=bus)

    async def handler(args):
        return {"isError": True, "content": [{"type": "text", "text": "no such table: t"}]}

    r.register_local(Tool(name="loc", description="d", inputSchema={"type": "object"}), handler)
    asyncio.run(r.call_tool("loc", {}))
    called = bus.events[-1][1]
    assert called["success"] is False and called["error"] == "no such table: t"


def test_router_cancelled_publica_y_relanza():
    r, bus = _router_con_cliente(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(r.call_tool("boom", {}))
    assert [k for k, _ in bus.events] == ["tool_started", "tool_called"]


def test_router_handler_local_cancelado_publica_y_relanza():
    bus = _Bus()
    r = Router(logging.getLogger("t"), event_bus=bus)

    async def handler(args):
        raise asyncio.CancelledError()

    r.register_local(Tool(name="loc", description="d", inputSchema={"type": "object"}), handler)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(r.call_tool("loc", {}))
    assert [k for k, _ in bus.events] == ["tool_started", "tool_called"]


_ARCGIS_TOOL = ("import arcpy\n\n\nclass copia_conteo(object):\n    def getParameterInfo(self):\n        return []\n\n"
                "    def execute(self, parameters, messages):\n        pass\n")


def test_validate_arcgis_tool_se_guarda_en_su_caja(scripts_dir):
    import json as _json

    card = {"tool_id": "atlasgeoai:copia_conteo", "name": "copia_conteo", "description": "",
            "parameters": [{"name": "in_features"}], "outputs": [{"name": "out_features"}],
            "run_with": "run_arcpy_tool(toolbox='atlasgeoai', tool_name='copia_conteo', params={...})"}
    saved = {"saved": True, "tool_id": card["tool_id"], "path": "C:/perfil/tools/arcgispro/copia_conteo.py", "card": card}
    router = _FakeRouter(SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=_json.dumps(saved))]))
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": _ARCGIS_TOOL, "script_id": "copia_conteo", "server": "arcgispro", "save": True,
        "test_parameters": {"in_features": "C:/datos/d.gpkg/capa"}}))
    name, call = router.calls[0]
    assert name == "save_atlasgeo_tool_arcgis" and call["reason"].startswith("gateway:")
    assert res["isError"] is False and "run_arcpy_tool(toolbox='atlasgeoai'" in res["content"][0]["text"]
    report = _json.loads(res["content"][0]["text"])
    assert report["brain"] == "script:arcgispro_copia_conteo"
    assert "self.description" in report["aviso_descripcion"]              # tool sin descripcion: se avisa


def test_validate_arcgis_codigo_suelto_se_ejecuta_y_su_error_cuenta(scripts_dir):
    failed = SimpleNamespace(isError=False, content=[SimpleNamespace(
        type="text", text='{"status": "error", "mode": "headless", "message": "NameError"}')])
    router = _FakeRouter(failed)
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": "import arcpy\nprint(arcpy.GetInstallInfo())\n", "script_id": "info", "server": "arcgispro",
        "save": True}))
    text = res["content"][0]["text"]
    assert router.calls[0][0] == "run_arcpy_code" and res["isError"] is True     # {status: error} es un fallo
    assert "ArcGIS Pro" in text and "atlasgeo_tool_template_arcgis" in text       # dice como hacerla tool
    assert not list(Path(scripts_dir).rglob("*.py"))


_METASHAPE_TOOL = ("class resumen_alineacion(object):\n    parameters = []\n\n"
                   "    def execute(self, ctx, params):\n        return {}\n")


def test_validate_metashape_tool_y_codigo_suelto(scripts_dir):
    import json as _json

    saved = {"saved": True, "tool_id": "atlasgeoai:resumen_alineacion", "path": "C:/perfil/tools/metashape/r.py",
             "card": {"name": "resumen_alineacion", "tool_id": "atlasgeoai:resumen_alineacion", "parameters": [],
                      "outputs": [], "run_with": "run_metashape_tool(tool='resumen_alineacion', params={...})"}}
    router = _FakeRouter(SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=_json.dumps(saved))]))
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": _METASHAPE_TOOL, "script_id": "resumen_alineacion", "server": "metashape", "save": True,
        "test_parameters": {"project": "C:/p.psx"}}))
    assert router.calls[0][0] == "save_atlasgeo_tool_metashape" and res["isError"] is False

    ok = SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text='{"stdout": "1"}')])
    router = _FakeRouter(ok)
    asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": "print(1)\n", "script_id": "suelto", "server": "metashape", "save": True}))
    name, args = router.calls[0]
    assert name == "run_metashape_code" and set(args) == {"code"}          # run_metashape_code no tiene `reason`


_RUSTGIS_TOOL = ("class contar(object):\n    parameters = [{'name': 'capa', 'kind': 'layer'}]\n\n"
                 "    def execute(self, ctx, params):\n        return ''\n")


def test_validate_rustgis_tool_y_codigo_suelto(scripts_dir):
    import json as _json

    saved = {"saved": True, "tool_id": "atlasgeoai:contar", "path": "C:/perfil/tools/rustgis/contar.py",
             "card": {"name": "contar", "tool_id": "atlasgeoai:contar", "parameters": [], "outputs": [],
                      "run_with": "run_rustgis_tool(tool='contar', params={...})"}}
    router = _FakeRouter(SimpleNamespace(isError=False, content=[SimpleNamespace(type="text", text=_json.dumps(saved))]))
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": _RUSTGIS_TOOL, "script_id": "contar", "server": "rustgis", "save": True,
        "test_parameters": {"capa": "C:/datos/puntos.geojson"}}))
    assert router.calls[0][0] == "save_atlasgeo_tool_rustgis" and res["isError"] is False

    router = _FakeRouter(None)               # RustGIS no ejecuta codigo suelto: no se guarda ni se le envia
    res = asyncio.run(lt._handle_validate_script(router, _sandbox(), None, {
        "script": "print(1)\n", "script_id": "suelto", "server": "rustgis", "save": True}))
    assert res["isError"] is True and "no es una tool" in res["content"][0]["text"] and router.calls == []


def test_buscar_en_cerebro_antepone_lo_reutilizable_y_filtra_por_tipo(tmp_path, monkeypatch):
    import asyncio
    import json as _json

    from atlasgeo_ai.brain import brain as brain_mod
    from atlasgeo_ai.gateway import local_tools as lt

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    brain_mod.clear_brain_cache()
    b = brain_mod.get_brain()
    for i in range(3):                       # como en la prueba real: corridas con las mismas palabras del script
        b.add("job", f"gee_ndvi_ndwi_sentinel_ago_{i}", summary=f"NDVI, NDWI y RGB de Sentinel-2 agosto, corrida {i}")
    b.add("script", "Mios/Analisis/indices", summary="NDVI, NDWI y RGB de Sentinel-2 de una fecha sin nubes")
    res = _json.loads(asyncio.run(lt._handle_brain_search({"query": "ndvi ndwi sentinel", "limit": 2, "brain": "learning"}))["content"][0]["text"])
    assert res["resultados"][0]["tipo"] == "script"
    solo = _json.loads(asyncio.run(lt._handle_brain_search({"query": "ndvi", "tipos": ["script"], "brain": "learning"}))["content"][0]["text"])
    assert [r["tipo"] for r in solo["resultados"]] == ["script"]
    brain_mod.clear_brain_cache()
