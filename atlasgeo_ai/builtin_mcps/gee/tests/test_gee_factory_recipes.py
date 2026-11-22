# ==============================================================================
# SCRIPT_ID: gee_factory_recipes_tests
# DESCRIPTION: Recetas de fabrica de GEE (compuesto de indice, RGB, agua, serie anual): pasan el inspector de
#   seguridad, declaran sus parametros, se ejecutan con Earth Engine simulado y validan lo que reciben; se
#   cargan por script_id sin que un script propio las pise; y aparecen como "algoritmos" de gee_export y
#   gee_preview en el editor de workflows.
# INPUTS: {}
# OUTPUTS: {"asserts": "ejecucion simulada, parametros, catalogo del editor"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, op_run_code, regions  # noqa: E402
from atlasgeo_ai.gateway import workflow_catalog  # noqa: E402
from atlasgeo_ai.tools import gee_recipes, gee_runner  # noqa: E402

FACTORY = {"gee_index_composite", "gee_rgb_composite", "gee_water_mask", "gee_annual_series"}
OPTICAL_ROLES = {r: r.upper() for r in ("blue", "green", "red", "nir", "swir", "swir2")}
BASE_PARAMS = {"date_start": "2024-01-01", "date_end": "2024-06-01", "year_start": 2020, "year_end": 2022}


def _code(name: str) -> str:
    return gee_recipes.load_saved_code(name)["code"]


def _fake_gee(roles=None, scenes=4):
    col = MagicMock()
    col.size.return_value.getInfo.return_value = scenes
    col.filter.return_value = col
    calls = []

    def collection(*args, **kwargs):
        calls.append((args, kwargs))
        return col

    gee = SimpleNamespace(collection=collection, card=lambda cid: {"roles": roles if roles is not None else OPTICAL_ROLES,
                                                                    "res_m": 10},
                          index=lambda img, name: MagicMock(), calls=calls)
    return gee, col


def _run(name: str, params: dict, gee=None, aoi="AOI"):
    ee = MagicMock()
    ee.Dictionary.return_value.getInfo.return_value = {"2020": 3, "2021": 2, "2022": 5}
    gee = gee or _fake_gee()[0]
    return gee_runner.run_python(ee, _code(name), timeout=30,
                                 namespace={"gee": gee, "AOI": aoi, "PARAMS": params}, capture=("EXPORT",))


def test_las_recetas_de_fabrica_existen_y_pasan_el_inspector():
    names = {r["name"] for r in gee_recipes.list_recipes() if r["origin"] == "factory"}
    assert names == FACTORY
    for name in FACTORY:
        code = _code(name)
        assert gee_runner.check_python(code) == [], name
        assert "SCRIPT_ID: " + name in code and "EXPORT =" in code


def test_parametros_declarados_en_la_cabecera():
    for name in FACTORY:
        params = {p["name"]: p for p in gee_recipes.load_recipe(name)["params"]}
        assert params["collection"]["default"] == "COPERNICUS/S2_SR_HARMONIZED", name
        assert all(p["type"] in ("string", "number", "integer", "boolean") for p in params.values())
    water = {p["name"]: p for p in gee_recipes.load_recipe("gee_water_mask")["params"]}
    assert water["date_start"]["required"] and water["vector"]["default"] is False


@pytest.mark.parametrize("name", sorted(FACTORY))
def test_cada_receta_se_ejecuta_y_deja_export(name):
    res = _run(name, dict(BASE_PARAMS))
    assert not res.get("error"), res
    assert res["captured"]["EXPORT"] is not None and res["result"]


def test_recetas_validan_lo_que_reciben():
    assert "Falta el parametro 'date_start'" in _run("gee_index_composite", {})["error"]
    assert "necesita el area" in _run("gee_index_composite", dict(BASE_PARAMS), aoi=None)["error"]
    assert "reducer" in _run("gee_rgb_composite", {**BASE_PARAMS, "reducer": "moda"})["error"]
    assert "No hay escenas" in _run("gee_index_composite", dict(BASE_PARAMS), gee=_fake_gee(scenes=0)[0])["error"]
    sin_rgb = _fake_gee(roles={"nir": "N"})[0]
    assert "no tiene bandas" in _run("gee_rgb_composite", dict(BASE_PARAMS), gee=sin_rgb)["error"]
    assert "menos de 50" in _run("gee_annual_series", {"year_start": 2020, "year_end": 2019})["error"]


