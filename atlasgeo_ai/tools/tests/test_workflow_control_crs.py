# ==============================================================================
# SCRIPT_ID: workflow_control_crs_tests
# DESCRIPTION: Control de flujo y datos de las recetas de AtlasGeo: condiciones escritas como texto, bloques
#   Notify y Stop, condicion sin rama "no" que detiene la receta, avisos para la WebUI (events_since),
#   entradas de tipo capa (subconjunto de una base extraido al workspace), CRS por paso con reproyeccion automatica
#   y buscador de algoritmos por herramienta (normalizacion y copia guardada de la WebUI).
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/recipes.py, tools/recipe_runner.py, tools/recipe_data.py, gateway/workflow_catalog.py"}
# DEPENDENCIES: [pytest, geopandas, shapely, rasterio]
# EPSG_TARGET: 4326 / 32718 (datos de prueba)
# ==============================================================================

from __future__ import annotations

import asyncio
import time
import json
from pathlib import Path

import pytest

from atlasgeo_ai.tools import config_store, recipe_data, recipe_runner, recipes, timer_step


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    monkeypatch.setattr(recipe_runner, "HEARTBEAT_S", 0.05)
    ws = tmp_path / "ws"
    ws.mkdir()
    return {"name": "ws1", "path": str(ws), "epsg": 32718}


def _recipe(steps, links, inputs=None):
    return {recipes.FORMAT_KEY: 1, "steps": steps, "inputs": inputs or {}, "layout": {"nodes": {}, "links": links}}


def _run(recipe, workspace, replies, values=None):
    calls: list[tuple[str, dict]] = []

    async def call(tool, args):
        calls.append((tool, args))
        reply = replies.get(tool, {"status": "ok"})
        return (reply(args) if callable(reply) else reply), None

    async def go():
        job = recipe_runner.start("prueba", recipe, dict(values or {}), workspace, call=call, route_of=lambda t: None)
        task = recipe_runner._TASKS.get(job["job_id"])
        if task is not None:
            await task
        return recipe_runner.status(job["job_id"])

    return asyncio.run(go()), calls


def test_condicion_en_texto():
    expr = recipes.parse_condition("${steps.n.scenes_used} >= 3 and not (${steps.v.issues} != [] o ${inputs.x} == 'a')")
    assert expr == {"AND": [{"GTE": ["${steps.n.scenes_used}", 3]},
                            {"NOT": {"OR": [{"NE": ["${steps.v.issues}", []]}, {"EQ": ["${inputs.x}", "a"]}]}}]}
    assert recipes.parse_condition(recipes.condition_text(expr)) == expr      # ida y vuelta texto <-> expresion
    ctx = {"steps": {"n": {"scenes_used": 4}, "v": {"issues": [], "ok": True}}, "inputs": {"x": "b"}}
    assert recipes.evaluate_when("${steps.n.scenes_used} >= 3 and ${steps.v.ok}", ctx)
    assert not recipes.evaluate_when("${steps.v.issues} != []", ctx)
    escenas = {"steps": {"s": {"scenes": [{"id": 1}, {"id": 2}], "name": "x"}}}
    assert recipes.evaluate_when("${steps.s.scenes} >= 1", escenas)          # una lista cuenta por su cantidad
    assert not recipes.evaluate_when("${steps.s.scenes} > 2", escenas)
    with pytest.raises(recipes.RecipeError, match=r"steps.s.name\} \(texto\) >= 1 \(numero\)"):
        recipes.evaluate_when("${steps.s.name} >= 1", escenas)
    for malo, msg in (("${a.b} >> 3", "se esperaba un valor"), ("hola", "no es una referencia"), ("${a.b} ==", "incompleta")):
        with pytest.raises(recipes.RecipeError, match=msg):
            recipes.parse_condition(malo)


def test_validacion_de_bloques_crs_y_capas():
    steps = [{"id": "a", "tool": "gee_export", "arguments": {}, "crs": {"mode": "manual"}},
             {"id": "cond", "tool": "atlas_control", "control": "if", "expression": "${steps.a.scenes_used} >"},
             {"id": "fin", "tool": "atlas_control", "control": "stop"}]
    problems = " ".join(recipes.check(_recipe(steps, [["a", "cond"], ["cond", "fin"], ["fin", "a"]],
                                              {"zona": {"type": "layer", "default": {"source": "postgis", "table": "t"}}})))
    for esperado in ("CRS manual sin EPSG", "condicion incompleta", "mensaje del bloque Stop",
                     "no tiene una salida 'output_1'", "falta 'conn'"):
        assert esperado in problems, esperado
    ok = [{"id": "a", "tool": "gee_export", "arguments": {}, "crs": {"mode": "workspace"}},
          {"id": "cond", "tool": "atlas_control", "control": "if", "expression": "${steps.a.scenes_used} >= 3"},
          {"id": "aviso", "tool": "atlas_control", "control": "notify", "message": "Listo ${steps.a.output_path}"}]
    # IF sin salida "no" es valido: si no se cumple, la receta se detiene.
    assert recipes.check(_recipe(ok, [["a", "cond"], ["cond", "aviso", "output_1"]])) == []


