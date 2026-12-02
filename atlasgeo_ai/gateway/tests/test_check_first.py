# ==============================================================================
# SCRIPT_ID: gateway_check_first_tests
# DESCRIPTION: El protocolo Check-First se APLICA por codigo: programar (run_qgis_code,
#   run_idl_code, validate_script) se rechaza hasta consultar lo existente.
# INPUTS: {}
# OUTPUTS: {"asserts": "bloqueo, ventana, descripcion, desactivacion"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging

from mcp.types import Tool

from atlasgeo_ai.gateway import check_first as cf
from atlasgeo_ai.gateway.router import Router


def _router() -> Router:
    r = Router(logging.getLogger("t"))

    async def ok(args):
        return {"isError": False, "content": [{"type": "text", "text": "ok"}]}

    for name in ("run_qgis_code", "find_tool_for_task", "list_skills", "run_generated_script"):
        r.register_local(Tool(name=name, description=f"{name} original", inputSchema={"type": "object"}), ok)
    return r


def test_programar_sin_consultar_es_rechazado_con_instrucciones():
    r = _router()
    res = asyncio.run(r.call_tool("run_qgis_code", {"code": "print(1)"}))
    assert res["isError"] and "CHECK-FIRST" in res["content"][0]["text"]
    assert "find_tool_for_task" in res["content"][0]["text"]


def test_tras_consultar_se_permite_programar():
    r = _router()
    asyncio.run(r.call_tool("find_tool_for_task", {"query": "ndvi"}))
    res = asyncio.run(r.call_tool("run_qgis_code", {"code": "print(1)"}))
    assert not res["isError"]


def test_ejecutar_un_script_guardado_no_esta_bloqueado():
    r = _router()
    assert not asyncio.run(r.call_tool("run_generated_script", {"script_id": "x"}))["isError"]


def test_la_ventana_expira(monkeypatch):
    r = _router()
    asyncio.run(r.call_tool("list_skills", {}))
    monkeypatch.setenv("ATLASGEO_CHECK_FIRST_TTL", "30")
    r.check_first._last_discovery -= 31          # la consulta fue hace mas de la ventana
    assert asyncio.run(r.call_tool("run_qgis_code", {"code": "1"}))["isError"]


def test_las_tools_que_programan_anuncian_ultimo_recurso():
    r = _router()
    schemas = {t.name: t.description for t in r.list_tools()}
    assert "ÚLTIMO RECURSO" in schemas["run_qgis_code"]
    assert "ÚLTIMO RECURSO" not in schemas["find_tool_for_task"]


def test_se_puede_desactivar_con_la_variable_de_entorno(monkeypatch):
    monkeypatch.setenv("ATLASGEO_CHECK_FIRST", "0")
    r = _router()
    assert not asyncio.run(r.call_tool("run_qgis_code", {"code": "1"}))["isError"]
    assert cf.CheckFirst().block_message("run_qgis_code") is None


def test_bloqueo_de_gee_run_code_dice_que_vuelva_a_llamar_y_no_cambie_de_software():
    msg = cf.CheckFirst().block_message("gee_run_code")
    assert msg and "VUELVE A LLAMAR" in msg and "NO cambies a QGIS" in msg
    assert "ÚLTIMO RECURSO" not in cf.CheckFirst.describe("gee_run_code", "EJECUTA codigo")


def test_paso_de_codigo_de_una_receta_no_pasa_por_check_first():
    from atlasgeo_ai.tools.recipe_runner import RUNNING

    async def paso():
        RUNNING.set("Mi receta")                 # el runner lo fija al lanzar la receta que aprobo el usuario
        return await _router().call_tool("run_qgis_code", {"code": "print(1)"})

    assert not asyncio.run(paso())["isError"]
    assert asyncio.run(_router().call_tool("run_qgis_code", {"code": "print(1)"}))["isError"]   # fuera de una receta


def test_una_accion_del_usuario_no_pasa_por_las_reglas_del_llm():
    # Importar una tool desde la CLI/WebUI la lanza el usuario: sin consulta previa ni workspace, la misma herramienta.
    r = _router()
    res = asyncio.run(r.call_local("run_qgis_code", {"code": "print(1)"}))
    assert not res["isError"] and res["content"][0]["text"] == "ok"
    assert asyncio.run(r.call_local("no_existe", {}))["isError"] is True
