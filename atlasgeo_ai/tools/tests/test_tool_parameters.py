# ==============================================================================
# SCRIPT_ID: tools_tool_parameters_tests
# DESCRIPTION: Estandar de parametros de una tool: se leen del codigo sin ejecutarlo en QGIS (QgsProcessingParameter),
#   ArcGIS Pro (arcpy.Parameter), Metashape y RustGIS (lista `parameters`); las salidas no se piden; una tool sin
#   parametros vale; una cuyos parametros no se pueden leer no sigue el estandar y el gateway no la guarda.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools.tool_parameters, gateway._save_toolbox_tool"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json

import pytest

from atlasgeo_ai.tools import tool_parameters as tp

QGIS = '''
from qgis.core import QgsProcessingAlgorithm, QgsProcessingParameterFeatureSource, QgsProcessingParameterField
from qgis.core import QgsProcessingParameterNumber, QgsProcessingParameterFeatureSink

class Ayudante:
    pass

class AreaPoligonos(QgsProcessingAlgorithm):
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(self.INPUT, "Capa de poligonos"))
        self.addParameter(QgsProcessingParameterField("CAMPO", "Campo de clase", parentLayerParameterName=self.INPUT))
        self.addParameter(QgsProcessingParameterNumber("DEC", "Decimales", defaultValue=2))
        self.addParameter(QgsProcessingParameterFeatureSink(self.OUTPUT, "Salida"))
'''

ARCGIS = '''
import arcpy

class area_por_clase(object):
    def getParameterInfo(self):
        a = arcpy.Parameter(displayName="Capa", name="in_features", datatype="GPFeatureLayer",
                            parameterType="Required", direction="Input")
        b = arcpy.Parameter(displayName="Campo", name="class_field", datatype="Field",
                            parameterType="Optional", direction="Input")
        c = arcpy.Parameter(displayName="Salida", name="out_features", datatype="DEFeatureClass",
                            parameterType="Required", direction="Output")
        return [a, b, c]

    def execute(self, parameters, messages):
        pass
'''

RUSTGIS = ("class contar:\n    parameters = [{'name': 'capa', 'kind': 'layer'}, {'name': 'n', 'kind': 'number', "
           "'default': 2}]\n    def execute(self, ctx, params):\n        return ''\n")


def _row(p):
    return p["name"], p["label"], p["required"], p["data"]


def test_lee_los_parametros_de_cada_programa_sin_ejecutar():
    qgis = tp.read(QGIS, "area_poligonos")       # la clase de QGIS no se llama como el archivo: hereda del algoritmo
    assert [_row(p) for p in qgis] == [("INPUT", "Capa de poligonos", True, True), ("CAMPO", "Campo de clase", True, False),
                                       ("DEC", "Decimales", False, False)]         # la salida no se pide
    assert qgis[2]["default"] == 2
    assert [_row(p) for p in tp.read(ARCGIS, "area_por_clase")] == [
        ("in_features", "Capa", True, True), ("class_field", "Campo", False, False)]
    rust = tp.read(RUSTGIS, "contar")
    assert [_row(p) for p in rust] == [("capa", "capa", True, True), ("n", "n", False, False)] and rust[1]["default"] == 2


def test_sin_parametros_vale_y_lo_ilegible_no_sigue_el_estandar():
    assert tp.read("class sin_datos:\n    def getParameterInfo(self):\n        return []\n", "sin_datos") == []
    dinamico = ARCGIS.replace('name="in_features"', 'name=prefijo + "in"')
    with pytest.raises(tp.Unreadable):
        tp.read(dinamico, "area_por_clase")
    problem = tp.standard_problem(dinamico, "area_por_clase", "arcgispro")
    assert "forma estandar de arcgispro" in problem and "getParameterInfo" in problem
    assert "lista literal" in tp.standard_problem(RUSTGIS.replace("[{", "list([{").replace("}]", "}])"), "contar", "rustgis")
    assert tp.standard_problem(QGIS, "area_poligonos", "qgis") is None


def test_el_gateway_no_guarda_una_tool_fuera_del_estandar(tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import local_tools as lt

    class Router:
        calls = []

        async def call_tool(self, name, args):
            self.calls.append(name)

    router = Router()
    dinamico = RUSTGIS.replace("parameters = [", "parameters = construir() + [")
    res = asyncio.run(lt._save_toolbox_tool(router, None, "rustgis", dinamico, "contar", {}, None, None))
    report = json.loads(res["content"][0]["text"])
    assert res["isError"] and report["saved"] is False and "forma estandar de rustgis" in report["error"]
    assert router.calls == []                                     # ni siquiera se envio al programa


def test_el_nombre_del_archivo_coincide_con_la_tool():
    nueva = QGIS.replace("class AreaPoligonos", "class AreaPoligonos").replace(
        "    INPUT = \"INPUT\"", "    INPUT = \"INPUT\"\n\n    def name(self):\n        return \"area_poligonos\"", 1)
    assert tp.name_problem(nueva, "area_poligonos", "qgis") is None
    problem = tp.name_problem(nueva, "area_poligonos_34", "qgis")
    assert "name() devuelve 'area_poligonos'" in problem and "renombra el archivo a 'area_poligonos.py'" in problem
    assert tp.name_problem(RUSTGIS, "contar", "rustgis") is None
    assert "debe llamarse como el archivo (contar_2)" in tp.name_problem(RUSTGIS, "contar_2", "rustgis")
