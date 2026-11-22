# ==============================================================================
# SCRIPT_ID: workflow_control_crs_tests
# DESCRIPTION: Control de flujo y datos de las recetas de AtlasGeo: condiciones escritas como texto, bloques
#   Notificar y Detener, condicion sin rama "no" que detiene la receta, avisos para la WebUI (events_since),
#   entradas de tipo capa (subconjunto de una base extraido al workspace), CRS por paso con reproyeccion automatica
#   y buscador de algoritmos por herramienta (normalizacion y copia guardada de la WebUI).
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/recipes.py, tools/recipe_runner.py, tools/recipe_data.py, gateway/workflow_catalog.py"}
# DEPENDENCIES: [pytest, geopandas, shapely, rasterio]
# EPSG_TARGET: 4326 / 32718 (datos de prueba)
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from atlasgeo_ai.tools import config_store, recipe_data, recipe_runner, recipes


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
    steps = [{"id": "a", "tool": "gee_composite", "arguments": {}, "crs": {"mode": "manual"}},
             {"id": "cond", "tool": "atlas_control", "control": "if", "expression": "${steps.a.scenes_used} >"},
             {"id": "fin", "tool": "atlas_control", "control": "stop"}]
    problems = " ".join(recipes.check(_recipe(steps, [["a", "cond"], ["cond", "fin"], ["fin", "a"]],
                                              {"zona": {"type": "layer", "default": {"source": "postgis", "table": "t"}}})))
    for esperado in ("CRS manual sin EPSG", "condicion incompleta", "mensaje del bloque Detener",
                     "no tiene una salida 'output_1'", "falta 'conn'"):
        assert esperado in problems, esperado
    ok = [{"id": "a", "tool": "gee_composite", "arguments": {}, "crs": {"mode": "workspace"}},
          {"id": "cond", "tool": "atlas_control", "control": "if", "expression": "${steps.a.scenes_used} >= 3"},
          {"id": "aviso", "tool": "atlas_control", "control": "notify", "message": "Listo ${steps.a.output_path}"}]
    # IF sin salida "no" es valido: si no se cumple, la receta se detiene.
    assert recipes.check(_recipe(ok, [["a", "cond"], ["cond", "aviso", "output_1"]])) == []


def test_condicion_sin_rama_no_detiene_y_avisa(perfil):
    steps = [{"id": "ndvi", "tool": "gee_composite", "arguments": {}},
             {"id": "cond", "tool": "atlas_control", "control": "if", "expression": "${steps.ndvi.scenes_used} >= 3"},
             {"id": "vector", "tool": "run_processing", "arguments": {"algorithm": "gdal:polygonize"}},
             {"id": "aviso", "tool": "atlas_control", "control": "notify", "message": "Termino con ${steps.ndvi.scenes_used}"}]
    recipe = _recipe(steps, [["ndvi", "cond"], ["cond", "vector", "output_1"], ["vector", "aviso"]])
    st, calls = _run(recipe, perfil, {"gee_composite": {"scenes_used": 1}})
    assert st["state"] == "stopped" and "no se cumplio" in st["message"] and not st["error"]
    assert [c[0] for c in calls] == ["gee_composite"]
    assert [s["status"] for s in st["steps"]] == ["done", "stopped", "skipped", "skipped"]
    events = recipe_runner.events_since(0)
    assert events[-1]["kind"] == "stopped" and "no se cumplio" in events[-1]["message"]

    st, calls = _run(recipe, perfil, {"gee_composite": {"scenes_used": 5}})
    assert st["state"] == "done" and [c[0] for c in calls] == ["gee_composite", "run_processing"]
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
    steps = [{"id": "ndvi", "tool": "gee_composite", "arguments": {}},
             {"id": "qgis", "tool": "run_processing", "arguments": {"INPUT": "${steps.ndvi.output_path}"}},
             {"id": "qgis_carga", "tool": "load_layers", "arguments": {}},
             {"id": "rust", "tool": "rustgis_run_tool", "arguments": {}},
             {"id": "rust_export", "tool": "rustgis_run_command", "arguments": {}},
             {"id": "aviso", "tool": "atlas_control", "control": "notify", "message": "listo"}]
    links = [["ndvi", "qgis"], ["qgis", "qgis_carga"], ["ndvi", "rust"], ["rust", "rust_export"],
             ["qgis_carga", "aviso"], ["rust_export", "aviso"]]
    recipe = _recipe(steps, links)
    failing = {"gee_composite": {"output_path": "x.tif"}}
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
    out, _ = recipe_data.harmonize("gee_composite", {"crs": "EPSG:4326"}, implicit, [], perfil)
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
    out, info = recipe_data.harmonize("gee_composite", {"region": str(aoi)}, {"mode": "workspace"}, [], perfil)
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
    assert "no tiene una lista" in asyncio.run(workflow_catalog.algorithms(Router(), "gee_composite", ""))["error"]


