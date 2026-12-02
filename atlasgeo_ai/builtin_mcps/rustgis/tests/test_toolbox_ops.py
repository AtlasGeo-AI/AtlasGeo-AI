# ==============================================================================
# SCRIPT_ID: rustgis_toolbox_ops_tests
# DESCRIPTION: Guardar y reutilizar tools de RustGIS: que se reconozca una tool (y no una de Metashape), capas dadas
#   por ruta, validacion con rustgis-cli sin instalar, ficha, plugin.json regenerado y ejecucion sin ventana con
#   las capas resultado en la carpeta de salida. Las pruebas con RustGIS se saltan si no hay rustgis-cli.
# INPUTS: {}
# OUTPUTS: {"asserts": "builtin_mcps.rustgis.toolbox.ops"}
# DEPENDENCIES: [pytest, rustgis-cli opcional]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import json

import pytest

from atlasgeo_ai.builtin_mcps.rustgis.server import cli_path
from atlasgeo_ai.builtin_mcps.rustgis.toolbox import ops

PRIMEROS = '''
class primeros_puntos:
    label = "Primeros puntos"
    description = "Copia las N primeras entidades de una capa a una capa nueva."
    parameters = [
        {"name": "capa", "kind": "layer", "label": "Capa"},
        {"name": "n", "kind": "number", "label": "Cuantas", "default": 2},
    ]

    def execute(self, ctx, params):
        feats = ctx.features(params["capa"])[: int(params["n"])]
        return {"layers": [{"name": "primeros", "geojson": {"type": "FeatureCollection", "features": feats}}],
                "messages": [f"{len(feats)} copiadas"]}
'''

METASHAPE = ("class resumen:\n    parameters = [{'name': 'x', 'type': 'float'}]\n"
             "    def execute(self, ctx, params):\n        return {}\n")

needs_rustgis = pytest.mark.skipif(not cli_path(), reason="rustgis-cli no instalado")


@pytest.fixture
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    return tmp_path


@pytest.fixture
def puntos(tmp_path):
    path = tmp_path / "puntos.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"n": i}, "geometry": {"type": "Point", "coordinates": [-75.4 - i / 100, -10.6]}}
        for i in range(3)]}), encoding="utf-8")
    return path


def test_reconoce_una_tool_de_rustgis():
    assert ops.name_problem("primeros_puntos", PRIMEROS) is None
    assert "kind" in ops.name_problem("resumen", METASHAPE)           # parametros con `type`: es de Metashape
    assert "minusculas" in ops.name_problem("Mal-Nombre", PRIMEROS)


def test_capa_dada_por_ruta(puntos):
    parametros = [{"name": "capa", "type": "layer"}, {"name": "n", "type": "number"}]
    values, data = ops.prepare_inputs({"capa": str(puntos), "n": 1}, parametros)
    assert values == {"capa": "puntos", "n": 1} and data == [str(puntos)]
    assert ops.prepare_inputs({"capa": "Distritos"}, parametros) == ({"capa": "Distritos"}, [])
    with pytest.raises(ValueError, match="No existe el archivo de la capa 'capa'"):
        ops.prepare_inputs({"capa": str(puntos.parent / "no_existe.gpkg")}, parametros)


def test_ejecutar_sin_ventana_exige_carpeta_de_salida(perfil):
    assert "No existe la tool" in ops.run_standalone("nada", {}, None, 60)["error"]


@needs_rustgis
def test_guardar_y_reutilizar_con_rustgis(perfil, puntos):
    saved = ops.save_impl("primeros_puntos", PRIMEROS, {"capa": str(puntos)})
    assert saved["saved"] is True, saved
    assert saved["test_result"]["layers"] == [{"name": "primeros", "features": 2}]
    assert saved["card"]["rustgis_id"] == "plugin:atlasgeoai/primeros-puntos"
    manifest = json.loads((ops.tools_folder() / "plugin.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in manifest["tools"]] == ["primeros-puntos"]

    again = ops.save_impl("primeros_puntos", PRIMEROS, {"capa": str(puntos)})
    assert again["saved"] is False and "Ya existe" in again["error"]

    assert "output_dir" in ops.run_standalone("primeros_puntos", {"capa": str(puntos)}, None, 120)["error"]
    run = ops.run_standalone("primeros_puntos", {"capa": str(puntos), "n": 1}, str(perfil / "salida"), 120)
    assert run["status"] == "ok" and run["messages"] == ["1 copiadas"], run
    capa = json.loads(open(run["layers"][0]["path"], encoding="utf-8").read())
    assert len(capa["features"]) == 1


@needs_rustgis
def test_una_tool_que_falla_no_se_guarda(perfil, puntos):
    rota = PRIMEROS.replace("feats = ctx.features", "raise ValueError('sin datos'); feats = ctx.features")
    saved = ops.save_impl("primeros_puntos", rota, {"capa": str(puntos)})
    assert saved["saved"] is False and "sin datos" in saved["error"]
    assert not (ops.tools_folder() / "primeros_puntos.py").exists()


@needs_rustgis
def test_quitar_una_tool_regenera_el_plugin(perfil, puntos):
    from atlasgeo_ai.tools import tool_registry

    assert ops.save_impl("primeros_puntos", PRIMEROS, {"capa": str(puntos)})["saved"] is True
    res = tool_registry.remove("primeros_puntos", "rustgis")
    assert res["toolbox"]["tools"] == []
    manifest = json.loads((ops.tools_folder() / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["tools"] == []