def test_condicion_sin_rama_no_detiene_y_avisa(perfil):
    steps = [{"id": "ndvi", "tool": "gee_export", "arguments": {}},
             {"id": "cond", "tool": "atlas_control", "control": "if", "expression": "${steps.ndvi.scenes_used} >= 3"},
             {"id": "vector", "tool": "run_processing", "arguments": {"algorithm": "gdal:polygonize"}},
             {"id": "aviso", "tool": "atlas_control", "control": "notify", "message": "Termino con ${steps.ndvi.scenes_used}"}]
    recipe = _recipe(steps, [["ndvi", "cond"], ["cond", "vector", "output_1"], ["vector", "aviso"]])
    st, calls = _run(recipe, perfil, {"gee_export": {"scenes_used": 1}})
    assert st["state"] == "stopped" and "no se cumplio" in st["message"] and not st["error"]
    assert [c[0] for c in calls] == ["gee_export"]
    assert [s["status"] for s in st["steps"]] == ["done", "stopped", "skipped", "skipped"]
    events = recipe_runner.events_since(0)
    assert events[-1]["kind"] == "stopped" and "no se cumplio" in events[-1]["message"]

    st, calls = _run(recipe, perfil, {"gee_export": {"scenes_used": 5}})
    assert st["state"] == "done" and [c[0] for c in calls] == ["gee_export", "run_processing"]
    assert st["notifications"][0]["message"] == "Termino con 5"
    assert any(e["kind"] == "notify" and e["message"] == "Termino con 5" for e in recipe_runner.events_since(0))


def test_and_or_xor_not_como_switch(perfil):
    ctx = {"steps": {"a": {"x": 1, "y": 5}}}
    assert recipes.parse_condition("${a.x} == 1 xor ${a.y} > 3") == {"XOR": [{"EQ": ["${a.x}", 1]}, {"GT": ["${a.y}", 3]}]}
    assert not recipes.evaluate_when("${steps.a.x} == 1 xor ${steps.a.y} > 3", ctx)      # las dos: XOR no
    assert recipes.evaluate_when("${steps.a.x} == 1 xor ${steps.a.y} > 9", ctx)          # solo una: XOR si
    conds = ["${steps.a.x} == 1", "${steps.a.y} > 9"]
    cases = {"and": False, "or": True, "xor": True, "not": True}
    for kind, expected in cases.items():
        expr = conds[1] if kind == "not" else conds
        steps = [{"id": "a", "tool": "gee_search", "arguments": {}},
                 {"id": "decide", "tool": "atlas_control", "control": kind, "expression": expr},
                 {"id": "si", "tool": "run_processing", "arguments": {}}]
        recipe = _recipe(steps, [["a", "decide"], ["decide", "si", "output_1"]])
        assert recipes.check(recipe) == [], kind
        st, calls = _run(recipe, perfil, {"gee_search": {"x": 1, "y": 5}})
        if expected:
            assert st["state"] == "done" and calls[-1][0] == "run_processing", kind
        else:                                                    # no se cumple y sin salida «No»: se detiene
            assert st["state"] == "stopped" and "y} > 9" in st["message"] and " and " in st["message"], kind
    one = _recipe([{"id": "d", "tool": "atlas_control", "control": "xor", "expression": ["${inputs.a}"]}], [["d", "d"]],
                  {"a": {"type": "boolean"}})
    assert "al menos dos condiciones" in " ".join(recipes.check(one))


