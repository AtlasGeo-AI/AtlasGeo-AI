"""Simbologia de ArcGIS Pro: validacion de lo que pide el LLM, traduccion a los enums del SDK y aviso si el add-in
abierto es anterior a la funcion."""

from __future__ import annotations

import asyncio

import pytest

from arcgis_mcp import server, symbology


@pytest.fixture
def bridge(monkeypatch):
    """Pro abierto con el add-in de la version indicada; devuelve las acciones que se le enviaron."""
    sent: list = []

    def open_pro(version="1.10.0"):
        monkeypatch.setattr(server.live_bridge, "heartbeat",
                            lambda pid=None: {"pid": 111, "bridge_version": version})
        monkeypatch.setattr(server.live_bridge, "submit_action",
                            lambda action, payload, pid=None, **k: sent.append((action, payload)) or "r1")
        monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})
        return sent

    return open_pro


def test_graduados_traduce_el_metodo_y_los_cortes(bridge):
    sent = bridge()
    out = asyncio.run(server.set_layer_symbology(layer="Distritos", mode="graduated", field="poblacion",
                                                 method="quantile", breaks=[100, 500, 2000], color_ramp="Yellow to Red"))
    assert out["status"] == "ok"
    action, payload = sent[0]
    assert action == "set_symbology"
    assert payload["method"] == "Quantile" and payload["breaks"] == [100.0, 500.0, 2000.0]
    assert payload["color_ramp"] == "Yellow to Red" and payload["mode"] == "graduated"


def test_valores_unicos_sin_colores_usa_la_rampa(bridge):
    sent = bridge()
    asyncio.run(server.set_layer_symbology(layer="Cobertura", field="clase", colors=[[255, 255, 0], [0, 128, 0]]))
    payload = sent[0][1]
    assert payload["mode"] == "unique_values" and payload["colors"] == [[255, 255, 0], [0, 128, 0]]
    assert "method" not in payload


def test_raster_stretch_traduce_el_estiramiento(bridge):
    sent = bridge()
    out = asyncio.run(server.set_raster_symbology(layer="DEM", bands=[1], stretch_type="percent_clip",
                                                  min_percent=2, max_percent=2, color_ramp="Elevation #1"))
    assert out["status"] == "ok"
    action, payload = sent[0]
    assert action == "set_raster_symbology"
    assert payload["stretch_type"] == "PercentMinimumMaximum" and payload["bands"] == [1]


def test_raster_classify_y_valores_unicos(bridge):
    sent = bridge()
    asyncio.run(server.set_raster_symbology(layer="NDVI", mode="classify", classes=4, method="equal_interval"))
    asyncio.run(server.set_raster_symbology(layer="Clases", mode="unique_values", value_colors={"1": [0, 100, 0]}))
    assert sent[0][1]["method"] == "EqualInterval" and sent[0][1]["classes"] == 4
    assert sent[1][1]["value_colors"] == {"1": [0, 100, 0]}


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"mode": "rgb", "bands": [4, 3]}, "bands"),
    ({"mode": "rgb", "color_ramp": "Elevation #1"}, "no usa rampa"),
    ({"mode": "classify", "breaks": [10, 5]}, "creciente"),
    ({"mode": "classify", "stretch_type": "percent_clip"}, "solo aplican a stretch"),
    ({"mode": "stretch", "min_percent": 60}, "min_percent"),
    ({"mode": "stretch", "colors": [[0, 0, 0]]}, "al menos 2"),
    ({"mode": "hillshade"}, "mode debe ser"),
])
def test_raster_rechaza_peticiones_invalidas_sin_tocar_pro(bridge, kwargs, message):
    sent = bridge()
    out = asyncio.run(server.set_raster_symbology(layer="R", **kwargs))
    assert out["error_type"] == "InvalidSymbology" and message in out["message"]
    assert sent == []


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"mode": "graduated"}, "necesita field"),
    ({"mode": "graduated", "field": "x", "method": "jenks"}, "method debe ser"),
    ({"mode": "graduated", "field": "x", "classes": 40}, "classes"),
    ({"field": "x", "fill_color": [300, 0, 0]}, "fill_color"),
    ({"mode": "single", "field_colors": {"a": [1, 2, 3]}}, "field_colors"),
])
def test_vector_rechaza_peticiones_invalidas(bridge, kwargs, message):
    sent = bridge()
    out = asyncio.run(server.set_layer_symbology(layer="V", **kwargs))
    assert out["error_type"] == "InvalidSymbology" and message in out["message"]
    assert sent == []


def test_add_in_anterior_avisa_en_vez_de_enviar(bridge):
    sent = bridge("1.9.0")
    out = asyncio.run(server.set_raster_symbology(layer="DEM"))
    assert out["error_type"] == "BridgeOutdated" and "1.10.0" in out["message"]
    graduated = asyncio.run(server.set_layer_symbology(layer="V", mode="graduated", field="x"))
    assert graduated["error_type"] == "BridgeOutdated"
    assert sent == []


def test_add_in_anterior_sigue_haciendo_lo_que_ya_sabia(bridge):
    sent = bridge("1.9.0")
    out = asyncio.run(server.set_layer_symbology(layer="V", field="tipo", field_colors={"A": [255, 0, 0]}))
    assert out["status"] == "ok" and sent[0][1]["mode"] == "unique_values"


def test_los_nombres_de_opciones_son_enums_del_sdk():
    """Los valores que recibe el add-in son nombres de RasterStretchType y ClassificationMethod de ArcGIS Pro."""
    module = (server.Path(server.__file__).resolve().parents[1] / "addin" / "Module1.cs").read_text(encoding="utf-8")
    assert "ParseOption<RasterStretchType>" in module and "ParseOption<ClassificationMethod>" in module
    assert set(symbology.CLASSIFICATION_METHODS.values()) <= {
        "NaturalBreaks", "Quantile", "EqualInterval", "GeometricalInterval", "StandardDeviation"}
