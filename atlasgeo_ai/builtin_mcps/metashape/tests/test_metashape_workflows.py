# ==============================================================================
# SCRIPT_ID: metashape_workflows_tests
# DESCRIPTION: Workflows de Metashape (F2-F4) con el Metashape simulado: validacion de orden y dependencias,
#   lectura de parametros anidados, ejecucion fase por fase con Metashape.Tasks (pasos compuestos, enums por
#   numero, parametros ignorados), fallo con paso_fallido y retomar, reporte final y registro en el cerebro;
#   configuracion por workspace y modo vigilante (eventos, despertar solo ante error/atasco/fin).
# INPUTS: {}
# OUTPUTS: {"asserts": "atlasgeo_metashape/batch.py, ops/workflow.py, tools/automatizacion.py, tools/vigilante.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import batch, dispatch
from atlasgeo_ai.builtin_mcps.metashape.ops import processing, project, workflow
from atlasgeo_ai.builtin_mcps.metashape.tests.conftest import wait_job
from atlasgeo_ai.tools import automatizacion, config_store, resources, vigilante, workflows

RECETA = """<?xml version="1.0" encoding="UTF-8"?>
<batchjobs version="2.2.1" save_project="true">
  <job name="AlignPhotos" target="all"><mask_tiepoints>false</mask_tiepoints></job>
  <job name="BuildPointCloud" target="all"><downscale>2</downscale><point_confidence>true</point_confidence>
    <reuse_depth>true</reuse_depth></job>
  <job name="BuildDem" target="all"><downscale>2</downscale>
    <projection><crs>EPSG::32718</crs><surface>0</surface><radius>1</radius></projection></job>
  <job name="BuildOrthomosaic" target="all"><surface_data>4</surface_data><refine_seamlines>true</refine_seamlines></job>
</batchjobs>
"""
DESORDENADA = """<?xml version="1.0"?><batchjobs version="2.2.1" save_project="true">
  <job name="AlignPhotos" target="all"/><job name="BuildPanorama" target="all"/>
  <job name="BuildPointCloud" target="all"/><job name="BuildTexture" target="all"/>
  <job name="BuildDem" target="all"/><job name="BuildOrthomosaic" target="all"/></batchjobs>"""


@pytest.fixture()
def receta(env, monkeypatch):
    tmp, photos = env
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp / "perfil" / "atlasgeo_config.json")
    xml = tmp / "recetas" / "dem_orto.xml"
    xml.parent.mkdir()
    xml.write_text(RECETA, encoding="utf-8")
    workflows.add(str(xml), "DEM y orto")
    return tmp, photos, xml


def _proyecto_con_fotos(tmp: Path, photos: Path) -> Path:
    psx = tmp / "obra" / "vuelo.psx"
    project.create_impl(str(psx), "Vuelo", None, False, "headless")
    st = wait_job(processing.run_stage_impl(str(psx), "add_photos", None, {"photos_dir": str(photos)},
                                            "headless")["job_id"])
    assert st["state"] == "done", st
    return psx


# ---- F2: validacion y lectura --------------------------------------------------------------------------------
def test_parametros_anidados_se_leen_como_dict(receta):
    pasos = workflows.info("DEM y orto")["pasos"]
    assert pasos[2]["params"]["projection"] == {"crs": "EPSG::32718", "surface": "0", "radius": "1"}
    assert pasos[3]["params"]["surface_data"] == "4"


def test_validacion_detecta_orden_y_pasos_dudosos():
    res = batch.validate([{"paso": n, "params": {}} for n in
                          ("AlignPhotos", "BuildPanorama", "BuildPointCloud", "BuildTexture", "BuildDem",
                           "BuildOrthomosaic")])
    estados = {s["paso"]: s["estado"] for s in res["pasos"]}
    assert not res["valido"] and estados["BuildTexture"] == "error" and estados["BuildPanorama"] == "aviso"
    assert estados["BuildOrthomosaic"] == "ok"                     # el DEM anterior sirve de superficie
    assert batch.validate([{"paso": "BuildOrthomosaic", "params": {}}], ["fotos", "alineado"])["errores"] == 1
    assert batch.validate([{"paso": "BuildOrthomosaic", "params": {}}], ["malla"])["valido"]
    assert batch.validate([{"paso": "PasoRaro", "params": {}}])["pasos"][0]["estado"] == "aviso"


def test_workflow_validate_del_registro(receta, tmp_path):
    assert workflows.validate("DEM y orto")["valido"]
    mala = tmp_path / "mala.xml"
    mala.write_text(DESORDENADA, encoding="utf-8")
    workflows.add(str(mala), "Mala")
    res = workflows.validate("Mala")
    assert not res["valido"] and res["errores"] == 1


