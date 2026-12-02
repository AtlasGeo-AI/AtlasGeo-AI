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
    return gee_recipes.load_factory(name)["code"]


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


def test_lo_reutilizable_local_son_solo_las_recetas_de_fabrica():
    assert gee_recipes.is_factory("gee_water_mask") and gee_recipes.load_factory("gee_water_mask")["factory"]
    assert gee_recipes.load_factory("../../../tools/gee_recipes") is None
    assert {r["origin"] for r in gee_recipes.list_recipes()} == {"factory"}
    with pytest.raises(ValueError):
        gee_recipes.load_recipe("no_existe")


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


TOOLS_REPO, MIOS = "users/ana/AtlasGeo-AI", "users/ana/Mios"


@pytest.fixture()
def repos(monkeypatch):
    """Repositorio de tools y uno de analisis del usuario; lo que se guarda queda en `subidos` (sin red)."""
    from atlasgeo_ai.tools import gee_scripts_repo

    archivos = {(MIOS, "Analisis/agua"): "var aoi = AOI;\nEXPORT = ee.Image(PARAMS.umbral);"}
    subidos = []
    monkeypatch.setattr(gee_scripts_repo, "code_editor_user", lambda: "users/ana")
    monkeypatch.setattr(gee_scripts_repo, "_remote_repos", lambda ee, user: [TOOLS_REPO, MIOS])
    monkeypatch.setattr(gee_scripts_repo, "_remote_file", lambda ee, repo, rel: archivos.get((repo, rel)))
    monkeypatch.setattr(gee_scripts_repo, "push_script", lambda ee, ref, code, overwrite=False, tool=False: subidos.append(
        (ref, code, overwrite)) or {"status": "ok"})
    monkeypatch.setattr(ee_session, "_access_token", lambda ee: "tok", raising=False)
    return subidos


def _esperar(lista):
    import time

    for _ in range(50):
        if lista:
            return
        time.sleep(0.02)


def test_script_de_un_repositorio_se_ejecuta_por_su_ruta_y_no_se_guarda(sesion, repos, monkeypatch):
    corridas = []
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: corridas.append((code, kw["params"])) or {"stdout": ""})
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "py")        # el script guardado no lo escribe el LLM
    out = op_run_code._run_code_impl("", "", None, "", "", 60, "tws", "Mios/Analisis/agua", {"umbral": 0.1})
    assert "error" not in out and corridas[0][1] == {"umbral": 0.1} and "PARAMS.umbral" in corridas[0][0]
    assert "note_script" not in out and not repos
    assert "No existe" in op_run_code._run_code_impl("", "", None, "", "", 60, "tws", "Mios/Analisis/x")["error"]
    assert "no es uno de tus repositorios" in op_run_code._run_code_impl("", "", None, "", "", 60, "tws", "Otro/x")["error"]


def test_editar_sube_el_script_corregido_solo_si_corre(sesion, repos, monkeypatch):
    from atlasgeo_ai.tools import gee_running

    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"stdout": ""})
    assert "edit=true" in op_run_code._run_code_impl("EXPORT = 1;", "", None, "", "", 60, "tws", "Mios/Analisis/agua")["error"]
    out = op_run_code._run_code_impl("EXPORT = 1;", "", None, "", "", 60, "tws", "Mios/Analisis/agua", edit=True)
    assert out["pushed"] == {"status": "ok"}
    assert repos == [("Mios/Analisis/agua", gee_running.portable("EXPORT = 1;", None), True)]
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"error": "fallo"})
    op_run_code._run_code_impl("EXPORT = 2;", "", None, "", "", 60, "tws", "Mios/Analisis/agua", edit=True)
    assert len(repos) == 1                                                # si falla, no se sube


def test_codigo_nuevo_va_al_temporal_mientras_corre_y_se_sube_donde_se_pidio(sesion, repos, monkeypatch):
    from atlasgeo_ai.tools import gee_running

    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "js")
    en_curso = []
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: en_curso.append(gee_running.current()) or {"stdout": ""})
    code = "var aoi = AOI;\nEXPORT = ee.Image(1);"
    out = op_run_code._run_code_impl(code, "", None, "", "", 60, "tws", params={"cloud_max": 22},
                                     script_name="Mios/Analisis/ndvi_agosto")
    assert en_curso[0] == [{"name": "ndvi_agosto", "lang": "js", "code": code}]       # visible mientras corre
    assert gee_running.current() == []                                                  # y se borra al terminar
    assert out["saved_script"] == {"status": "uploading", "repo": MIOS, "path": "Analisis/ndvi_agosto",
                                   "script_id": "Mios/Analisis/ndvi_agosto"}
    _esperar(repos)
    assert repos == [("Mios/Analisis/ndvi_agosto", gee_running.portable(code, {"cloud_max": 22}), False)]