def test_agua_sin_swir_usa_ndwi_y_vector_mide_area():
    gee, col = _fake_gee(roles={"green": "G", "red": "R", "nir": "N"})
    res = _run("gee_water_mask", {**BASE_PARAMS, "vector": True, "min_area_ha": 1}, gee=gee)
    assert not res.get("error") and res["result"]["index"] == "ndwi" and res["result"]["vector_scale_m"] == 10


def test_serie_anual_un_compuesto_por_anio():
    gee, _ = _fake_gee()
    res = _run("gee_annual_series", {"year_start": 2020, "year_end": 2022, "month_start": 6, "month_end": 9}, gee=gee)
    assert not res.get("error") and res["result"]["bands"] == ["ndvi_2020", "ndvi_2021", "ndvi_2022"]
    assert [c[0][1] for c in gee.calls] == ["2020-01-01", "2021-01-01", "2022-01-01"]


def test_un_script_propio_con_el_mismo_nombre_tiene_prioridad():
    assert gee_recipes.is_factory("gee_water_mask") and gee_recipes.load_saved_code("gee_water_mask")["factory"]
    gee_recipes.save_script("gee_water_mask", "py", "EXPORT = 1\n")
    assert not gee_recipes.is_factory("gee_water_mask")
    assert "factory" not in gee_recipes.load_saved_code("gee_water_mask")
    assert {r["origin"] for r in gee_recipes.list_recipes("water")} == {"user"}


def test_parametros_deducidos_del_codigo_del_usuario():
    code = "c = PARAMS.get('cloud_max', 30)\nt = PARAMS['umbral']\nvar s = PARAMS.scale ?? 10.5;\nb = PARAMS.get('vector', False)"
    got = {p["name"]: p for p in gee_recipes.recipe_params(code)}
    assert got["cloud_max"] == {"name": "cloud_max", "type": "integer", "required": False, "description": "", "default": 30}
    assert got["umbral"]["required"] and got["scale"]["default"] == 10.5 and got["vector"]["type"] == "boolean"


def test_busqueda_de_recetas():
    assert [r["name"] for r in gee_recipes.list_recipes("serie anual")] == ["gee_annual_series"]
    assert gee_recipes.list_recipes("nada que coincida") == []


# ----------------------------- gee_run_code con una receta de fabrica -----------------------------


@pytest.fixture()
def sesion(tmp_path, monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(regions, "_workspace_target", lambda *a, **k: ("tws", tmp_path))
    ran = []
    monkeypatch.setattr(gee_runner, "run_python", lambda ee, code, **kw: ran.append(code) or {"stdout": ""})
    return ran


def test_receta_de_fabrica_no_la_bloquea_la_preferencia_de_lenguaje(sesion, monkeypatch):
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "js")
    out = op_run_code._run_code_impl("", "", None, "", "", 60, "tws", "gee_index_composite", dict(BASE_PARAMS))
    assert "required_lang" not in out and "SCRIPT_ID: gee_index_composite" in sesion[0]


def test_receta_de_fabrica_no_se_edita(sesion):
    out = op_run_code._run_code_impl("EXPORT = 1", "py", None, "", "", 60, "tws", "gee_water_mask", None, edit=True)
    assert "receta de fabrica" in out["error"] and not sesion


# ----------------------------- editor de workflows -----------------------------


def test_gee_export_y_preview_listan_recetas_en_el_editor():
    dyn = workflow_catalog.dynamic_of("gee_export")
    assert dyn == {"id_arg": "script_id", "object_arg": "params", "describe": True, "search": True}
    items = workflow_catalog.normalize_search("gee_export", {"recipes": gee_recipes.list_recipes(), "folder": "x"})
    assert {i["group"] for i in items if i["id"] in FACTORY} == {"Recetas de fabrica"}
    params = workflow_catalog.normalize_details("gee_preview", gee_recipes.load_recipe("gee_rgb_composite"))
    combo = next(p for p in params if p["name"] == "combination")
    assert combo["choices"] == ["true_color", "false_color"] and combo["default"] == "true_color"


def test_script_id_vacio_vale_pero_no_una_referencia():
    ok = {"steps": [{"id": "dem", "tool": "gee_export", "arguments": {"source": "USGS/SRTMGL1_003"}}]}
    assert workflow_catalog.algorithm_problems(ok) == []
    bad = {"steps": [{"id": "x", "tool": "gee_export", "arguments": {"script_id": "${steps.a.name}"}}]}
    assert "script_id" in workflow_catalog.algorithm_problems(bad)[0]
