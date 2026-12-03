"""Estandar de la ficha de una tool de la caja AtlasGeo-AI: descripcion, tags y version se leen del codigo sin
ejecutarlo, en el lugar natural de cada programa; lo que declara el usuario manda y AtlasGeo solo completa."""
from __future__ import annotations

import json

import pytest

from atlasgeo_ai.tools import tool_metadata, tool_registry

QGIS = '''import processing
from qgis.core import QgsProcessingAlgorithm


class area_ha(QgsProcessingAlgorithm):
    VERSION = "2.1"

    def name(self):
        return "area_ha"

    def shortHelpString(self):
        return self.tr("Area   en hectareas de cada poligono.")

    def tags(self):
        return ["Area", "hectareas", "area"]

    def processAlgorithm(self, parameters, context, feedback):
        processing.run("native:buffer", {})
        processing.run("native:fieldcalculator", {})
'''

ARCGIS = '''import arcpy


class ranking(object):
    def __init__(self):
        self.label = "Ranking"
        self.description = "Ordena por un campo numerico."
        self.tags = ["ranking", "orden"]
        self.version = 3

    def execute(self, parameters, messages):
        arcpy.management.CopyFeatures("a", "b")
        arcpy.analysis.Buffer("a", "b", "1")
'''

LITERAL = '''class conteo:
    label = "Conteo"
    description = "Cuenta entidades por campo."
    tags = ["conteo", "frecuencia"]
    parameters = [{"name": "capa", "kind": "vectorLayer", "label": "Capa"}]

    def execute(self, ctx, params):
        return {}
'''


@pytest.mark.parametrize("code,name,expected", [
    (QGIS, "area_ha", {"description": "Area en hectareas de cada poligono.", "tags": ["area", "hectareas"],
                       "version": "2.1"}),
    (ARCGIS, "ranking", {"description": "Ordena por un campo numerico.", "tags": ["ranking", "orden"], "version": "3"}),
    (LITERAL, "conteo", {"description": "Cuenta entidades por campo.", "tags": ["conteo", "frecuencia"],
                         "version": ""}),
])
def test_lee_descripcion_tags_y_version_en_cada_programa(code, name, expected):
    assert tool_metadata.read(code, name) == expected


def test_lo_que_no_es_literal_o_no_se_declara_queda_vacio():
    code = "class t:\n    tags = obtener()\n    def execute(self, ctx, params):\n        return {}\n"
    assert tool_metadata.read(code, "t") == {"description": "", "tags": [], "version": ""}
    assert tool_metadata.read("no es python (", "t") == {"description": "", "tags": [], "version": ""}


def test_las_operaciones_omiten_utilidades_comunes():
    assert tool_metadata.operations(QGIS) == ["native:buffer"]
    assert tool_metadata.operations(ARCGIS) == ["analysis.buffer"]


@pytest.fixture()
def caja(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    folder = tmp_path / "tools" / "arcgispro"
    folder.mkdir(parents=True)

    def instalar(code: str, card_description: str = "Descripcion vieja de la ficha") -> dict:
        (folder / "ranking.py").write_text(code, encoding="utf-8")
        card = {"tool_id": "atlasgeoai:ranking", "name": "ranking", "server": "arcgispro",
                "description": card_description, "run_with": "run_arcpy_tool(tool_name='ranking')",
                "parameters": [{"name": "in_features", "description": "Capa de entrada"},
                               {"name": "value_field", "description": ""}],
                "outputs": [{"name": "out_features"}]}
        (folder / "ranking.json").write_text(json.dumps(card), encoding="utf-8")
        return tool_registry.find("ranking")

    return instalar


def test_la_ficha_del_cerebro_toma_lo_del_codigo_y_no_lo_reescribe(caja):
    ref = tool_registry.brain_reference(caja(ARCGIS))
    assert ref.summary == "Ordena por un campo numerico."           # el codigo (editable a mano) manda sobre el .json
    assert ref.keywords == ("ranking", "orden")                     # tags del usuario: sin agregar deducidos
    assert ref.params == ("in_features", "value_field")             # entradas: solo nombres, para pasarlos tal cual
    assert ("Parametros", "in_features (Capa de entrada); value_field") in ref.details
    assert ("Version", "3") in ref.details and ref.meta["tags_source"] == "usuario"


def test_sin_tags_del_usuario_completa_con_lo_que_hace_el_codigo(caja):
    code = ARCGIS.replace('        self.tags = ["ranking", "orden"]\n', "").replace(
        '        self.description = "Ordena por un campo numerico."\n', "")
    ref = tool_registry.brain_reference(caja(code))
    assert ref.summary == "Descripcion vieja de la ficha"
    assert ref.keywords == ("analysis.buffer",) and ref.meta["tags_source"] == "codigo"
    assert any(label == "Tags" and "deducidos" in value for label, value in ref.details)