def test_webui_algoritmos_sin_programa_usa_la_copia(perfil, monkeypatch):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.routes import workflow_editor as routes

    replies = [{"ok": True, "items": [{"id": "gdal:polygonize", "title": "Polygonize"},
                                      {"id": "native:buffer", "title": "Buffer"}]}, None]

    async def fake(command, timeout=8.0):
        return replies.pop(0)

    monkeypatch.setattr(routes, "_daemon", fake)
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


@pytest.mark.parametrize("language, code", [
    ("py", "out = OUTPUTS + '/doble.txt'\nopen(out, 'w').write(str(ARGS['n'] * 2))\n"
           "print('procesando')\nprint(json.dumps({'path': out, 'valor': ARGS['n'] * 2, 'ws': WORKSPACE['name']}))"),
    ("js", "const out = OUTPUTS + '/doble.txt';\nrequire('fs').writeFileSync(out, String(ARGS.n * 2));\n"
           "console.log('procesando');\nconsole.log(JSON.stringify({ path: out, valor: ARGS.n * 2, ws: WORKSPACE.name }));"),
])
def test_caja_script_sin_servidor_python_y_javascript(perfil, language, code):
    import shutil

    if language == "js" and shutil.which("node") is None:
        pytest.skip("sin Node.js")
    steps = [{"id": "base", "tool": "gee_search", "arguments": {}},
             {"id": "calc", "tool": "atlas_control", "control": "script", "language": language, "code": code,
              "arguments": {"n": "${steps.base.count}"}},
             {"id": "uso", "tool": "run_processing", "arguments": {"INPUT": "${steps.calc.path}"}}]
    recipe = _recipe(steps, [["base", "calc"], ["calc", "uso"]])
    assert recipes.check(recipe) == []
    st, calls = _run(recipe, perfil, {"gee_search": {"count": 21}})
    assert st["state"] == "done", st
    out = Path(perfil["path"]) / "outputs" / "doble.txt"
    assert out.read_text() == "42" and Path(calls[-1][1]["INPUT"]) == out
    res = recipe_runner.previous_results(st["job_id"])["calc"]
    assert res["valor"] == 42 and res["ws"] == "ws1" and res["language"] == language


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
                                                "file": "a.txt", "language": "r"}], [])))
    assert problems.count("uno de los dos") == 2 and "debe ser .py o .js" in problems and "'py' (Python)" in problems


def test_catalogo_con_todas_las_tools_y_sesion_en_vivo_se_cierra_al_guardar(perfil):
    from types import SimpleNamespace

    from atlasgeo_ai.gateway import workflow_catalog
    from atlasgeo_ai.tools import workflow_folder, workflow_live

    routes = {"run_processing": "qgis", "get_project_context": "qgis", "execute_code": "qgis", "workflow_canvas": "__local__"}
    names = [t["name"] for s in workflow_catalog.catalog(SimpleNamespace(routes=routes, _schemas={}))["servers"]
             for t in s["tools"]]
    assert sorted(names) == ["get_project_context", "run_processing"]          # todas menos las prohibidas
    workflow_folder.set_folder(str(Path(perfil["path"]).parent / "wf"))
    session = workflow_live.begin("Mi receta")["session_id"]
    assert workflow_live.finish_for("Otra") is None
    assert workflow_live.finish_for("Mi receta")["status"] == "finished"
    assert "ya termin" in workflow_live.update(session, {"steps": []})["error"]


def test_la_decision_pasa_lo_que_entra_en_ella(perfil):
    steps = [{"id": "ndvi", "tool": "gee_composite", "arguments": {}},
             {"id": "rgb", "tool": "gee_composite", "arguments": {}},
             {"id": "validar_ndvi", "tool": "gee_validate_output", "arguments": {"path": "${steps.ndvi.output_path}"}},
             {"id": "calidad", "tool": "atlas_control", "control": "and", "arguments": {},
              "expression": ["${steps.validar_ndvi.ok}", "${steps.validar_ndvi.ok}"]},
             {"id": "cargar", "tool": "load_layers", "arguments": {"items": "${steps.calidad.passed}"}},
             {"id": "clasificar", "tool": "run_processing", "arguments": {"INPUT": "${steps.calidad.paths.validar_ndvi}"}}]
    links = [["ndvi", "validar_ndvi"], ["validar_ndvi", "calidad"], ["rgb", "calidad"], ["calidad", "cargar", "output_1"],
             ["cargar", "clasificar"]]
    replies = {"gee_composite": lambda a: {"output_path": "x.tif"},
               "gee_validate_output": lambda a: {"path": "ndvi.tif", "ok": True}}
    st, calls = _run(_recipe(steps, links), perfil, replies)
    assert st["state"] == "done", st
    cargar = next(a for t, a in calls if t == "load_layers")
    assert cargar["items"] == [{"name": "validar_ndvi", "path": "ndvi.tif"}, {"name": "rgb", "path": "x.tif"}]
    assert next(a for t, a in calls if t == "run_processing")["INPUT"] == "ndvi.tif"
    gate = recipe_runner.previous_results(st["job_id"])["calidad"]
    assert gate["result"] is True and gate["failed"] == [] and set(gate["paths"]) == {"validar_ndvi", "rgb"}
