# ==============================================================================
# SCRIPT_ID: recipes_tests
# DESCRIPTION: Recetas de AtlasGeo (.atlas.json): formato y validacion (llaves en ingles, tools prohibidas,
#   confirmaciones, referencias), registro, guardado desde el LLM, resolucion de referencias y ejecucion en el
#   gateway con un router simulado (encadenado de resultados, espera de jobs de Metashape, fallo y reanudacion,
#   cancelacion, sobrescritura confirmada, receta dentro de receta) y su lectura por el vigilante.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/recipes.py, tools/recipe_runner.py y la rama atlas de workflow_run"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from atlasgeo_ai.tools import config_store, recipe_runner, recipes, workflows

RECIPE = {
    "atlasgeo_workflow": 1,
    "name": "Ortho clip",
    "description": "Procesa el vuelo y recorta",
    "inputs": {"project": {"type": "path"}, "aoi": {"type": "path"}, "epsg": {"type": "integer", "default": 32718}},
    "steps": [
        {"id": "ortho", "tool": "metashape_run_workflow", "server": "metashape",
         "arguments": {"workflow": "Dron", "project": "${inputs.project}"}},
        {"id": "clip", "tool": "run_processing", "server": "qgis",
         "arguments": {"algorithm": "gdal:cliprasterbymasklayer",
                       "parameter": {"INPUT": "${steps.ortho.job.products.orto}", "MASK": "${inputs.aoi}",
                                     "TARGET_CRS": "EPSG:${inputs.epsg}",
                                     "OUTPUT": "${workspace.path}/outputs/orto_aoi.tif"}}},
    ],
    "outputs": {"orthomosaic": "${steps.clip.OUTPUT}"},
}
ROUTES = {"metashape_run_workflow": "metashape", "get_job_status": "metashape", "cancel_job": "metashape",
          "run_processing": "qgis", "workflow_run": "__local__"}


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    monkeypatch.setattr(recipe_runner, "WAIT_POLL_S", 0.0)
    monkeypatch.setattr(recipe_runner, "HEARTBEAT_S", 0.05)
    return tmp_path


def _write(path: Path, recipe: dict) -> Path:
    path.write_text(json.dumps(recipe), encoding="utf-8")
    return path


def test_formato_valido_y_problemas(perfil):
    assert recipes.check(RECIPE) == []
    assert recipes.check(recipes.template()) == []
    malo = {**RECIPE, "pasos": [], "steps": [
        {"id": "a", "tool": "validate_script", "arguments": {"code": "x"}},
        {"id": "a", "tool": "run_processing", "arguments": {"parameter": {"CONFIRM_DESTRUCTIVE": True}}},
        {"id": "Mal", "tool": "x", "arguments": {"v": "${steps.zzz.OUTPUT}", "w": "${inputs.nada}",
                                                "u": "${steps.a}", "t": "${otra.cosa}"}},
    ]}
    texto = " ".join(recipes.check(malo))
    for esperado in ("llave desconocida 'pasos'", "'validate_script' no se permite", "CONFIRM_DESTRUCTIVE",
                     "'id' repetido", "'id' obligatorio", "paso 'zzz'", "entrada 'nada'", "debe indicar el campo",
                     "no valida"):
        assert esperado in texto, esperado
    assert "va despues" in " ".join(recipes.check({**RECIPE, "steps": list(reversed(RECIPE["steps"]))}))
    vieja = {**RECIPE, "steps": [{"id": "ndvi", "tool": "gee_composite", "arguments": {"sensor": "sentinel2"}}]}
    assert "ya no existe; usa gee_export" in " ".join(recipes.check(vieja))      # receta anterior a la fase 3 de GEE


