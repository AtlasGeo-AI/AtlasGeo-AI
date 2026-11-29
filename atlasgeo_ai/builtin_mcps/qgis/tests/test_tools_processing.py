# ==============================================================================
# SCRIPT_ID: qgis_tools_processing_tests
# DESCRIPTION: run_processing: carga de salidas, guarda de rutas, unidades en grados, recorte enorme y orden de busqueda.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest
from qgis_testkit import Q, run

def test_run_processing_carga_las_salidas_en_el_proyecto(monkeypatch, tmp_path):
    out = tmp_path / "ndvi.tif"
    out.write_bytes(b"x")
    calls = []

    async def fake_send(cmd, params=None):
        calls.append(cmd)
        if cmd == "run_processing":
            return {"algorithm": "gdal:rastercalculator", "output": {"OUTPUT": str(out), "NOTA": "texto"}}
        return {"status": "success", "layer_id": "lyr_1", "name": params["name"]}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    res = run(Q.server.run_processing("gdal:rastercalculator", {"EXPRESSION": "A"}))
    assert res["loaded_layers"][0]["layer_id"] == "lyr_1"
    assert calls == ["run_processing", "load_layer_from_path"]
    calls.clear()
    res = run(Q.server.run_processing("gdal:rastercalculator", {}, load_outputs=False))
    assert "loaded_layers" not in res and calls == ["run_processing"]


def test_run_processing_rechaza_salidas_fuera_del_workspace(monkeypatch, ws, tmp_path):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        return {"algorithm": "native:buffer", "output": {}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    with pytest.raises(RuntimeError, match="fuera de los workspaces"):
        run(Q.server.run_processing("native:buffer", {"INPUT": "a", "OUTPUT": str(tmp_path / "otro" / "x.gpkg")}))
    assert sent == []                                              # nunca llego a QGIS


def test_run_processing_crea_la_carpeta_y_detecta_salida_no_creada(monkeypatch, ws):
    out = ws / "nueva" / "carpeta" / "r.tif"

    async def fake_send(cmd, params=None):
        return {"algorithm": "gdal:cliprasterbyextent", "output": {"OUTPUT": str(out)}}   # dice exito, no escribe

    monkeypatch.setattr(Q.connection, "send", fake_send)
    with pytest.raises(RuntimeError, match="NO creo la salida"):
        run(Q.server.run_processing("gdal:cliprasterbyextent", {"INPUT": "a", "OUTPUT": str(out)}))
    assert out.parent.is_dir()                                     # la carpeta de salida si se creo


def test_run_processing_deja_pasar_temporales_y_salidas_validas(monkeypatch, ws):
    async def fake_send(cmd, params=None):
        return {"algorithm": "native:buffer", "output": {"OUTPUT": "Buffered_x"}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    for value in ("TEMPORARY_OUTPUT", "memory:", "postgres:dbname=x"):
        assert run(Q.server.run_processing("native:buffer", {"INPUT": "a", "OUTPUT": value}, load_outputs=False))["output"]


def _crs_send(sent, geographic):
    async def fake_send(cmd, params=None):
        sent.append(cmd)
        if cmd == "run_qgis_code":
            return {"result": {"authid": "EPSG:4326" if geographic else "EPSG:32718", "geographic": geographic}}
        return {"algorithm": "native:buffer", "output": {"OUTPUT": "Buffered_1"}}
    return fake_send


def test_buffer_en_grados_se_rechaza_y_en_metros_pasa(monkeypatch):
    sent = []
    monkeypatch.setattr(Q.connection, "send", _crs_send(sent, geographic=True))
    with pytest.raises(RuntimeError, match="GRADOS"):
        run(Q.server.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 1000, "OUTPUT": "TEMPORARY_OUTPUT"}))
    assert "run_processing" not in sent
    # distancia pequena (grados plausibles), confirmacion explicita o CRS proyectado: pasan
    assert run(Q.server.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 0.01}, load_outputs=False))["output"]
    assert run(Q.server.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 1000}, load_outputs=False, confirm_geographic=True))["output"]
    monkeypatch.setattr(Q.connection, "send", _crs_send(sent, geographic=False))
    assert run(Q.server.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 1000}, load_outputs=False))["output"]


def test_busqueda_pone_los_algoritmos_nativos_primero(monkeypatch):
    async def fake_send(cmd, params=None):
        return [{"id": "gdal:buffervectors"}, {"id": "grass:v.buffer"}, {"id": "native:buffer"}, {"id": "qgis:variabledistancebuffer"}]

    monkeypatch.setattr(Q.connection, "send", fake_send)
    ids = [a["id"] for a in run(Q.server.search_geoprocessing_tools("buffer"))]
    assert ids == ["native:buffer", "qgis:variabledistancebuffer", "gdal:buffervectors", "grass:v.buffer"]


def test_recorte_con_mascara_enorme_se_rechaza_antes_de_ejecutar(monkeypatch, ws):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        if cmd == "run_qgis_code":
            return {"result": {"estimate": {"width": 100000, "height": 100000, "gb": 37.2}}}
        return {"algorithm": "gdal:cliprasterbymasklayer", "output": {}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    params = {"INPUT": "ndvi_1", "MASK": "distritos_1", "CROP_TO_CUTLINE": True, "OUTPUT": str(ws / "c.tif")}
    with pytest.raises(RuntimeError, match="Recorte rechazado"):
        run(Q.server.run_processing("gdal:cliprasterbymasklayer", params))


def test_prefer_native_ordena_por_proveedor_y_tolera_entradas_raras():
    res = [{"id": "gdal:buffervectors"}, {"id": "grass:v.buffer"}, {"id": "native:buffer"}, {"id": "otro:x"}, "no-dict"]
    ids = [a.get("id") if isinstance(a, dict) else a for a in Q.processing_guards.prefer_native(res)]
    assert ids[0] == "native:buffer" and ids.index("gdal:buffervectors") < ids.index("grass:v.buffer")
    assert Q.processing_guards.prefer_native({"error": "x"}) == {"error": "x"}


def test_formula_de_gdal_calc_sin_redirecciones_en_windows(monkeypatch):
    monkeypatch.setattr(Q.processing_guards.os, "name", "nt")
    with pytest.raises(RuntimeError, match="greater_equal"):
        Q.processing_guards.check_gdal_formula("gdal:rastercalculator", {"FORMULA": "(A<0)*1+(A>=0)*2"})
    Q.processing_guards.check_gdal_formula("gdal:rastercalculator", {"FORMULA": "1+greater_equal(A,0)"})
    Q.processing_guards.check_gdal_formula("native:rastercalc", {"FORMULA": "A<0"})       # otro algoritmo: no aplica
    monkeypatch.setattr(Q.processing_guards.os, "name", "posix")
    Q.processing_guards.check_gdal_formula("gdal:rastercalculator", {"FORMULA": "A<0"})  # fuera de Windows no aplica