def test_ramas_independientes_y_retomar_solo_la_que_fallo(perfil):
    steps = [{"id": "ndvi", "tool": "gee_export", "arguments": {}},
             {"id": "qgis", "tool": "run_processing", "arguments": {"INPUT": "${steps.ndvi.output_path}"}},
             {"id": "qgis_carga", "tool": "load_layers", "arguments": {}},
             {"id": "rust", "tool": "rustgis_run_tool", "arguments": {}},
             {"id": "rust_export", "tool": "rustgis_run_command", "arguments": {}},
             {"id": "aviso", "tool": "atlas_control", "control": "notify", "message": "listo"}]
    links = [["ndvi", "qgis"], ["qgis", "qgis_carga"], ["ndvi", "rust"], ["rust", "rust_export"],
             ["qgis_carga", "aviso"], ["rust_export", "aviso"]]
    recipe = _recipe(steps, links)
    failing = {"gee_export": {"output_path": "x.tif"}}
    calls: list[str] = []

    async def call(tool, args):
        calls.append(tool)
        if tool == "run_processing" and failing.get("qgis_falla", True):
            return None, "gdal no creo la salida"
        return failing.get(tool, {"status": "ok"}), None

    async def go(from_step=1, prior=None):
        job = recipe_runner.start("ramas", recipe, {}, perfil, call=call, route_of=lambda t: None,
                                  from_step=from_step, prior=prior)
        task = recipe_runner._TASKS.get(job["job_id"])
        if task is not None:
            await task
        return recipe_runner.status(job["job_id"])

    st = asyncio.run(go())
    status = {s["id"]: s["status"] for s in st["steps"]}
    # La rama de RustGIS termina aunque falle la de QGIS; lo que depende de QGIS se salta.
    assert status == {"ndvi": "done", "qgis": "error", "qgis_carga": "skipped", "rust": "done", "rust_export": "done",
                      "aviso": "skipped"}
    assert st["state"] == "error" and st["paso_fallido"] == 2 and "paso 2 (qgis)" in st["error"]
    # Retomar desde el paso que fallo: no repite la otra rama, que ya salio bien.
    prior = recipe_runner.previous_results(st["job_id"])
    failing["qgis_falla"] = False
    calls.clear()
    st = asyncio.run(go(2, prior))
    assert st["state"] == "done" and calls == ["run_processing", "load_layers"]
    assert {s["id"]: s["status"] for s in st["steps"]}["rust"] == "reused"


def test_crs_reproyecta_rasters_aunque_proj_lib_sea_de_otra_instalacion(perfil, monkeypatch, tmp_path):
    import numpy as np
    from rasterio.transform import from_origin

    rasterio = recipe_data._rasterio()
    tif = Path(perfil["path"]) / "ndvi.tif"
    with rasterio.open(tif, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32", crs="EPSG:32718",
                       transform=from_origin(370000, 8821000, 10, 10)) as ds:
        ds.write(np.ones((1, 4, 4), dtype="float32"))
    monkeypatch.setenv("PROJ_LIB", str(tmp_path / "proj_de_postgis"))       # como deja PostgreSQL/PostGIS
    args, info = recipe_data.harmonize("rustgis_run_command", {"params": {"path": str(tif)}},
                                       {"mode": "manual", "epsg": 4326}, [], perfil)
    assert recipe_data.epsg_of(args["params"]["path"]) == 4326 and info["reprojected"][0]["from"] == 32718


def test_crs_por_defecto_es_el_del_workspace(perfil):
    ws = Path(perfil["path"])
    aoi = _vector(ws / "aoi.geojson", 4326)
    implicit = {"mode": "workspace", "implicit": True}
    out, info = recipe_data.harmonize("run_processing", {"INPUT": str(aoi)}, implicit, [], perfil)
    assert recipe_data.epsg_of(out["INPUT"]) == 32718 and "por defecto" in info["origin"]
    # Un CRS que la receta ya le puso a la herramienta se respeta; sin UTM en el workspace no se cambia nada.
    out, _ = recipe_data.harmonize("gee_export", {"crs": "EPSG:4326"}, implicit, [], perfil)
    assert out == {"crs": "EPSG:4326"}
    out, info = recipe_data.harmonize("run_processing", {"INPUT": str(aoi)}, implicit, [], {**perfil, "epsg": None})
    assert out == {"INPUT": str(aoi)} and info["epsg"] is None


def test_bloque_detener_con_motivo(perfil):
    steps = [{"id": "a", "tool": "gee_search", "arguments": {}},
             {"id": "alto", "tool": "atlas_control", "control": "stop", "message": "Solo ${steps.a.count} escenas"},
             {"id": "b", "tool": "run_processing", "arguments": {}}]
    st, calls = _run(_recipe(steps, [["a", "alto"]]), perfil, {"gee_search": {"count": 0}})
    assert st["state"] == "stopped" and st["message"] == "Solo 0 escenas" and len(calls) == 1


def _vector(path: Path, epsg: int) -> Path:
    import geopandas as gpd
    from shapely.geometry import box

    geom = box(-76.3, -10.7, -76.2, -10.6) if epsg == 4326 else box(370000, 8820000, 371000, 8821000)
    gpd.GeoDataFrame({"nombre": ["a"]}, geometry=[geom], crs=f"EPSG:{epsg}").to_file(path)
    return path