def test_pasos_de_codigo_con_una_sola_fuente(tmp_path):
    def problems(tool, args):
        return " ".join(recipes.check({**RECIPE, "steps": [{"id": "s", "tool": tool, "arguments": args}]}))

    assert "una sola de" not in problems("gee_run_code", {"script_id": "gee_water_mask"})
    assert "una sola de" not in problems("run_qgis_code", {"code": "print(1)"})
    assert "una sola de" not in problems("run_idl_code", {"code_file": "${inputs.script}"})
    assert "una sola de" in problems("gee_run_code", {})
    assert "una sola de" in problems("run_qgis_code", {"code": "x", "code_file": "a.py"})
    assert "una sola de" in problems("run_qgis_code", {"script_id": "x"})            # script_id solo en gee_run_code
    assert "archivo .pro" in problems("run_idl_code", {"code_file": "C:/scripts/x.py"})
    colega = tmp_path / "ndvi_colega.js"
    colega.write_text("print(1);", encoding="utf-8")
    args = recipes.inline_code_file("gee_run_code", {"code_file": str(colega), "params": {"a": 1}})
    assert args == {"params": {"a": 1}, "code": "print(1);", "lang": "js"}
    with pytest.raises(recipes.RecipeError, match="no existe"):
        recipes.inline_code_file("run_qgis_code", {"code_file": str(tmp_path / "falta.py")})


def test_referencias_y_entradas():
    ctx = {"inputs": {"n": 5, "ruta": "D:/a.tif"}, "steps": {"s": {"OUTPUT": "D:/o.tif", "lista": [1, 2]}},
           "workspace": {"path": "D:/ws", "name": "ws"}}
    assert recipes.resolve("${inputs.n}", ctx) == 5                         # referencia sola: conserva el tipo
    assert recipes.resolve({"a": "EPSG:${inputs.n}", "b": ["${steps.s.lista}"]}, ctx) == {"a": "EPSG:5", "b": [[1, 2]]}
    assert recipes.resolve("${workspace.path}/outputs/x.tif", ctx) == "D:/ws/outputs/x.tif"
    with pytest.raises(recipes.ResolveError, match="OUTPUT"):              # dice que campos tenia la respuesta
        recipes.resolve("${steps.s.SALIDA}", ctx)
    values, problems = recipes.bind_inputs(RECIPE, {"project": "D:/p.psx", "aoi": "D:/a.gpkg", "epsg": "32717"})
    assert values == {"project": "D:/p.psx", "aoi": "D:/a.gpkg", "epsg": 32717} and not problems
    _, problems = recipes.bind_inputs(RECIPE, {"aoi": "x", "sobra": 1})
    assert any("project" in p for p in problems) and any("sobra" in p for p in problems)


def test_registro_validacion_y_guardado(perfil):
    path = _write(perfil / "orto.atlas.json", RECIPE)
    res = workflows.add(str(path))
    assert res["estado"] == "ok" and res["nombre"] == "Ortho clip" and res["software"] == "atlas"
    assert res["pasos"] == ["metashape_run_workflow", "run_processing"]
    assert workflows.validate("Ortho clip")["entradas_obligatorias"] == ["project", "aoi"]
    assert not workflows.validate("Ortho clip")["valido"]
    assert workflows.validate("Ortho clip", parametros={"project": "p", "aoi": "a"})["valido"]
    (perfil / "otro.json").write_text('{"a": 1}', encoding="utf-8")            # un .json cualquiera no es receta
    assert workflows.add(str(perfil / "otro.json"))["estado"] == "invalida"

    receta = {k: v for k, v in RECIPE.items() if k not in ("atlasgeo_workflow", "name")}
    sin = workflows.save_recipe("Mi receta", receta)                    # sin carpeta de workflows: no guarda
    assert sin["estado"] == "sin_carpeta" and "carpeta de workflows" in sin["error"]
    from atlasgeo_ai.tools import workflow_folder

    workflow_folder.set_folder(str(perfil / "mis_workflows"))
    saved = workflows.save_recipe("Mi receta", receta)
    assert saved["estado"] == "ok" and Path(saved["path"]).parent == (perfil / "mis_workflows" / "atlas").resolve()
    assert json.loads(Path(saved["path"]).read_text(encoding="utf-8"))["name"] == "Mi receta"
    assert "overwrite=true" in workflows.save_recipe("Mi receta", receta)["error"]
    cambiada = {**receta, "description": "otra"}
    assert workflows.save_recipe("Mi receta", cambiada, sobrescribir=True)["actualizado"]
    assert workflows.info("Mi receta")["version"] == 2
    assert "usa otro nombre" in workflows.save_recipe("Ortho clip", receta, sobrescribir=True)["error"]
    bad = workflows.save_recipe("Mala", {"steps": [{"id": "x", "tool": "delete_file"}]})
    assert bad["estado"] == "invalida" and bad["problemas"]