# ---- F2/F4: ejecucion, retomar, reporte y cerebro --------------------------------------------------------------
def test_ejecuta_fase_por_fase_con_reporte_y_cerebro(receta):
    tmp, photos, _ = receta
    psx = _proyecto_con_fotos(tmp, photos)
    res = workflow.run_impl("DEM y orto", str(psx), None, 1, "headless", False, False, True)
    assert "job_id" in res, res
    st = wait_job(res["job_id"])
    assert st["state"] == "done", st
    pasos = st["products"]["pasos"]
    assert [p["estado"] for p in pasos] == ["hecho"] * 4
    assert pasos[2]["parametros_ignorados"] == ["downscale"]           # BuildDem no tiene downscale en la API
    assert Path(st["products"]["reporte_atlasgeo"]).is_file()
    assert "Reporte AtlasGeo" in Path(st["products"]["reporte_atlasgeo"]).read_text(encoding="utf-8")
    assert Path(st["products"]["reporte_metashape"]).is_file()
    from atlasgeo_ai.brain import get_brain

    brain = get_brain()
    assert brain.learning.get_node("workflow:dem_y_orto")["meta"]["software"] == "metashape"
    assert any(e["rel"] == "uses" and e["dst"] == "workflow:dem_y_orto" for e in brain.learning.edges())


def test_paso_fallido_y_retomar_desde_ahi(receta, monkeypatch):
    tmp, photos, _ = receta
    psx = _proyecto_con_fotos(tmp, photos)
    monkeypatch.setenv("FAKE_METASHAPE_FAIL_TASK", "BuildDem")
    st = wait_job(workflow.run_impl("DEM y orto", str(psx), None, 1, "headless", False, False, False)["job_id"])
    assert st["state"] == "error" and st["paso_fallido"] == 3, st
    assert [p["estado"] for p in st["pasos"]][:3] == ["hecho", "hecho", "error"]
    monkeypatch.delenv("FAKE_METASHAPE_FAIL_TASK")
    res = workflow.run_impl("DEM y orto", str(psx), None, 3, "headless", False, False, False)
    st = wait_job(res["job_id"])
    assert st["state"] == "done" and [p["estado"] for p in st["products"]["pasos"]] == \
        ["omitido", "omitido", "hecho", "hecho"]


def test_no_lanza_un_workflow_que_fallaria(receta, tmp_path):
    tmp, photos, _ = receta
    psx = _proyecto_con_fotos(tmp, photos)
    mala = tmp_path / "mala.xml"
    mala.write_text(DESORDENADA, encoding="utf-8")
    res = workflow.run_impl(str(mala), str(psx), None, 1, "headless", False, False, False)
    assert "fallarian" in res["error"] and res["validacion"]["errores"] == 1
    assert workflow.run_impl("DEM y orto", str(psx), None, 9, "headless", False, False, False)["error"]
    v = workflow.run_impl("DEM y orto", str(psx), None, 1, "headless", True, False, False)
    assert v["valido"] and v["estado_inicial"] == ["fotos"]


def test_enum_por_numero_y_proyeccion_en_el_runtime(fake_metashape, tmp_path):
    M = fake_metashape
    task, used = batch._make_task(M, "BuildOrthomosaic", {"surface_data": "4", "refine_seamlines": "true",
                                                          "inexistente": "1"})
    assert task.refine_seamlines is True and used == {"surface_data", "refine_seamlines"}
    proj = batch._projection(M, {"crs": "EPSG::32718", "surface": "1", "radius": "2"})
    assert proj.crs.name == "EPSG::32718" and proj.type == "Cylindrical" and proj.radius == 2.0
    doc = M.Document()
    doc.addChunk()
    doc.save(str(tmp_path / "p.psx"))
    res = dispatch.run(M, doc, {"op": "batch", "params": {"pasos": [{"paso": "AlignPhotos", "params": {}}],
                                                          "desde": 5}}, live=False)
    assert not res["ok"] and "desde_paso" in res["error"]


# ---- F3: automatizacion por workspace y vigilante ---------------------------------------------------------------
@pytest.fixture()
def ws(perfil, monkeypatch):
    monkeypatch.setattr(config_store, "CONFIG_PATH", perfil / "perfil" / "atlasgeo_config.json")
    root = perfil / "obra"
    root.mkdir()
    resources.add_workspace("Obra", str(root))
    return root


def test_configuracion_por_workspace(ws):
    assert automatizacion.get("Obra") == {"workspace": "Obra", "errores": "confirmar", "vigilante": False}
    res = automatizacion.set_("Obra", "resolver", True)
    assert res["errores"] == "resolver" and res["vigilante"] is True
    saved = json.loads((ws / ".atlasgeo" / "settings.json").read_text(encoding="utf-8"))
    assert saved["automatizacion"] == {"errores": "resolver", "vigilante": True}
    assert "errores" in automatizacion.set_("Obra", "magia")["error"]
    assert "no registrado" in automatizacion.set_("Nada", "resolver")["error"]
    assert automatizacion.for_path(ws / "sub" / "x")["errores"] == "resolver"


