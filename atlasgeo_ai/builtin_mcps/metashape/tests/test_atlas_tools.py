# ==============================================================================
# SCRIPT_ID: metashape_atlas_tools_tests
# DESCRIPTION: Tools de AtlasGeo-AI para Metashape (sin Metashape real): regla de carga, parametros (defecto, tipos,
#   booleanos escritos), escritura del proyecto solo si la tool lo declara, y guardado/ejecucion del lado del
#   servidor (validacion sin ventana con el proyecto en solo lectura, ficha, menu de la ventana, solo el gateway).
# INPUTS: {}
# OUTPUTS: {"asserts": "atlasgeo_metashape.atlas_tools y ops.tools"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json

import pytest

from atlasgeo_ai.builtin_mcps.metashape import server
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import atlas_tools as A
from atlasgeo_ai.builtin_mcps.metashape.ops import tools as T

CODE = T.template().replace("nombre_de_la_tool", "resumen_alineacion")
REPORT = {"status": "ok", "name": "resumen_alineacion", "display_name": "Resumen", "description": "Camaras",
          "parameters": [{"name": "min_aligned_pct", "type": "float", "optional": True}], "result": {"ok": True}}


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    return tmp_path / "perfil" / "tools" / "metashape"


def test_regla_de_carga_y_parametros(tmp_path):
    (tmp_path / "resumen_alineacion.py").write_text(CODE, encoding="utf-8")
    (tmp_path / "sin_execute.py").write_text("class sin_execute(object):\n    parameters = []\n", encoding="utf-8")
    (tmp_path / "mal_tipo.py").write_text("class mal_tipo(object):\n    parameters = [{'name': 'x', 'type': 'lista'}]\n"
                                          "    def execute(self, ctx, params):\n        pass\n", encoding="utf-8")
    tools, errors = A.load_tools(tmp_path)
    assert [t.__name__ for t in tools] == ["resumen_alineacion"] and set(errors) == {"sin_execute.py", "mal_tipo.py"}
    tool = tools[0]
    assert A.resolve_params(tool, {}) == ({"min_aligned_pct": 80.0}, None)                  # valor por defecto
    assert A.resolve_params(tool, {"min_aligned_pct": "95"})[0] == {"min_aligned_pct": 95.0}  # texto del menu
    assert "debe ser float" in A.resolve_params(tool, {"min_aligned_pct": "abc"})[1]
    assert "sobran ['otro']" in A.resolve_params(tool, {"otro": 1})[1]
    assert A.writes(tool) is False and A.writes(type("t", (), {})) is True
    assert not (tmp_path / "__pycache__").exists()


def test_booleanos_escritos_como_texto():
    assert A._cast("False", "bool") is False and A._cast("si", "bool") is True and A._cast(True, "bool") is True
    with pytest.raises(ValueError):
        A._cast("quizas", "bool")


def _manager(monkeypatch, report, connected=False):
    calls = []

    def call(op, params=None, **kw):
        calls.append((op, params, kw))
        return report if op == "validate_atlas_tool" else {"tools": ["resumen_alineacion"], "errors": {}}

    monkeypatch.setattr(T.manager, "call", call)
    monkeypatch.setattr(T.manager.SESSION, "mode", lambda: "conectado" if connected else T.manager.MODE_NONE)
    return calls


def test_guardar_valida_sin_ventana_y_en_solo_lectura(perfil, monkeypatch):
    calls = _manager(monkeypatch, REPORT)
    out = T.save_impl("resumen_alineacion", CODE, {"project": "C:/p.psx", "chunk": "vuelo", "min_aligned_pct": 90})
    op, params, kw = calls[0]
    assert out["saved"] is True and op == "validate_atlas_tool" and kw["target"] == "headless"
    assert kw["project"] == "C:/p.psx" and kw["chunk"] == "vuelo" and params["params"] == {"min_aligned_pct": 90}
    assert "metashape_menu" not in out and len(calls) == 1                       # sin ventana no hay menu
    card = json.loads((perfil / "resumen_alineacion.json").read_text(encoding="utf-8"))
    assert card["run_tool"] == "run_metashape_tool" and card["tool_id"] == "atlasgeoai:resumen_alineacion"
    assert "overwrite" in T.save_impl("resumen_alineacion", CODE, {})["error"]
    calls = _manager(monkeypatch, REPORT, connected=True)
    out = T.save_impl("resumen_alineacion", CODE, {}, overwrite=True)
    assert calls[-1][0] == "refresh_atlas_menu" and calls[-1][2]["target"] == "live" and out["metashape_menu"]


def test_una_tool_que_falla_no_se_instala(perfil, monkeypatch):
    _manager(monkeypatch, {"error": "AttributeError: 'Chunk' object has no attribute 'camaras'"})
    out = T.save_impl("resumen_alineacion", CODE, {})
    assert out["saved"] is False and "camaras" in out["error"] and not perfil.exists()
    assert "run_metashape_code" in T.name_problem("suelto", "print(1)")


def test_solo_el_gateway_guarda_y_ejecutar_una_tool_inexistente(perfil, monkeypatch):
    from atlasgeo_ai.tools import internal_call

    monkeypatch.setenv(internal_call.KEY_ENV, "clave")
    out = asyncio.run(server.save_atlasgeo_tool_metashape(CODE, "resumen_alineacion", {}, reason="gateway: yo"))
    assert out["saved"] is False and "validate_script" in out["error"]
    _manager(monkeypatch, REPORT)
    signed = internal_call.sign(CODE, "validate_script guarda una tool")
    assert asyncio.run(server.save_atlasgeo_tool_metashape(CODE, "resumen_alineacion", {}, reason=signed))["saved"]
    assert "No existe la tool" in asyncio.run(server.run_metashape_tool("otra"))["error"]


def test_abrir_en_solo_lectura_ignora_el_bloqueo():
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.dispatch import open_document

    calls = []

    class Doc:
        def open(self, path, **kw):
            calls.append(kw)

    open_document(Doc(), "C:/p.psx", read_only=True)       # validar o abrir de solo lectura: no choca con tu ventana
    open_document(Doc(), "C:/p.psx", read_only=False)      # para escribir se respeta el bloqueo
    assert calls == [{"read_only": True, "ignore_lock": True}, {"read_only": False, "ignore_lock": False}]


def test_el_grupo_son_submenus_de_tools(perfil, monkeypatch):
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import atlas_tools

    class agrupada:
        group = "Fotogrametria"

    assert atlas_tools.menu_group(agrupada) == "Fotogrametria" and atlas_tools.menu_group(object) == ""
    _manager(monkeypatch, {**REPORT, "group": "Fotogrametria/Calidad"})
    out = T.save_impl("resumen_alineacion", CODE, {})
    assert out["saved"] is False and "un solo nivel" in out["error"]