class Router:
    """Router simulado: respuestas por tool; get_job_status avanza de 'running' a 'done'."""

    def __init__(self, replies=None, job_states=("running", "done")):
        self.routes = dict(ROUTES)
        self.calls: list[tuple[str, dict]] = []
        self.replies = replies or {}
        self.job_states = list(job_states)

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if name == "get_job_status":
            state = self.job_states.pop(0) if len(self.job_states) > 1 else self.job_states[0]
            reply = {"job_id": args["job_id"], "state": state, "products": {"orto": "D:/ws/orto.tif"}}
            if state == "error":
                reply["error"] = "AlignPhotos fallo"
        else:
            reply = self.replies.get(name, {"status": "ok"})
        if callable(reply):
            reply = reply(args)
        return {"isError": False, "content": [{"type": "text", "text": json.dumps(reply)}]}


@pytest.fixture()
def gateway(perfil, monkeypatch):
    from atlasgeo_ai.gateway import local_tools, pathguard, workspace
    from atlasgeo_ai.tools import confirmaciones

    ws = perfil / "ws"
    ws.mkdir()
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws1")
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: {"ws1": ws})
    monkeypatch.setattr(confirmaciones, "gate", lambda w, n: {"permitido": True, "confirmacion": None})
    workflows.add(str(_write(perfil / "orto.atlas.json", RECIPE)))
    return local_tools, ws


def _launch(local_tools, router, args):
    async def go():
        res = await local_tools._handle_workflow_run(router, args)
        if res.get("isError"):
            return res, None
        payload = json.loads(res["content"][0]["text"])
        if "job_id" not in payload:
            return res, payload
        task = recipe_runner._TASKS.get(payload["job_id"])   # pudo terminar mientras el gateway respondia
        if task is not None:
            await task
        return res, recipe_runner.status(payload["job_id"])
    return asyncio.run(go())


PARAMS = {"project": "D:/obra/vuelo.psx", "aoi": "D:/obra/aoi.gpkg"}


def test_ejecucion_encadena_pasos_y_espera_el_job(gateway):
    local_tools, ws = gateway
    router = Router({"metashape_run_workflow": {"job_id": "ms01"},
                     "run_processing": lambda a: {"OUTPUT": a["parameter"]["OUTPUT"]}})
    res, st = _launch(local_tools, router, {"name": "Ortho clip", "parameters": PARAMS})
    assert not res.get("isError") and st["state"] == "done", st
    names = [c[0] for c in router.calls]
    assert names == ["metashape_run_workflow", "get_job_status", "get_job_status", "run_processing"]
    clip = router.calls[-1][1]["parameter"]
    assert clip["INPUT"] == "D:/ws/orto.tif" and clip["TARGET_CRS"] == "EPSG:32718"
    assert clip["OUTPUT"] == f"{ws}/outputs/orto_aoi.tif" and "CONFIRM_DESTRUCTIVE" not in clip
    assert st["products"] == {"orthomosaic": f"{ws}/outputs/orto_aoi.tif"}
    assert Path(st["job_dir"]).parent == ws / ".atlasgeo" / "workflow_jobs"
    assert workflows.last_run("Ortho clip")["estado"] == "done"
    from atlasgeo_ai.tools import vigilante

    assert vigilante.resolve_job(st["job_id"]) == (st["job_id"], Path(st["job_dir"]))


