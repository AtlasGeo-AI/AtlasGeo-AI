# ==============================================================================
# SCRIPT_ID: gee_workspace_assets_tests
# DESCRIPTION: Salida del GeoTIFF en el workspace, seleccion de una sola escena, serie de tiempo con una fila
#   por fecha y listado de assets del usuario (con un `ee` simulado, sin red).
# INPUTS: {}
# OUTPUTS: {"asserts": "el resultado cae en <workspace>/outputs/gee y no hay fechas duplicadas"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

pytest.importorskip("geopandas")

from atlasgeo_ai.builtin_mcps.gee import server as gs  # noqa: E402
from atlasgeo_ai.tools import gee_assets, gee_recipes  # noqa: E402


class _Filter:
    @staticmethod
    def inList(prop, ids):  # noqa: N802 - API de ee
        return ("inList", prop, ids)


class _Col:
    def __init__(self):
        self.calls: list = []

    def filter(self, f):
        self.calls.append(("filter", f))
        return self

    def sort(self, prop, asc=True):
        self.calls.append(("sort", prop, asc))
        return self

    def limit(self, n):
        self.calls.append(("limit", n))
        return self


def _p(cloud="CLOUDY_PIXEL_PERCENTAGE"):
    return {"kind": "optical", "id": "X", "cloud_prop": cloud}


def test_scene_ids_filtra_por_system_index():
    ee = SimpleNamespace(Filter=_Filter)
    col = _Col()
    ee.ImageCollection = lambda _id: SimpleNamespace(
        filterBounds=lambda g: SimpleNamespace(filterDate=lambda a, b: col)
    )
    gs._collection(ee, _p(cloud=None), None, "2026-08-01", "2026-09-01", None, "", ["A", "B"])
    assert ("filter", ("inList", "system:index", ["A", "B"])) in col.calls


def test_best_scene_ordena_por_nubes_y_toma_una():
    ee = SimpleNamespace(Filter=SimpleNamespace(lt=lambda *a: a, inList=_Filter.inList))
    col = _Col()
    ee.ImageCollection = lambda _id: SimpleNamespace(
        filterBounds=lambda g: SimpleNamespace(filterDate=lambda a, b: col)
    )
    gs._collection(ee, _p(), None, "2026-08-01", "2026-09-01", 22, "", None, True)
    assert ("sort", "CLOUDY_PIXEL_PERCENTAGE", True) in col.calls and ("limit", 1) in col.calls


def test_check_scene_ids():
    assert gs._check_scene_ids(None) == ([], None)
    assert gs._check_scene_ids("A") == (["A"], None)
    assert gs._check_scene_ids([" A ", "", "B"]) == (["A", "B"], None)
    assert gs._check_scene_ids(5)[1]


def test_serie_una_fila_por_fecha():
    rows = gs._per_date([("2026-08-14", 0.8), ("2026-08-07", 0.7), ("2026-08-14", 0.6)])
    assert [r["date"] for r in rows] == ["2026-08-07", "2026-08-14"]
    assert rows[1] == {"date": "2026-08-14", "value": 0.7, "scenes": 2}


def test_salida_por_defecto_en_el_workspace(tmp_path):
    ws = tmp_path / "Prueba2"
    out = gs._default_output("sentinel2", "ndvi", "2026-08-14", "2026-08-15", ws)
    assert Path(out) == ws / "outputs" / "gee" / "sentinel2_ndvi_2026-08-14_2026-08-15.tif"


def test_sin_workspace_no_se_descarga_nada_al_perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(gs, "_workspace_target", lambda *a, **k: None)
    bbox = [-75.5, -10.7, -75.3, -10.5]
    r = gs._composite_impl(bbox, "2026-08-01", "2026-09-01", "sentinel2", "ndvi", None, "median", 22, True, 10,
                           "", False, "")
    assert "workspace" in r["error"]
    fuera = str(tmp_path / "suelto" / "x.tif")                        # ruta explicita fuera de todo workspace
    r = gs._composite_impl(bbox, "2026-08-01", "2026-09-01", "sentinel2", "ndvi", None, "median", 22, True, 10,
                           fuera, False, "")
    assert "dentro de un workspace" in r["error"]
    assert not (tmp_path / "home" / "gee").exists()


def test_workspace_target_usa_el_de_la_sesion_y_nunca_uno_global(tmp_path, monkeypatch):
    root = tmp_path / "Prueba2"
    (root / "aoi").mkdir(parents=True)
    aoi = root / "aoi" / "a.geojson"
    aoi.write_text("{}")
    from atlasgeo_ai.tools.config_store import AtlasConfig

    monkeypatch.setattr(AtlasConfig, "list_workspaces", lambda self: {"Prueba2": {"path": str(root)}})
    assert gs._workspace_target(str(aoi)) == ("Prueba2", root)             # sin sesion: el que contiene el AOI
    assert gs._workspace_target(str(aoi), "Prueba2") == ("Prueba2", root)
    assert gs._workspace_target("", "no_existe") is None
    assert gs._workspace_target("") is None                                 # nada global a lo que recurrir


class _Data:
    def __init__(self, tree):
        self.tree = tree

    def getAssetRoots(self):  # noqa: N802
        return []

    def listAssets(self, params):  # noqa: N802
        if params["parent"] == "boom":
            raise RuntimeError("sin permiso")
        return {"assets": self.tree.get(params["parent"], [])}


def test_list_assets_recorre_carpetas_y_marca_usables():
    tree = {
        "projects/p/assets": [
            {"id": "projects/p/assets/carpeta", "type": "FOLDER"},
            {"id": "projects/p/assets/img", "type": "IMAGE", "updateTime": "2026-08-01T10:00:00Z"},
        ],
        "projects/p/assets/carpeta": [{"id": "projects/p/assets/carpeta/tabla", "type": "TABLE"}],
    }
    res = gee_assets.list_assets(SimpleNamespace(data=_Data(tree)), "p")
    by = {a["name"]: a for a in res["assets"]}
    assert set(by) == {"carpeta", "img", "tabla"}
    assert by["img"]["usable"] and by["tabla"]["usable"] and not by["carpeta"]["usable"]
    assert by["img"]["updated"] == "2026-08-01T10:00:00"


def test_list_assets_con_parent_no_baja_de_nivel():
    tree = {"projects/p/assets/c": [{"id": "projects/p/assets/c/sub", "type": "FOLDER"}]}
    res = gee_assets.list_assets(SimpleNamespace(data=_Data(tree)), "p", parent="projects/p/assets/c")
    assert [a["name"] for a in res["assets"]] == ["sub"]


def test_list_assets_error_de_permisos_y_sin_proyecto():
    ee = SimpleNamespace(data=_Data({}))
    assert "error" in gee_assets.list_assets(ee, "p", parent="boom")
    assert "error" in gee_assets.list_assets(ee, "")