def _job_dir(root: Path, **progress) -> Path:
    jd = root / "_atlasgeo_jobs" / "abc123"
    jd.mkdir(parents=True, exist_ok=True)
    (jd / "progress.json").write_text(json.dumps({"state": "running", "stage": "x", "updated_at": time.time(),
                                                  **progress}), encoding="utf-8")
    return jd


def test_vigilante_despierta_ante_error_con_la_politica_del_workspace(ws, monkeypatch):
    monkeypatch.setattr(vigilante, "notify", lambda *a: None)
    automatizacion.set_("Obra", "confirmar", True)
    jd = _job_dir(ws, state="error", error="sin memoria", paso_fallido=3, workflow="DEM y orto")
    ev = vigilante.watch(str(jd), interval=0.01)
    assert ev["tipo"] == "error" and ev["paso_fallido"] == 3 and ev["politica_errores"] == "confirmar"
    assert "ESPERA su confirmacion" in ev["accion"] and "desde_paso=3" in ev["accion"]
    pend = vigilante.pending("Obra")
    assert len(pend) == 1 and pend[0]["tipo"] == "error" and vigilante.pending("Obra") == []


def test_vigilante_anota_fases_sin_despertar_y_despierta_al_terminar(ws, monkeypatch):
    monkeypatch.setattr(vigilante, "notify", lambda *a: None)
    jd = _job_dir(ws, stage="1/4 AlignPhotos")
    assert vigilante.watch(str(jd), interval=0.01, max_s=0.05)["tipo"] == "sigue"
    _job_dir(ws, state="done", stage="Terminado")
    ev = vigilante.watch(str(jd), interval=0.01)
    assert ev["tipo"] == "fin" and "Verifica" in ev["accion"]
    lines = [json.loads(x) for x in (ws / ".atlasgeo" / "eventos.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["tipo"] for e in lines] == ["fase", "fin"]


def test_vigilante_detecta_atasco_y_proceso_muerto(ws, monkeypatch):
    monkeypatch.setattr(vigilante, "notify", lambda *a: None)
    jd = _job_dir(ws, updated_at=time.time() - 3600)
    assert vigilante.watch(str(jd), interval=0.01, stall_min=30)["tipo"] == "atascado"
    jd = _job_dir(ws)
    (jd / "pid").write_text("999999", encoding="utf-8")
    monkeypatch.setattr(vigilante, "_pid_alive", lambda d: False)
    ev = vigilante.watch(str(jd), interval=0.01)
    assert ev["tipo"] == "error" and "termino sin cerrar" in ev["error"]


def test_job_watch_respeta_el_modo_vigilante(ws):
    from atlasgeo_ai.gateway import local_tools

    jd = _job_dir(ws)
    res = json.loads(asyncio.run(local_tools._handle_job_watch({"job_id": str(jd)}))["content"][0]["text"])
    assert res["vigilante"] is False
    automatizacion.set_("Obra", "resolver", True)
    res = json.loads(asyncio.run(local_tools._handle_job_watch({"job_id": str(jd)}))["content"][0]["text"])
    assert res["vigilante"] is True and "atlasgeo_ai.tools.vigilante" in res["comando"]
    assert "segundo plano" in res["instrucciones"].lower()
    assert asyncio.run(local_tools._handle_job_watch({"job_id": "nada"}))["isError"]


def test_cli_y_webui_de_automatizacion(ws, capsys):
    from atlasgeo_ai.tools import console
    from atlasgeo_ai.views.cli.main import _run_command
    from atlasgeo_ai.views.cli.parser import build_parser
    from atlasgeo_ai.views.webui import registry

    _run_command("workspace", build_parser().parse_args(["workspace", "config", "Obra", "--errores", "resolver",
                                                         "--vigilante", "on"]))
    assert "errores=resolver" in capsys.readouterr().out and automatizacion.get("Obra")["vigilante"] is True
    html = registry.render("workspaces", console.state())
    assert 'data-kind="set-automation"' in html and "resuelve solo" in html
    assert 'data-modal-tpl="tpl-automation"' in html and '<template id="tpl-automation">' in html
    assert html.index("data-modal-tpl") < html.index("Crear espacio de trabajo")      # el boton va arriba
    assert '&quot;vigilante&quot;: true' in html                                  # rellena la config actual
    for kind in ("set-automation", "validate-workflow"):
        assert kind in console.HANDLERS and kind in console.TITLES
