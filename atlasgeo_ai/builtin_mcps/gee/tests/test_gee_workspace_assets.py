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

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, imagery, inputs, op_composite, op_search, op_timeseries, regions, transfer  # noqa: E402
from atlasgeo_ai.tools import gee_assets, gee_recipes  # noqa: E402
from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402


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
    imagery._collection(ee, _p(cloud=None), None, "2026-08-01", "2026-09-01", None, "", ["A", "B"])
    assert ("filter", ("inList", "system:index", ["A", "B"])) in col.calls


def test_best_scene_ordena_por_nubes_y_toma_una():
    ee = SimpleNamespace(Filter=SimpleNamespace(lt=lambda *a: a, inList=_Filter.inList))
    col = _Col()
    ee.ImageCollection = lambda _id: SimpleNamespace(
        filterBounds=lambda g: SimpleNamespace(filterDate=lambda a, b: col)
    )
    imagery._collection(ee, _p(), None, "2026-08-01", "2026-09-01", 22, "", None, True)
    assert ("sort", "CLOUDY_PIXEL_PERCENTAGE", True) in col.calls and ("limit", 1) in col.calls


def test_check_scene_ids():
    assert inputs._check_scene_ids(None) == ([], None)
    assert inputs._check_scene_ids("A") == (["A"], None)
    assert inputs._check_scene_ids([" A ", "", "B"]) == (["A", "B"], None)
    assert inputs._check_scene_ids(5)[1]


def test_serie_una_fila_por_fecha():
    rows = op_timeseries._per_date([("2026-08-14", 0.8), ("2026-08-07", 0.7), ("2026-08-14", 0.6)])
    assert [r["date"] for r in rows] == ["2026-08-07", "2026-08-14"]
    assert rows[1] == {"date": "2026-08-14", "value": 0.7, "scenes": 2}


def test_salida_por_defecto_en_el_workspace(tmp_path):
    ws = tmp_path / "Prueba2"
    out = transfer._default_output("sentinel2", "ndvi", "2026-08-14", "2026-08-15", ws)
    assert Path(out) == ws / "outputs" / "gee" / "sentinel2_ndvi_2026-08-14_2026-08-15.tif"


def test_salida_de_una_escena_lleva_su_fecha_y_tile(tmp_path):
    tag = gee_recipes.scene_tag(["20260814T151931_20260814T152144_T18LVR"])
    assert tag == "2026-08-14_T18LVR"
    out = transfer._default_output("sentinel2", "ndvi", "2026-08-01", "2026-08-31", tmp_path, tag)
    assert Path(out).name == "sentinel2_ndvi_2026-08-14_T18LVR.tif"


def test_receta_de_escena_no_pisa_la_del_periodo():
    base = {"sensor": "sentinel2", "index": "ndvi"}
    assert gee_recipes.recipe_name({**base, "scene_ids": ["x"]}) == "gee_sentinel2_ndvi_escena"
    assert gee_recipes.recipe_name(base) == "gee_sentinel2_ndvi"


def test_codigo_generado_filtra_la_escena():
    geo = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    spec = {"sensor": "sentinel2", "date_start": "2026-08-01", "date_end": "2026-08-31", "index": "ndvi",
            "scene_ids": ["20260814T151931_20260814T152144_T18LVR"]}
    assert "SCENE_IDS" in gee_recipes.to_js(spec, geo) and "inList('system:index', SCENE_IDS)" in gee_recipes.to_py(spec, geo)
    best = gee_recipes.to_py({**spec, "scene_ids": [], "best_scene": True}, geo)
    assert "limit(1)" in best and "SCENE_IDS" not in best


