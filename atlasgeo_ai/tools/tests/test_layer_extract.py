# ==============================================================================
# SCRIPT_ID: layer_extract_tests
# DESCRIPTION: Extraccion de un subconjunto de una base registrada a un GeoPackage del workspace (filtro por atributo
#   y espacial, nombre de salida, UTM del workspace) por el modulo, la tool `db_extract_layer` y la CLI; y lectura de
#   la firma de los comandos de RustGIS para el formulario del editor de workflows.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/layer_extract.py, gateway db_extract_layer, CLI extract, workflow_catalog"}
# DEPENDENCIES: [pytest, geopandas, shapely]
# EPSG_TARGET: 4326 (datos) -> 32718 (workspace)
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import box

from atlasgeo_ai.tools import layer_extract


@pytest.fixture()
def base(tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import spatial

    db = tmp_path / "global.gpkg"
    gpd.GeoDataFrame({"distrito": ["Oxapampa", "Villa Rica", "Huancabamba"]},
                     geometry=[box(-75.5, -10.6, -75.3, -10.5), box(-75.3, -10.9, -75.1, -10.7),
                               box(-75.6, -10.5, -75.4, -10.3)], crs="EPSG:4326").to_file(db, layer="distritos")
    monkeypatch.setattr(spatial, "resolve_db_path", lambda name: str(db))
    ws = tmp_path / "ws"
    ws.mkdir()
    return {"name": "ws1", "path": str(ws), "epsg": 32718}


def test_filtro_por_atributo_y_espacial(base, tmp_path):
    res = asyncio.run(layer_extract.extract("spatial_db", "global", "distritos", base,
                                            where="distrito = 'Oxapampa'"))
    assert Path(res["path"]) == Path(base["path"]) / "outputs" / "distritos.gpkg"
    assert res["features"] == 1 and res["epsg"] == 32718
    aoi = tmp_path / "aoi.geojson"
    gpd.GeoDataFrame(geometry=[box(-75.55, -10.55, -75.35, -10.45)], crs="EPSG:4326").to_file(aoi)
    res = asyncio.run(layer_extract.extract("spatial_db", "global", "distritos", base, intersects=str(aoi),
                                            output=Path(base["path"]) / "outputs" / "zona.gpkg"))
    assert sorted(gpd.read_file(res["path"])["distrito"]) == ["Huancabamba", "Oxapampa"]
    with pytest.raises(layer_extract.ExtractError, match="ninguna entidad"):
        asyncio.run(layer_extract.extract("spatial_db", "global", "distritos", base, where="distrito = 'Nada'"))
    with pytest.raises(layer_extract.ExtractError, match="origen desconocido"):
        asyncio.run(layer_extract.extract("otra", "global", "distritos", base))


def test_no_reemplaza_una_extraccion_anterior_sin_confirmar(base):
    """Una segunda extraccion con otro filtro no pisa en silencio la anterior: hace falta replace=True."""
    first = asyncio.run(layer_extract.extract("spatial_db", "global", "distritos", base, where="distrito = 'Oxapampa'"))
    with pytest.raises(layer_extract.ExtractError, match="ya existe"):
        asyncio.run(layer_extract.extract("spatial_db", "global", "distritos", base))
    assert gpd.read_file(first["path"])["distrito"].tolist() == ["Oxapampa"]
    res = asyncio.run(layer_extract.extract("spatial_db", "global", "distritos", base, replace=True))
    assert res["features"] == 3



def test_vista_previa_para_el_mapa_solo_lo_visible_y_con_limite(base, tmp_path):
    res = asyncio.run(layer_extract.preview("spatial_db", "global", "distritos", bbox=[-75.55, -10.55, -75.35, -10.45]))
    assert sorted(f["properties"]["distrito"] for f in res["geojson"]["features"]) == ["Huancabamba", "Oxapampa"]
    assert res["truncated"] is False and not any(tmp_path.joinpath("ws", "outputs").glob("*"))   # no escribe nada
    res = asyncio.run(layer_extract.preview("spatial_db", "global", "distritos", limit=2))
    assert res["features"] == 2 and res["truncated"] is True
    res = asyncio.run(layer_extract.preview("spatial_db", "global", "distritos", where="distrito = 'Villa Rica'"))
    assert res["features"] == 1


def test_tool_del_gateway_y_cli(base, monkeypatch, capsys):
    from atlasgeo_ai.commands import db_cmd
    from atlasgeo_ai.gateway import local_tools, pathguard, workspace

    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws1")
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: {"ws1": Path(base["path"])})
    monkeypatch.setattr(workspace, "read_workspace_meta", lambda root: {"epsg": 32718})
    res = asyncio.run(local_tools._handle_db_extract_layer(
        {"source": "spatial_db", "db": "global", "table": "distritos", "where": "distrito = 'Villa Rica'",
         "output_name": "villa rica"}))
    data = json.loads(res["content"][0]["text"])
    assert data["features"] == 1 and Path(data["path"]).name == "villa_rica.gpkg" and data["epsg"] == 32718
    db_cmd.spatialite_extract(SimpleNamespace(alias="global", tabla="distritos", where="", intersects="",
                                              workspace="ws1", nombre="", reemplazar=False))
    assert "3 entidades" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="no existe el workspace"):
        db_cmd.spatialite_extract(SimpleNamespace(alias="global", tabla="distritos", where="", intersects="",
                                                  workspace="otro", nombre="", reemplazar=False))


def test_firma_de_comandos_de_rustgis():
    from atlasgeo_ai.gateway import workflow_catalog

    params = {p["name"]: p for p in workflow_catalog._command_params(
        "share.exportLayer", '{"layer"?, "path": "*.geojson|*.gpkg"}')}
    assert params["layer"]["input"] and not params["layer"]["required"]
    assert params["path"]["output"] and params["path"]["required"]
    params = {p["name"]: p for p in workflow_catalog._command_params(
        "layer.addData", '{"path": string, "name"?: string, "stream"?: bool, "mode"?: "a"|"b" (note, with, commas)}')}
    assert params["path"]["input"] and params["stream"]["type"] == "boolean"
    assert params["mode"]["choices"] == ["a", "b"] and params["mode"]["description"] == "note, with, commas"
    payload = {"commands": [{"id": "share.exportLayer", "params": '{"layer"?, "path": "*.gpkg"}'}]}
    assert [p["name"] for p in workflow_catalog.normalize_details("rustgis_run_command", payload,
                                                                  "share.exportLayer")] == ["layer", "path"]
    cat = workflow_catalog.catalog(SimpleNamespace(routes={"load_layers": "qgis"}, _schemas={}))
    assert cat["servers"][0]["tools"][0]["list_items"] == {"items": ["path", "name"]}