def test_crs_reproyecta_las_entradas_que_difieren(perfil):
    ws = Path(perfil["path"])
    base = _vector(ws / "base.gpkg", 32718)
    aoi = _vector(ws / "aoi.geojson", 4326)
    args = {"parameter": {"INPUT": str(base), "OVERLAY": str(aoi), "OUTPUT": str(aoi)}}
    out, info = recipe_data.harmonize("run_processing", args, {"mode": "input"}, [], perfil)
    assert info["epsg"] == 32718 and "base.gpkg" in info["origin"]
    assert out["parameter"]["INPUT"] == str(base) and out["parameter"]["OUTPUT"] == str(aoi)   # la salida no se toca
    assert Path(out["parameter"]["OVERLAY"]).parent == ws / "outputs" / "_crs"
    assert recipe_data.epsg_of(out["parameter"]["OVERLAY"]) == 32718
    # Workspace y herramienta con su propio CRS: se le pasa en vez de reproyectar.
    out, info = recipe_data.harmonize("gee_export", {"region": str(aoi)}, {"mode": "workspace"}, [], perfil)
    assert out == {"region": str(aoi), "crs": "EPSG:32718"} and info["origin"] == "workspace"
    with pytest.raises(recipe_data.DataError, match="zona UTM"):
        recipe_data.harmonize("run_processing", args, {"mode": "workspace"}, [], {**perfil, "epsg": None})
    out, info = recipe_data.harmonize("run_processing", {"INPUT": str(aoi)}, {"mode": "previous"}, [str(base)], perfil)
    assert info["epsg"] == 32718 and recipe_data.epsg_of(out["INPUT"]) == 32718


def test_entrada_desde_una_base_se_extrae_al_workspace(perfil, monkeypatch):
    import geopandas as gpd
    from shapely.geometry import box

    from atlasgeo_ai.gateway import spatial

    db = Path(perfil["path"]).parent / "global.gpkg"
    gpd.GeoDataFrame({"distrito": ["Yanacancha", "Chaupimarca"]},
                     geometry=[box(-76.3, -10.7, -76.2, -10.6), box(-76.2, -10.7, -76.1, -10.6)],
                     crs="EPSG:4326").to_file(db, layer="distritos")
    monkeypatch.setattr(spatial, "resolve_db_path", lambda name: str(db))
    spec = {"source": "spatial_db", "db": "global", "table": "distritos", "where": "distrito = 'Yanacancha'"}
    recipe = _recipe([{"id": "uso", "tool": "run_processing", "arguments": {"INPUT": "${inputs.zona}"}}], [],
                     {"zona": {"type": "layer", "default": spec}})
    assert recipes.check(recipe) == []
    values, problems = recipes.bind_inputs(recipe, None)
    st, calls = _run(recipe, perfil, {}, values)
    assert st["state"] == "done", st
    path = calls[0][1]["INPUT"]
    assert Path(path) == Path(perfil["path"]) / "outputs" / "inputs" / "zona.gpkg"
    gdf = gpd.read_file(path)
    assert list(gdf["distrito"]) == ["Yanacancha"] and gdf.crs.to_epsg() == 32718           # al UTM del workspace
    assert st["inputs_prepared"]["zona"]["features"] == 1
    st, _ = _run(recipe, perfil, {}, {"zona": {**spec, "where": "distrito = 'Nada'"}})
    assert st["state"] == "error" and "no devolvio ninguna entidad" in st["error"]


def test_buscador_de_algoritmos_por_herramienta():
    from atlasgeo_ai.gateway import workflow_catalog

    qgis = [{"id": "gdal:polygonize", "title": "Polygonize", "description_short": "raster a vector"}]
    assert workflow_catalog.normalize_search("run_processing", {"items": qgis}) == [
        {"id": "gdal:polygonize", "title": "Polygonize", "description": "raster a vector"}]
    envi = {"tasks": [{"task_name": "NDVI", "display_name": "NDVI", "description": "indice"}]}
    assert workflow_catalog.normalize_search("run_envi_task", envi)[0]["id"] == "NDVI"
    arc = {"matches": [{"toolbox": "analysis", "tool_name": "Buffer", "doc": "zona"}]}
    assert workflow_catalog.normalize_search("run_arcpy_tool", arc)[0] == {
        "id": "analysis.Buffer", "title": "Buffer", "group": "analysis", "description": "zona"}

    class Router:
        routes = {"rustgis_run_tool": "rustgis"}

        async def call_tool(self, name, args):
            assert (name, args) == ("rustgis_search_tools", {"query": "slice"})
            reply = {"tools": [{"id": "geolibre:slice_raster", "name": "Slice", "toolbox": "raster"}]}
            return {"isError": False, "content": [{"type": "text", "text": json.dumps(reply)}]}

    res = asyncio.run(workflow_catalog.algorithms(Router(), "rustgis_run_tool", "slice"))
    assert res["items"] == [{"id": "geolibre:slice_raster", "title": "Slice", "description": "", "group": "raster"}]
    assert "no tiene una lista" in asyncio.run(workflow_catalog.algorithms(Router(), "gee_search", ""))["error"]