def test_fallo_y_reanudacion_desde_el_paso(gateway):
    local_tools, _ = gateway
    falla = Router({"metashape_run_workflow": {"job_id": "ms01"},
                    "run_processing": {"status": "error", "error": "capa vacia"}})
    _, st = _launch(local_tools, falla, {"name": "Ortho clip", "parameters": PARAMS})
    assert st["state"] == "error" and st["paso_fallido"] == 2 and "capa vacia" in st["error"]
    assert workflows.last_run("Ortho clip")["paso_fallido"] == 2
    ok = Router({"run_processing": {"OUTPUT": "D:/x.tif"}})
    _, st = _launch(local_tools, ok, {"name": "Ortho clip", "parameters": PARAMS, "from_step": 2,
                                      "confirm_overwrite": True})
    assert st["state"] == "done" and [c[0] for c in ok.calls] == ["run_processing"]   # no repite Metashape
    assert ok.calls[0][1]["parameter"]["INPUT"] == "D:/ws/orto.tif"                    # usa el resultado anterior
    assert ok.calls[0][1]["parameter"]["CONFIRM_DESTRUCTIVE"] is True
    assert [s["status"] for s in st["steps"]] == ["reused", "done"]


def test_job_largo_que_falla_y_cancelacion(gateway):
    local_tools, _ = gateway
    router = Router({"metashape_run_workflow": {"job_id": "ms01"}}, job_states=("running", "error"))
    _, st = _launch(local_tools, router, {"name": "Ortho clip", "parameters": PARAMS})
    assert st["state"] == "error" and st["paso_fallido"] == 1 and "AlignPhotos" in st["error"]

    lento = Router({"metashape_run_workflow": {"job_id": "ms02"}}, job_states=("running",))

    async def go():
        res = await local_tools._handle_workflow_run(lento, {"name": "Ortho clip", "parameters": PARAMS})
        job_id = json.loads(res["content"][0]["text"])["job_id"]
        await asyncio.sleep(0.05)
        assert recipe_runner.request_cancel(job_id)["state"] == "cancelando"
        await recipe_runner._TASKS[job_id]
        return recipe_runner.status(job_id)

    st = asyncio.run(go())
    assert st["state"] == "cancelled" and ("cancel_job", {"job_id": "ms02"}) in lento.calls


def test_validacion_del_gateway(gateway, perfil):
    local_tools, _ = gateway
    router = Router()
    del router.routes["run_processing"]
    res, _ = _launch(local_tools, router, {"name": "Ortho clip", "parameters": PARAMS})
    assert res["isError"] and "run_processing" in res["content"][0]["text"] and not router.calls
    res, _ = _launch(local_tools, Router(), {"name": "Ortho clip"})
    assert res["isError"] and "project" in res["content"][0]["text"]
    anidada = {**RECIPE, "name": "Anidada", "inputs": {},
               "steps": [{"id": "otra", "tool": "workflow_run", "arguments": {"name": "Ortho clip"}}], "outputs": {}}
    workflows.add(str(_write(perfil / "anidada.atlas.json", anidada)))
    res, _ = _launch(local_tools, Router(), {"name": "Anidada", "validate_only": True})
    assert "no puede lanzar otra receta" in " ".join(json.loads(res["content"][0]["text"])["problemas"])