def test_no_se_sube_sin_destino_al_repo_de_tools_si_falla_ni_python(sesion, repos, monkeypatch):
    from atlasgeo_ai.tools import gee_running

    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "js")
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"stdout": ""})
    sin_destino = op_run_code._run_code_impl("EXPORT = 1;", "", None, "", "", 60, "tws")
    assert sin_destino["saved_script"]["status"] == "skipped" and "<repo>/<carpeta>/<nombre>" in sin_destino["saved_script"]["reason"]
    a_tools = op_run_code._run_code_impl("EXPORT = 1;", "", None, "", "", 60, "tws", script_name="AtlasGeo-AI/ndvi")
    assert "solo van tools" in a_tools["saved_script"]["reason"]
    con_helpers = op_run_code._run_code_impl("var c = gee.collection('X', {});\nEXPORT = c;", "", None, "", "", 60, "tws",
                                             script_name="Mios/x")
    assert "ee explicito" in con_helpers["saved_script"]["reason"]
    monkeypatch.setattr(gee_runner, "run_js", lambda code, **kw: {"error": "fallo"})
    assert "saved_script" not in op_run_code._run_code_impl("EXPORT = 1;", "", None, "", "", 60, "tws", script_name="Mios/x")
    monkeypatch.setattr(gee_recipes, "script_lang", lambda: "py")
    assert "JavaScript" in op_run_code._run_code_impl("EXPORT = 1", "", None, "", "", 60, "tws")["note_script"]
    _esperar(repos)
    assert repos == [] and gee_running.current() == []
    assert gee_running.helpers_problem("var g = ee.Image(1).geometry(); EXPORT = g;") is None


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="sin Node")
def test_lineas_para_el_code_editor_no_cambian_nada_en_atlasgeo():
    import json
    import subprocess

    from atlasgeo_ai.tools import gee_running

    code = gee_running.portable("var aoi = AOI;\nvar EXPORT = [aoi, PARAMS.cloud_max];", {"cloud_max": 22})
    body = json.dumps(code + "\nreturn EXPORT;")
    atlas = f"var out = (new Function('AOI', 'PARAMS', {body}))('area_atlas', {{cloud_max: 5}});"
    editor = f"var out = (new Function('geometry', {body}))('dibujada');"
    run = lambda js: json.loads(subprocess.run(["node", "-e", js + "process.stdout.write(JSON.stringify(out));"],  # noqa: E731
                                               capture_output=True, text=True, timeout=30).stdout)
    assert run(atlas) == ["area_atlas", 5]              # en AtlasGeo mandan los valores de la corrida
    assert run(editor) == ["dibujada", 22]              # en el Code Editor: tu geometria y los PARAMS guardados
    assert gee_running.portable(code, {"x": 1}) == code  # no se antepone dos veces


def test_subir_un_script_que_usa_tools_de_atlasgeo_las_deja_al_dia_antes(repos, monkeypatch):
    from atlasgeo_ai.tools import gee_lib, gee_running, gee_scripts_repo

    pasos = []
    monkeypatch.setattr(gee_scripts_repo, "push_files", lambda ee, files, repo, message, delete=(): pasos.append(
        (repo, sorted(files))) or {"status": "ok", "updated": sorted(files), "deleted": []})
    con_tools = f"var n = require('{gee_lib.require_paths(TOOLS_REPO)['preproceso/nubes']}');\nvar EXPORT = ee.Image(1);"
    assert gee_running.upload(None, "Mios/a", con_tools) == {"status": "ok"}
    assert pasos == [(TOOLS_REPO, ["escenas/buscar", "mosaicos/cobertura", "preproceso/nubes"])]
    assert repos[-1][0] == "Mios/a"
    otro_repo = f"var n = require('{MIOS}:preproceso/nubes');\nvar EXPORT = ee.Image(1);"   # mismo nombre, otro repo
    gee_running.upload(None, "Mios/b", otro_repo)
    assert len(pasos) == 1                                    # no es una tool de AtlasGeo: no se toca el repo de tools
    assert gee_lib.sensors() == ["sentinel2", "landsat89", "landsat457"]


def test_sin_export_scale_se_exporta_a_la_resolucion_de_params(sesion, monkeypatch):
    usados = []
    monkeypatch.setattr(op_run_code, "_export_result", lambda ctx, res, obj, export, sid: usados.append(export["scale"]))
    op_run_code._run_code_impl("EXPORT = 1", "py", None, "", "", 60, "tws", "", {"scale": 20},
                               export={"destination": "local", "scale": 0})
    op_run_code._run_code_impl("EXPORT = 1", "py", None, "", "", 60, "tws", "", {"scale": 20},
                               export={"destination": "local", "scale": 10})
    assert usados == [20, 10]                                        # export_scale explicito manda sobre PARAMS


def test_receta_de_fabrica_no_se_edita(sesion):
    out = op_run_code._run_code_impl("EXPORT = 1", "py", None, "", "", 60, "tws", "gee_water_mask", None, edit=True)
    assert "receta de fabrica" in out["error"] and not sesion


# ----------------------------- editor de workflows -----------------------------


def test_preview_lista_recetas_en_el_editor():
    dyn = workflow_catalog.dynamic_of("gee_preview")
    assert dyn == {"id_arg": "script_id", "object_arg": "params", "describe": True, "search": True}
    items = workflow_catalog.normalize_search("gee_preview", {"recipes": gee_recipes.list_recipes(), "folder": "x"})
    assert {i["group"] for i in items if i["id"] in FACTORY} == {"Recetas de fabrica"}
    params = workflow_catalog.normalize_details("gee_preview", gee_recipes.load_recipe("gee_rgb_composite"))
    combo = next(p for p in params if p["name"] == "combination")
    assert combo["choices"] == ["true_color", "false_color"] and combo["default"] == "true_color"


def test_script_id_vacio_vale_pero_no_una_referencia():
    ok = {"steps": [{"id": "dem", "tool": "gee_preview", "arguments": {"source": "USGS/SRTMGL1_003"}}]}
    assert workflow_catalog.algorithm_problems(ok) == []
    bad = {"steps": [{"id": "x", "tool": "gee_preview", "arguments": {"script_id": "${steps.a.name}"}}]}
    assert "script_id" in workflow_catalog.algorithm_problems(bad)[0]