def test_webui_algoritmos_sin_programa_usa_la_copia(perfil, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.routes import workflow_editor as routes

    replies = [{"ok": True, "items": [{"id": "gdal:polygonize", "title": "Polygonize"},
                                      {"id": "native:buffer", "title": "Buffer"}]}, None]

    async def fake(command, timeout=8.0):
        return replies.pop(0)

    monkeypatch.setattr(routes, "daemon_command", fake)
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    routes._algorithms_cache().parent.mkdir(parents=True, exist_ok=True)
    assert client.get("/api/wfe/algorithms?tool=run_processing&q=").json()["online"] is True
    offline = client.get("/api/wfe/algorithms?tool=run_processing&q=polyg").json()
    assert offline["online"] is False and [i["id"] for i in offline["items"]] == ["gdal:polygonize"]


def test_algoritmo_o_comando_debe_ser_un_nombre_fijo():
    from atlasgeo_ai.gateway import workflow_catalog

    steps = [{"id": "vector", "tool": "rustgis_run_tool", "arguments": {"tool": "geolibre:raster_to_vector_polygons"}},
             {"id": "export", "tool": "rustgis_run_command",
              "arguments": {"command": "${steps.vector.result}", "params": {"layer": "${steps.vector.layersAdded.0}"}}},
             {"id": "arc", "tool": "run_arcpy_tool", "arguments": {"tool_name": "Buffer"}}]
    problems = workflow_catalog.algorithm_problems(_recipe(steps, []))
    assert len(problems) == 2 and "paso 2 (export): 'command'" in problems[0] and "'toolbox'" in problems[1]
    assert workflow_catalog.dynamic_of("rustgis_run_command") == {
        "id_arg": "command", "object_arg": "params", "describe": True, "search": True}


def test_caja_script_sin_servidor(perfil):
    code = ("out = OUTPUTS + '/doble.txt'\nopen(out, 'w').write(str(ARGS['n'] * 2))\n"
            "print('procesando')\nprint(json.dumps({'path': out, 'valor': ARGS['n'] * 2, 'ws': WORKSPACE['name']}))")
    steps = [{"id": "base", "tool": "gee_search", "arguments": {}},
             {"id": "calc", "tool": "atlas_control", "control": "script", "code": code,
              "arguments": {"n": "${steps.base.count}"}},
             {"id": "uso", "tool": "run_processing", "arguments": {"INPUT": "${steps.calc.path}"}}]
    recipe = _recipe(steps, [["base", "calc"], ["calc", "uso"]])
    assert recipes.check(recipe) == []
    st, calls = _run(recipe, perfil, {"gee_search": {"count": 21}})
    assert st["state"] == "done", st
    out = Path(perfil["path"]) / "outputs" / "doble.txt"
    assert out.read_text() == "42" and Path(calls[-1][1]["INPUT"]) == out
    res = recipe_runner.previous_results(st["job_id"])["calc"]
    assert res["valor"] == 42 and res["ws"] == "ws1"


def test_caja_script_pasa_la_revision_de_seguridad(perfil, tmp_path):
    marca = tmp_path / "no_debe_existir.txt"
    peligroso = f"import os\nos.system('echo x > {marca.as_posix()}')"
    st, _ = _run(_recipe([{"id": "s", "tool": "atlas_control", "control": "script", "code": peligroso}], []), perfil, {})
    assert st["state"] == "error" and "revision de seguridad" in st["error"] and not marca.exists()
    archivo = tmp_path / "malo.py"
    archivo.write_text("import subprocess\nsubprocess.run(['dir'])", encoding="utf-8")
    st, _ = _run(_recipe([{"id": "s", "tool": "atlas_control", "control": "script", "file": str(archivo)}], []),
                 perfil, {})
    assert st["state"] == "error" and "revision de seguridad" in st["error"]


def test_caja_script_desde_archivo_y_errores(perfil, tmp_path):
    script = tmp_path / "suma.py"
    script.write_text("print(json.dumps({'total': ARGS['a'] + ARGS['b']}))", encoding="utf-8")
    steps = [{"id": "s", "tool": "atlas_control", "control": "script", "file": str(script),
              "arguments": {"a": 2, "b": 3}}]
    st, _ = _run(_recipe(steps, []), perfil, {})
    assert st["state"] == "done" and recipe_runner.previous_results(st["job_id"])["s"]["total"] == 5
    malo = [{"id": "s", "tool": "atlas_control", "control": "script", "code": "raise SystemExit('sin datos')"}]
    st, _ = _run(_recipe(malo, []), perfil, {})
    assert st["state"] == "error" and "sin datos" in st["error"]
    problems = " ".join(recipes.check(_recipe([{"id": "s", "tool": "atlas_control", "control": "script"},
                                               {"id": "t", "tool": "atlas_control", "control": "script",
                                                "code": "x", "file": "a.py"},
                                               {"id": "u", "tool": "atlas_control", "control": "script",
                                                "file": "a.js", "language": "js"}], [])))
    assert problems.count("uno de los dos") == 2 and "debe ser .py" in problems and "solo admite Python" in problems


def test_catalogo_con_todas_las_tools_y_sesion_en_vivo_se_cierra_al_guardar(perfil):
    from types import SimpleNamespace

    from atlasgeo_ai.gateway import workflow_catalog
    from atlasgeo_ai.tools import workflow_folder, workflow_live

    routes = {"run_processing": "qgis", "get_project_context": "qgis", "run_qgis_code": "qgis", "workflow_canvas": "__local__"}
    names = [t["name"] for s in workflow_catalog.catalog(SimpleNamespace(routes=routes, _schemas={}))["servers"]
             for t in s["tools"]]
    assert sorted(names) == ["get_project_context", "run_processing", "run_qgis_code"]   # todas menos las prohibidas
    workflow_folder.set_folder(str(Path(perfil["path"]).parent / "wf"))
    session = workflow_live.begin("Mi receta")["session_id"]
    assert workflow_live.finish_for("Otra") is None
    assert workflow_live.finish_for("Mi receta")["status"] == "finished"
    assert "ya termin" in workflow_live.update(session, {"steps": []})["error"]


def test_la_decision_pasa_lo_que_entra_en_ella(perfil):
    steps = [{"id": "ndvi", "tool": "gee_export", "arguments": {}},
             {"id": "rgb", "tool": "gee_export", "arguments": {}},
             {"id": "validar_ndvi", "tool": "gee_validate_output", "arguments": {"path": "${steps.ndvi.output_path}"}},
             {"id": "calidad", "tool": "atlas_control", "control": "and", "arguments": {},
              "expression": ["${steps.validar_ndvi.ok}", "${steps.validar_ndvi.ok}"]},
             {"id": "cargar", "tool": "load_layers", "arguments": {"items": "${steps.calidad.passed}"}},
             {"id": "clasificar", "tool": "run_processing", "arguments": {"INPUT": "${steps.calidad.paths.validar_ndvi}"}}]
    links = [["ndvi", "validar_ndvi"], ["validar_ndvi", "calidad"], ["rgb", "calidad"], ["calidad", "cargar", "output_1"],
             ["cargar", "clasificar"]]
    replies = {"gee_export": lambda a: {"output_path": "x.tif"},
               "gee_validate_output": lambda a: {"path": "ndvi.tif", "ok": True}}
    st, calls = _run(_recipe(steps, links), perfil, replies)
    assert st["state"] == "done", st
    cargar = next(a for t, a in calls if t == "load_layers")
    assert cargar["items"] == [{"name": "validar_ndvi", "path": "ndvi.tif"}, {"name": "rgb", "path": "x.tif"}]
    assert next(a for t, a in calls if t == "run_processing")["INPUT"] == "ndvi.tif"
    gate = recipe_runner.previous_results(st["job_id"])["calidad"]
    assert gate["result"] is True and gate["failed"] == [] and set(gate["paths"]) == {"validar_ndvi", "rgb"}


def _run_timed(recipe, workspace, servers, delay=0.15):
    """Ejecuta con llamadas que tardan `delay` y anota el intervalo de cada una, para ver que corre a la vez."""
    spans: dict[str, tuple[float, float]] = {}

    async def call(tool, args):
        start = time.perf_counter()
        await asyncio.sleep(delay)
        spans[args.get("tag", tool)] = (start, time.perf_counter())
        return {"status": "ok"}, None

    async def go():
        job = recipe_runner.start("paralelo", recipe, {}, workspace, call=call, route_of=lambda t: servers.get(t))
        await recipe_runner._TASKS[job["job_id"]]
        return recipe_runner.status(job["job_id"])

    return asyncio.run(go()), spans


def _overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def test_ramas_de_programas_distintos_corren_a_la_vez(perfil):
    steps = [{"id": "gee", "tool": "gee_search", "arguments": {"tag": "gee"}},
             {"id": "q", "tool": "run_processing", "arguments": {"tag": "q"}},
             {"id": "r", "tool": "rustgis_run_tool", "arguments": {"tag": "r"}}]
    st, spans = _run_timed(_recipe(steps, [["gee", "q"], ["gee", "r"]]), perfil,
                           {"gee_search": "gee", "run_processing": "qgis", "rustgis_run_tool": "rustgis"})
    assert st["state"] == "done" and _overlap(spans["q"], spans["r"])
    assert spans["gee"][1] <= min(spans["q"][0], spans["r"][0])            # cada rama espera a la caja anterior


def test_el_mismo_programa_atiende_una_llamada_a_la_vez(perfil):
    steps = [{"id": "a", "tool": "gee_search", "arguments": {"tag": "a"}},
             {"id": "q1", "tool": "run_processing", "arguments": {"tag": "q1"}},
             {"id": "q2", "tool": "run_processing", "arguments": {"tag": "q2"}}]
    st, spans = _run_timed(_recipe(steps, [["a", "q1"], ["a", "q2"]]), perfil,
                           {"gee_search": "gee", "run_processing": "qgis"})
    assert st["state"] == "done" and not _overlap(spans["q1"], spans["q2"])


def test_receta_sin_lineas_conserva_el_orden(perfil):
    steps = [{"id": "q", "tool": "run_processing", "arguments": {"tag": "q"}},
             {"id": "r", "tool": "rustgis_run_tool", "arguments": {"tag": "r"}}]
    st, spans = _run_timed(_recipe(steps, []), perfil, {"run_processing": "qgis", "rustgis_run_tool": "rustgis"})
    assert st["state"] == "done" and spans["q"][1] <= spans["r"][0]


def test_stop_corta_la_rama_que_sigue_corriendo(perfil):
    steps = [{"id": "a", "tool": "gee_search", "arguments": {"tag": "a"}},
             {"id": "lento", "tool": "run_processing", "arguments": {"tag": "lento"}},
             {"id": "alto", "tool": "atlas_control", "control": "stop", "message": "basta"}]
    st, spans = _run_timed(_recipe(steps, [["a", "lento"], ["a", "alto"]]), perfil,
                           {"gee_search": "gee", "run_processing": "qgis"}, delay=0.3)
    assert st["state"] == "stopped" and "lento" not in spans
    assert next(x for x in st["steps"] if x["id"] == "lento")["status"] == "cancelled"


def _run_gee(perfil, monkeypatch, states):
    monkeypatch.setattr(recipe_runner, "WAIT_POLL_S", 0.01)
    polls = iter(states)
    steps = [{"id": "indices", "tool": "gee_run_code", "arguments": {}},
             {"id": "bajar", "tool": "gee_download_export", "arguments": {"task_id": "${steps.indices.export.files.rgb.task_id}"}}]
    replies = {"gee_run_code": {"export": {"count": 2, "files": {"rgb": {"task_id": "T1"}, "ndvi": {"task_id": "T2"}}}},
               "gee_task_status": lambda args: {"task_id": args["task_id"], "state": next(polls)},
               "gee_download_export": {"files": [{"output_path": "rgb.tif"}]}}
    calls: list[tuple[str, dict]] = []

    async def call(tool, args):
        calls.append((tool, args))
        reply = replies.get(tool, {"status": "ok"})
        return (reply(args) if callable(reply) else reply), None

    async def go():
        job = recipe_runner.start("gee", _recipe(steps, [["indices", "bajar"]]), {}, perfil, call=call,
                                  route_of=lambda t: "gee")
        await recipe_runner._TASKS[job["job_id"]]
        return recipe_runner.status(job["job_id"])

    return asyncio.run(go()), calls


def test_la_receta_espera_las_exportaciones_de_gee(perfil, monkeypatch):
    st, calls = _run_gee(perfil, monkeypatch, ["RUNNING", "READY", "COMPLETED", "COMPLETED"])
    assert st["state"] == "done"
    tools = [t for t, _ in calls]
    assert tools.index("gee_download_export") > max(i for i, t in enumerate(tools) if t == "gee_task_status")
    assert calls[-1][1] == {"task_id": "T1"}                                    # baja el rgb ya terminado


def test_una_exportacion_fallida_en_google_marca_el_paso(perfil, monkeypatch):
    st, calls = _run_gee(perfil, monkeypatch, ["FAILED"])
    assert st["state"] == "error" and "termino en FAILED" in st["error"]
    assert "gee_download_export" not in [t for t, _ in calls]


def test_validacion_de_la_caja_timer():
    def problems(timer):
        step = {"id": "t", "tool": "atlas_control", "control": "timer", "timer": timer}
        return " ".join(recipes.check(_recipe([step], [])))

    assert problems({"mode": "duration", "seconds": 90}) == ""
    assert problems({"mode": "until", "time": "22:30"}) == ""
    assert problems({"mode": "file", "path": "C:/datos/a.tif"}) == ""
    assert "timer.seconds" in problems({"mode": "duration", "seconds": 0})
    assert "timer.seconds" in problems({"mode": "duration", "seconds": recipes.TIMER_MAX_S + 1})
    assert "timer.time" in problems({"mode": "until", "time": "25:00"})
    assert "timer.path" in problems({"mode": "file", "path": ""})
    assert "timer.timeout_min" in problems({"mode": "file", "path": "a.tif", "timeout_min": 0})
    assert "timer.mode" in problems({"mode": "luego"})
    assert "llave desconocida 'extra'" in problems({"mode": "duration", "seconds": 5, "extra": 1})
    assert "necesita 'timer'" in problems(None)


def test_timer_hasta_una_hora_es_hoy_o_manana():
    from datetime import datetime

    now = datetime(2026, 11, 29, 21, 0, 30)
    assert timer_step.seconds_until("22:30", now) == 89 * 60 + 30
    assert timer_step.seconds_until("20:00", now) == 23 * 3600 - 30                 # ya paso: manana
    assert timer_step.clock_text(45) == "45 s" and timer_step.clock_text(7385) == "2 h 03 min"


def test_timer_espera_y_luego_sigue(perfil, monkeypatch):
    monkeypatch.setattr(timer_step, "TICK_S", 0.02)
    steps = [{"id": "pausa", "tool": "atlas_control", "control": "timer", "timer": {"mode": "duration", "seconds": 0.2}},
             {"id": "despues", "tool": "gee_search", "arguments": {}}]
    started = time.monotonic()
    st, calls = _run(_recipe(steps, [["pausa", "despues"]]), perfil, {})
    assert st["state"] == "done" and time.monotonic() - started >= 0.2
    assert [t for t, _ in calls] == ["gee_search"]
    results = json.loads((Path(st["job_dir"]) / "results.json").read_text(encoding="utf-8"))
    assert results["pausa"]["waited_s"] >= 0.2


def test_timer_espera_el_archivo_de_un_paso_anterior(perfil, monkeypatch, tmp_path):
    monkeypatch.setattr(timer_step, "TICK_S", 0.02)
    target = tmp_path / "ws" / "llega.tif"

    async def write_later():
        await asyncio.sleep(0.1)
        target.write_bytes(b"listo")

    steps = [{"id": "lanza", "tool": "gee_search", "arguments": {}},
             {"id": "espera", "tool": "atlas_control", "control": "timer",
              "timer": {"mode": "file", "path": "${steps.lanza.output_path}", "timeout_min": 1}}]
    replies = {"gee_search": lambda args: (asyncio.get_running_loop().create_task(write_later()),
                                           {"output_path": str(target)})[1]}
    st, _ = _run(_recipe(steps, [["lanza", "espera"]]), perfil, replies)
    assert st["state"] == "done"
    results = json.loads((Path(st["job_dir"]) / "results.json").read_text(encoding="utf-8"))
    assert results["espera"]["path"] == str(target)


def test_timer_falla_si_el_archivo_no_aparece(perfil, monkeypatch, tmp_path):
    monkeypatch.setattr(timer_step, "TICK_S", 0.02)
    steps = [{"id": "espera", "tool": "atlas_control", "control": "timer",
              "timer": {"mode": "file", "path": str(tmp_path / "nunca.tif"), "timeout_min": 0.002}}]
    st, _ = _run(_recipe(steps, []), perfil, {})
    assert st["state"] == "error" and "no apareció" in st["error"]


def test_timer_se_cancela_mientras_espera():
    async def go():
        return await timer_step.wait({"mode": "duration", "seconds": 60}, None, lambda: True, lambda text: None)

    with pytest.raises(timer_step.TimerCancelled):
        asyncio.run(go())