def test_nombres_anteriores_en_espanol_siguen_funcionando(gateway):
    from atlasgeo_ai.tools import confirmaciones, workflow_args

    assert workflow_args.english({"nombre": "a", "desde_paso": 2, "accion": "cancelar", "name": "b",
                                  "reintento": {"forzar": True}}) == {
        "name": "b", "from_step": 2, "action": "cancel", "retry": {"force": True}}   # el ingles gana
    local_tools, _ = gateway
    router = Router({"metashape_run_workflow": {"job_id": "ms01"}, "run_processing": {"OUTPUT": "D:/x.tif"}})
    res, st = _launch(local_tools, router, {"nombre": "Ortho clip", "parametros": PARAMS})
    assert not res.get("isError") and st["state"] == "done"
    job = json.loads(asyncio.run(local_tools._handle_workflow_job({"job_id": st["job_id"], "accion": "cancelar"}))
                     ["content"][0]["text"])
    assert job["state"] == "done" and "ya habia terminado" in job["nota"]
    item = {"reintento": {"desde_paso": 2, "parametros": {"aoi": "x"}, "otra": 1}}
    retry = {k: v for k, v in workflow_args.english(item["reintento"]).items() if k in confirmaciones.RETRY_KEYS}
    assert retry == {"from_step": 2, "parameters": {"aoi": "x"}}


def test_metashape_recibe_sus_propios_argumentos(perfil):
    from atlasgeo_ai.gateway import local_tools

    call = local_tools._adapter_call({"software": "metashape", "nombre": "Dron"},
                                     {"project": "p.psx", "from_step": 3, "validate_only": True, "force": True,
                                      "fixed_calibration": True})
    assert call == {"workflow": "Dron", "project": "p.psx", "desde_paso": 3, "solo_validar": True, "forzar": True,
                    "calibracion_fija": True}


def test_respuesta_con_aviso_antes_del_json():
    from atlasgeo_ai.gateway import tool_results

    res = {"isError": False, "content": [
        {"type": "text", "text": "AVISO de RustGIS: sigue sin ventana (proyecto propio en memoria)."},
        {"type": "text", "text": '{"layersAdded": ["Slice Raster"], "result": {"layers": [2]}}'}]}
    assert tool_results.payload(res)["layersAdded"] == ["Slice Raster"]
    assert tool_results.payload({"isError": False, "content": [{"type": "text", "text": "sin json"}]}) is None


def test_respuestas_en_lista_quedan_en_items():
    from atlasgeo_ai.gateway import local_tools

    def res(*texts):
        return {"isError": False, "content": [{"type": "text", "text": t} for t in texts]}

    assert local_tools._recipe_payload(res('[{"id": "S2A_1"}, {"id": "S2B_2"}]'))["items"][1]["id"] == "S2B_2"
    assert local_tools._recipe_payload(res('{"id": "a"}', '{"id": "b"}'))["items"] == [{"id": "a"}, {"id": "b"}]
    assert local_tools._recipe_payload(res("Resultado de ejecucion: UPDATE 3")) == {"text": "Resultado de ejecucion: UPDATE 3"}
    assert local_tools._recipe_payload(res("AVISO de RustGIS.", '{"layersAdded": ["x"]}'))["layersAdded"] == ["x"]


def test_rutas_pegadas_con_comillas_se_limpian():
    receta = {"inputs": {"aoi": {"type": "path", "default": '"C:\datos\aoi.geojson"'},
                         "dem": {"type": "path"}, "nombre": {"type": "string", "default": '"tal cual"'}}}
    values, problems = recipes.bind_inputs(receta, {"dem": "  'D:/dem.tif' "})
    assert not problems
    assert values == {"aoi": "C:\datos\aoi.geojson", "dem": "D:/dem.tif", "nombre": '"tal cual"'}   # solo rutas
    assert recipes.clean_path('"a"') == "a" and recipes.clean_path('"a') == '"a' and recipes.clean_path(3) == 3