def test_sin_workspace_no_se_descarga_nada_al_perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: None)
    bbox = [-75.5, -10.7, -75.3, -10.5]
    r = op_composite._composite_impl(bbox, "2026-08-01", "2026-09-01", "sentinel2", "ndvi", None, "median", 22, True, 10,
                           "", False, "")
    assert "workspace" in r["error"]
    fuera = str(tmp_path / "suelto" / "x.tif")                        # ruta explicita fuera de todo workspace
    r = op_composite._composite_impl(bbox, "2026-08-01", "2026-09-01", "sentinel2", "ndvi", None, "median", 22, True, 10,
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
    assert regions._workspace_target(str(aoi)) == ("Prueba2", root)             # sin sesion: el que contiene el AOI
    assert regions._workspace_target(str(aoi), "Prueba2") == ("Prueba2", root)
    assert regions._workspace_target("", "no_existe") is None
    assert regions._workspace_target("") is None                                 # nada global a lo que recurrir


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


def test_scene_ids_explicitas_ignoran_el_limite_de_nubes_del_tile():
    ee = SimpleNamespace(Filter=SimpleNamespace(lt=lambda *a: ("lt", *a), inList=_Filter.inList))
    col = _Col()
    ee.ImageCollection = lambda _id: SimpleNamespace(
        filterBounds=lambda g: SimpleNamespace(filterDate=lambda a, b: col)
    )
    imagery._collection(ee, _p(), None, "2026-08-01", "2026-09-01", 22, "", ["A"])
    assert not any(c[0] == "filter" and c[1][0] == "lt" for c in col.calls)
    col2 = _Col()
    ee.ImageCollection = lambda _id: SimpleNamespace(
        filterBounds=lambda g: SimpleNamespace(filterDate=lambda a, b: col2)
    )
    imagery._collection(ee, _p(), None, "2026-08-01", "2026-09-01", 22, "", None)  # sin scene_ids si filtra
    assert ("filter", ("lt", "CLOUDY_PIXEL_PERCENTAGE", 22)) in col2.calls


def test_receta_con_scene_ids_no_filtra_por_nubes():
    spec = {"sensor": "sentinel2", "date_start": "2026-08-01", "date_end": "2026-09-01", "index": "ndwi",
            "bands": [], "reducer": "median", "max_cloud_cover": 22, "mask_clouds": True, "scale": 10}
    geom = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [0, 0]]]}
    assert "MAX_CLOUD" in gee_recipes.to_py(spec, geom) and "MAX_CLOUD" in gee_recipes.to_js(spec, geom)
    spec["scene_ids"] = ["A"]
    assert "MAX_CLOUD" not in gee_recipes.to_py(spec, geom) and "MAX_CLOUD" not in gee_recipes.to_js(spec, geom)


class _Res:
    def __init__(self, v):
        self.v = v

    def getInfo(self):  # noqa: N802 - API de ee
        return self.v


class _SearchCol:
    def __init__(self, feats):
        self.feats = feats

    def size(self):
        return _Res(len(self.feats))

    def sort(self, *_a):
        return self

    def limit(self, _n):
        return self

    def toList(self, _n):  # noqa: N802
        return self

    def map(self, _f):
        return _Res(self.feats)


def _fake_search(monkeypatch, tile_feats, aoi_feats):
    seen = []
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (SimpleNamespace(), None))
    monkeypatch.setattr(imagery, "_geom", lambda ee, g: g)
    monkeypatch.setattr(dataset, "collection", lambda *a, **k: _SearchCol(tile_feats))
    monkeypatch.setattr(dataset, "with_aoi_cloud", lambda ee, card, col, geom, mc: (seen.append("aoi"), _SearchCol(aoi_feats))[1])
    return seen


_AOI_SCENE = {"system:index": "A", "system:time_start": 1786233600000, "CLOUDY_PIXEL_PERCENTAGE": 54.0, "aoi_cloud": 0.0}
_BBOX = [-73.9, -12.5, -73.8, -12.4]


def test_search_auto_reintenta_por_aoi_si_el_tile_no_deja_nada(monkeypatch):
    seen = _fake_search(monkeypatch, [], [_AOI_SCENE])
    res = op_search._search_impl(_BBOX, "2026-08-01", "2026-09-01", sf.S2_ID, 22, 10)
    assert seen == ["aoi"] and res["cloud_scope"] == "aoi" and res["count"] == 1 and "scene_ids" in res["note"]


def test_search_tile_explicito_no_reintenta(monkeypatch):
    seen = _fake_search(monkeypatch, [], [_AOI_SCENE])
    res = op_search._search_impl(_BBOX, "2026-08-01", "2026-09-01", sf.S2_ID, 22, 10, cloud_scope="tile")
    assert seen == [] and res["count"] == 0 and res["cloud_scope"] == "tile"


def test_search_auto_con_resultados_del_tile_no_reintenta(monkeypatch):
    seen = _fake_search(monkeypatch, [_AOI_SCENE], [])
    res = op_search._search_impl(_BBOX, "2026-08-01", "2026-09-01", sf.S2_ID, 22, 10)
    assert seen == [] and res["cloud_scope"] == "tile" and res["count"] == 1