def test_download_assets_baja_solo_las_bandas_elegidas():
    import pytest

    todas = {"red": "u1", "nir08": "u2", "qa_pixel": "u3", "blue": "u4"}
    out = recipes.filter_bands("download_assets", {"assets": todas, "bands": ["red", "qa_pixel"], "output_dir": "x"})
    assert out == {"assets": {"red": "u1", "qa_pixel": "u3"}, "output_dir": "x"}            # `bands` no va a la tool
    assert recipes.filter_bands("download_assets", {"assets": todas, "bands": []})["assets"] == todas   # vacio = todas
    assert recipes.filter_bands("clip_raster", {"bands": ["red"]}) == {"bands": ["red"]}   # otras tools: sin cambios
    with pytest.raises(recipes.RecipeError, match="no tiene las bandas swir"):
        recipes.filter_bands("download_assets", {"assets": todas, "bands": ["swir"]})


def test_las_cajas_de_codigo_de_una_receta_llevan_su_motivo():
    args = recipes.with_code_reason("run_arcpy_code", {"code": "print(1)"}, "renombrar")
    assert "Caja renombrar de una receta" in args["reason"] and len(args["reason"].split()) >= 5
    assert recipes.with_code_reason("run_qgis_code", {"code": "x", "reason": "propio"}, "a")["reason"] == "propio"
    assert "reason" not in recipes.with_code_reason("gee_run_code", {"code": "x"}, "a")     # su tool no lo pide
    assert recipes.CODE_TOOLS["run_arcpy_code"] == (".py",)


def test_receta_guardada_con_execute_code_se_lee_con_run_qgis_code(tmp_path):
    receta = {recipes.FORMAT_KEY: 1, "steps": [{"id": "c", "tool": "execute_code", "arguments": {"code": "print(1)"}},
                                               {"id": "b", "tool": "run_processing", "arguments": {}}]}
    path = tmp_path / "vieja.atlas.json"
    path.write_text(json.dumps(receta), encoding="utf-8")
    assert [s["tool"] for s in recipes.load(path)["steps"]] == ["run_qgis_code", "run_processing"]
    assert receta["steps"][0]["tool"] == "execute_code"                      # el original no se toca
    assert recipes.upgrade({"steps": [{"tool": "run_processing"}]}) == {"steps": [{"tool": "run_processing"}]}
    assert not [p for p in recipes.check(receta) if "execute_code" in p]     # tampoco al validarla sin cargarla


def test_poda_los_jobs_terminados_viejos_y_conserva_la_ultima_corrida(tmp_path, monkeypatch):
    """workflow_jobs y jobs.json no crecen sin fin: se borra lo terminado hace mas de 24 h, salvo la ultima corrida
    de cada workflow (from_step la necesita) y lo que sigue corriendo."""
    import json
    import time

    from atlasgeo_ai.tools import recipe_runner

    monkeypatch.setattr(recipe_runner, "index_path", lambda: tmp_path / "jobs.json")
    viejo = time.time() - 30 * 3600
    jobs = {"a1": ("wf", "2026-01-01T00", "done", viejo), "a2": ("wf", "2026-01-02T00", "error", viejo),
            "b1": ("otro", "2026-01-01T00", "done", viejo), "c1": ("wf", "2026-01-01T12", "done", time.time())}
    idx = {}
    for job_id, (wf, started, state, ended) in jobs.items():
        folder = tmp_path / job_id
        folder.mkdir()
        (folder / "progress.json").write_text(json.dumps({"state": state, "ended_at": ended}))
        idx[job_id] = {"dir": str(folder), "workflow": wf, "workspace": "ws", "started_at": started}
    idx["perdido"] = {"dir": str(tmp_path / "no_existe"), "workflow": "wf", "workspace": "ws", "started_at": "2025"}
    (tmp_path / "jobs.json").write_text(json.dumps(idx))

    assert recipe_runner.prune_finished() == 2           # a1 (viejo) y la entrada sin carpeta
    left = json.loads((tmp_path / "jobs.json").read_text())
    assert sorted(left) == ["a2", "b1", "c1"]            # a2/b1 = ultima corrida de su workflow; c1 = reciente
    assert not (tmp_path / "a1").exists()
