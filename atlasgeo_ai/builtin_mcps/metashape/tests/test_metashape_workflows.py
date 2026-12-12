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

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import batch, calibration, crs, dispatch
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
    node = brain.learning.get_node("workflow:dem_y_orto")
    assert node["meta"]["software"] == "metashape"
    assert "Ultima corrida:** done" in node["body"]                               # y queda dentro del mismo nodo
    assert not brain.learning.nodes(type="job")                                   # sin un nodo por corrida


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


def test_align_degenerado_falla_y_calibracion_fija_lo_resuelve(receta, monkeypatch):
    """Vuelo nadir sin GCP: la autocalibracion lleva la focal a una fraccion del EXIF (DEM aplastado con RMSE de
    camaras 0). El paso AlignPhotos debe fallar con el diagnostico, y calibracion_fija=true debe resolverlo."""
    tmp, photos, _ = receta
    psx = _proyecto_con_fotos(tmp, photos)
    monkeypatch.setenv("FAKE_METASHAPE_FOCAL_DRIFT", "-0.95")
    st = wait_job(workflow.run_impl("DEM y orto", str(psx), None, 1, "headless", False, False, False)["job_id"])
    assert st["state"] == "error" and st["paso_fallido"] == 1, st
    assert "calibracion_fija" in st["error"] and "-95 %" in st["error"]
    assert st["pasos"][0]["calibracion"][0]["deriva_pct"] == -95.0
    res = workflow.run_impl("DEM y orto", str(psx), None, 1, "headless", False, False, False, calibracion_fija=True)
    st = wait_job(res["job_id"])
    assert st["state"] == "done", st
    assert [p["estado"] for p in st["products"]["pasos"]] == ["hecho"] * 4


def test_deriva_de_focal():
    class Cal:
        f = 91.0

    class Sensor:
        label, focal_length, pixel_width, calibration, fixed_calibration = "cam", 13.2, 0.0066, Cal(), False

    d = calibration.focal_drift([Sensor()])[0]
    assert d["f_exif_px"] == 2000.0 and d["deriva_pct"] == -95.5
    assert calibration.focal_collapse([Sensor()])
    Sensor.fixed_calibration = True
    assert not calibration.focal_collapse([Sensor()])
    Cal.f, Sensor.fixed_calibration = 2080.0, False
    assert not calibration.focal_collapse([Sensor()])            # 4 % es una autocalibracion normal
    Sensor.calibration = None
    assert calibration.focal_drift([Sensor()]) == []


def test_proyeccion_vacia_del_xml_usa_la_del_chunk():
    """El GUI guarda <projection/> vacio cuando el DEM/orto van en el sistema del chunk: hay que usar la del chunk
    (con su altura, p. ej. UTM + EGM2008), no dejar el producto solo con el CRS horizontal."""
    assert not batch.uses_own_projection({})
    assert not batch.uses_own_projection({"projection": ""})
    assert not batch.uses_own_projection({"projection": {"surface": "0"}})
    assert batch.uses_own_projection({"projection": {"crs": "EPSG::32718", "surface": "0"}})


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
    assert automatizacion.get("Obra") == {"workspace": "Obra", "errores": "confirmar", "vigilante": False,
                                          "fotogrametria": automatizacion.FOTO_DEFAULTS}
    res = automatizacion.set_("Obra", "resolver", True)
    assert res["errores"] == "resolver" and res["vigilante"] is True
    saved = json.loads((ws / ".atlasgeo" / "settings.json").read_text(encoding="utf-8"))
    assert saved["automatizacion"] == {"errores": "resolver", "vigilante": True}
    assert "errores" in automatizacion.set_("Obra", "magia")["error"]
    assert "no registrado" in automatizacion.set_("Nada", "resolver")["error"]
    assert automatizacion.for_path(ws / "sub" / "x")["errores"] == "resolver"


def test_fotogrametria_del_workspace_la_usa_metashape(ws, monkeypatch):
    f = automatizacion.set_("Obra", geoide="egm2008", calibracion_fija=True)["fotogrametria"]
    assert f == {"geoide": "EGM2008", "calibracion_fija": True}
    assert automatizacion.get("Obra")["errores"] == "confirmar"                      # no pisa la automatizacion
    assert automatizacion.set_("Obra", geoide="ninguno")["fotogrametria"]["geoide"] == ""
    assert "geoide" in automatizacion.set_("Obra", geoide="WGS99")["error"]

    automatizacion.set_("Obra", geoide="EGM2008")
    lanzados = []
    monkeypatch.setattr(processing.jobs, "start", lambda op, params, *a, **k: lanzados.append(params) or {"job_id": "x"})
    fotos = ws / "fotos"
    fotos.mkdir()
    for i in range(3):
        (fotos / f"f{i}.jpg").write_bytes(b"x")
    psx = ws / "vuelo.psx"
    psx.write_text("{}", encoding="utf-8")
    processing.run_stage_impl(str(psx), "add_photos", None, {"photos_dir": str(fotos)}, "headless")
    processing.run_stage_impl(str(psx), "add_photos", None, {"photos_dir": str(fotos), "geoide": "EGM96",
                                                             "altura_fotos": "nivel_mar"}, "headless")
    processing.process_photos_impl(str(fotos), str(ws / "salida"), "v", "medium", None, None, False, False, False,
                                   "headless")
    assert [(p.get("geoide"), p.get("altura_fotos")) for p in lanzados] == [
        ("EGM2008", "elipsoidal"),                    # geoide del workspace = las fotos traen altura elipsoidal
        ("EGM96", "nivel_mar"),                       # lo pedido en el chat manda
        ("EGM2008", "elipsoidal")]
    assert lanzados[2]["calibracion_fija"] is True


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
    assert "job_confirmation" in ev["accion"] and "from_step=3" in ev["accion"]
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
                                                         "--vigilante", "on", "--geoide", "EGM2008",
                                                         "--calibracion-fija", "on"]))
    out = capsys.readouterr().out
    assert "errores=resolver" in out and "geoide=EGM2008" in out and automatizacion.get("Obra")["vigilante"] is True
    html = registry.render("workspaces", console.state())
    assert 'data-kind="set-automation"' in html and "resuelve solo" in html and "EGM2008" in html
    assert 'data-modal-select="Obra"' in html and '<template id="tpl-automation">' in html   # boton en la fila
    assert 'name="altura_fotos"' not in html and 'name="geoide"' in html and 'name="calibracion_fija"' in html
    assert '&quot;vigilante&quot;: true' in html and '&quot;geoide&quot;: &quot;EGM2008&quot;' in html
    for kind in ("set-automation", "validate-workflow", "decide-confirmation"):
        assert kind in console.HANDLERS and kind in console.TITLES


# ---- Politica "pedir confirmacion": propuesta, decision del usuario y bloqueo del reintento ---------------------
def _fallo(nombre: str) -> None:
    workflows.record_run(nombre, {"job_id": "j1", "state": "error", "error": "sin memoria", "paso_fallido": 3})


def test_confirmar_bloquea_el_reintento_hasta_que_el_usuario_aprueba(ws, tmp_path):
    from atlasgeo_ai.tools import confirmaciones

    xml = tmp_path / "r.xml"
    xml.write_text(RECETA, encoding="utf-8")
    workflows.add(str(xml), "Receta")
    assert confirmaciones.gate("Obra", "Receta")["permitido"]                 # sin fallos previos
    _fallo("Receta")
    gate = confirmaciones.gate("Obra", "Receta")
    assert not gate["permitido"] and "propose" in gate["error"]
    item = confirmaciones.proponer("Obra", "Receta", "Bajo la calidad de la nube a media.",
                                   {"desde_paso": 3, "otra": 1})
    assert item["estado"] == "esperando_confirmacion" and item["reintento"] == {"from_step": 3}
    assert item["job_id"] == "j1" and item["paso_fallido"] == 3
    assert "espera la decision" in confirmaciones.gate("Obra", "Receta")["error"]
    assert [i["id"] for i in confirmaciones.listing()] == [item["id"]]
    assert vigilante.wait_decision("Obra", item["id"], 0.01, max_s=0.05)["sigue_esperando"]
    assert confirmaciones.decidir("Obra", item["id"], True, "webui")["estado"] == "aprobada"
    assert "ya esta aprobada" in confirmaciones.decidir("Obra", item["id"], False)["error"]
    gate = confirmaciones.gate("Obra", "Receta")
    assert gate["permitido"] and gate["confirmacion"] == item["id"] and gate["reintento"] == {"from_step": 3}
    ev = vigilante.wait_decision("Obra", item["id"], 0.01)
    assert ev["estado"] == "aprobada" and "from_step" in ev["accion"]
    confirmaciones.mark_executed("Obra", item["id"], "j2")
    assert confirmaciones.get("Obra", item["id"])["estado"] == "ejecutada"
    automatizacion.set_("Obra", "resolver", False)                         # resolver: nunca bloquea
    _fallo("Receta")
    assert confirmaciones.gate("Obra", "Receta")["permitido"]


def test_rechazar_y_proponer_de_nuevo_reemplaza(ws, tmp_path):
    from atlasgeo_ai.tools import confirmaciones

    xml = tmp_path / "r.xml"
    xml.write_text(RECETA, encoding="utf-8")
    workflows.add(str(xml), "Receta")
    _fallo("Receta")
    a = confirmaciones.proponer("Obra", "Receta", "Primera idea")
    b = confirmaciones.proponer("Obra", "Receta", "Segunda idea")
    assert confirmaciones.get("Obra", a["id"])["estado"] == "rechazada"
    assert confirmaciones.decidir("Obra", b["id"], False)["estado"] == "rechazada"
    assert not confirmaciones.gate("Obra", "Receta")["permitido"]
    assert "vacia" in confirmaciones.proponer("Obra", "Receta", " ")["error"]
    assert "No hay un workflow" in confirmaciones.proponer("Obra", "Nada", "x")["error"]


def test_tool_job_confirmation_y_workflow_run_bloqueado(ws, tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import local_tools, workspace

    xml = tmp_path / "r.xml"
    xml.write_text(RECETA, encoding="utf-8")
    workflows.add(str(xml), "Receta")
    _fallo("Receta")
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Obra")

    class Router:
        calls: list = []

        async def call_tool(self, name, args):
            self.calls.append((name, args))
            return {"isError": False, "content": [{"type": "text", "text": json.dumps({"job_id": "j2"})}]}

    router = Router()
    res = asyncio.run(local_tools._handle_workflow_run(router, {"nombre": "Receta"}))
    assert res["isError"] and "propose" in res["content"][0]["text"] and not router.calls
    out = json.loads(asyncio.run(local_tools._handle_job_confirmation(
        {"accion": "proponer", "workflow": "Receta", "propuesta": "Retomo en el DEM", "reintento": {"desde_paso": 3}}
    ))["content"][0]["text"])
    assert "--confirmacion" in out["esperar"] and out["estado"] == "esperando_confirmacion"
    pend = json.loads(asyncio.run(local_tools._handle_job_confirmation({"accion": "estado"}))["content"][0]["text"])
    assert len(pend["pendientes"]) == 1
    asyncio.run(local_tools._handle_job_confirmation({"accion": "aprobar", "id": out["id"]}))
    res = asyncio.run(local_tools._handle_workflow_run(router, {"nombre": "Receta", "desde_paso": 3}))
    assert not res.get("isError") and router.calls[-1] == ("metashape_run_workflow",
                                                          {"workflow": "Receta", "desde_paso": 3})
    from atlasgeo_ai.tools import confirmaciones

    assert confirmaciones.get("Obra", out["id"])["estado"] == "ejecutada"


def test_workflow_run_con_calltoolresult_real(ws, tmp_path, monkeypatch):
    """El router real devuelve CallToolResult (pydantic), no dict: no debe romper y debe leer job_id y errores."""
    from mcp.types import CallToolResult, TextContent

    from atlasgeo_ai.gateway import local_tools, tool_results, workspace

    xml = tmp_path / "r.xml"
    xml.write_text(RECETA, encoding="utf-8")
    workflows.add(str(xml), "Receta")
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "Obra")

    class Router:
        def __init__(self, result):
            self.result = result

        async def call_tool(self, name, args):
            return self.result

    ok = CallToolResult(content=[TextContent(type="text", text=json.dumps({"job_id": "j9"}))])
    assert asyncio.run(local_tools._handle_workflow_run(Router(ok), {"nombre": "Receta"})) is ok
    assert asyncio.run(local_tools._handle_workflow_run(Router(ok), {"nombre": "Receta", "solo_validar": True})) is ok
    falla = CallToolResult(isError=True, content=[TextContent(type="text", text="sin proyecto")])
    assert tool_results.failure(falla) == "sin proyecto"
    rechazo = CallToolResult(content=[TextContent(type="text", text=json.dumps({"error": "paso 3 sin DEM"}))])
    assert tool_results.failure(rechazo) == "paso 3 sin DEM"
    assert tool_results.failure(ok) is None


def test_cli_y_webui_de_confirmaciones(ws, tmp_path, capsys):
    from atlasgeo_ai.tools import confirmaciones, console
    from atlasgeo_ai.views.cli.main import _run_command
    from atlasgeo_ai.views.cli.parser import build_parser
    from atlasgeo_ai.views.webui import registry

    xml = tmp_path / "r.xml"
    xml.write_text(RECETA, encoding="utf-8")
    workflows.add(str(xml), "Receta")
    _fallo("Receta")
    item = confirmaciones.proponer("Obra", "Receta", "Retomo en el DEM con calidad media")
    html = registry.render("workspaces", console.state())
    assert "Confirmaciones pendientes" in html and "Retomo en el DEM" in html
    assert 'data-job="decide-confirmation"' in html and 'data-decision="aprobar"' in html
    _run_command("confirmacion", build_parser().parse_args(["confirmacion", "list"]))
    assert item["id"] in capsys.readouterr().out
    _run_command("confirmacion", build_parser().parse_args(["confirmacion", "rechazar", item["id"],
                                                            "--workspace", "Obra"]))
    assert confirmaciones.get("Obra", item["id"])["estado"] == "rechazada"


# ---- CRS del chunk al cargar fotos (el EXIF lo pisa con WGS84) ---------------------------------------------------
def test_add_photos_conserva_o_fija_el_utm(fake_metashape, tmp_path):
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import ops_stages
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.context import Context

    fotos = [f"f{i}.jpg" for i in range(5)]
    doc = fake_metashape.Document()
    ctx = Context(fake_metashape, doc, live=False)

    ch = doc.addChunk()                                         # proyecto creado en UTM, fotos sin crs_epsg
    ch.crs = fake_metashape.CoordinateSystem("EPSG::32718")
    out = ops_stages.st_add_photos(ctx, ch, {"photos": fotos}, lambda pct: None)
    assert out["crs_restaurado"] and ch.crs.name == "EPSG::32718" and "aviso_crs" not in out
    assert ch.cameras[0].reference.location[0] > 400000          # lat/lon convertidos a metros, no reetiquetados

    ch = doc.addChunk()                                         # crs_epsg explicito
    out = ops_stages.st_add_photos(ctx, ch, {"photos": fotos, "crs_epsg": 32718}, lambda pct: None)
    assert ch.crs.name == "EPSG::32718" and "crs_restaurado" not in out

    ch = doc.addChunk()                                         # sin nada: queda en WGS84 y se avisa
    out = ops_stages.st_add_photos(ctx, ch, {"photos": fotos}, lambda pct: None)
    assert "grados" in out["aviso_crs"] and not crs.is_projected(ch.crs)


def test_add_photos_y_process_photos_toman_el_utm_del_workspace(env, monkeypatch):
    from atlasgeo_ai.builtin_mcps.metashape.ops import common
    from atlasgeo_ai.tools.config_store import AtlasConfig

    tmp, photos = env
    monkeypatch.setattr(common, "workspace_containing", lambda p: "Obra" if str(tmp) in str(p) else None)
    monkeypatch.setattr(AtlasConfig, "list_workspaces", lambda self: {"Obra": {"epsg": "32718"}})
    assert common.workspace_epsg(None, str(photos)) == 32718
    assert common.workspace_epsg("D:/otro/sitio.psx") is None

    lanzados = []
    monkeypatch.setattr(processing.jobs, "start", lambda op, params, *a, **k: lanzados.append(params) or {"job_id": "x"})
    psx = tmp / "obra" / "vuelo.psx"
    project.create_impl(str(psx), "Vuelo", None, False, "headless")
    processing.run_stage_impl(str(psx), "add_photos", None, {"photos_dir": str(photos)}, "headless")
    processing.run_stage_impl(str(psx), "add_photos", None, {"photos_dir": str(photos), "crs_epsg": 32717}, "headless")
    processing.process_photos_impl(str(photos), str(tmp / "salida"), "v", "medium", None, None, False, False, False,
                                   "headless")
    assert [(p.get("crs_epsg"), p.get("crs_workspace")) for p in lanzados] == [(None, 32718), (32717, 32718),
                                                                                (None, 32718)]
    assert "geoide" in processing.run_stage_impl(str(psx), "add_photos", None,
                                                 {"photos_dir": str(photos), "geoide": "EGM84"}, "headless")["error"]


def test_plan_crs_no_aplica_el_geoide_dos_veces():
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.crs import plan_crs

    assert plan_crs('GEOGCS["WGS 84"]', 32717, None) == {"destino": "EPSG::32717", "origen": None, "aviso": None}
    eli = plan_crs('GEOGCS["WGS 84"]', 32618, "EGM2008", "elipsoidal")      # cualquier zona, altura elipsoidal
    assert eli["destino"] == "EPSG::32618+3855" and eli["origen"] == "EPSG::4326" and not eli["aviso"]
    mar = plan_crs('GEOGCS["WGS 84"]', 32718, "egm2008", "nivel_mar")       # ya viene sobre el nivel del mar
    assert mar["destino"] == "EPSG::32718+3855" and mar["origen"] == "EPSG::4326+5773"
    duda = plan_crs('GEOGCS["WGS 84"]', 32718, "EGM2008")                   # auto sin saberlo: solo UTM y aviso
    assert duda["destino"] == "EPSG::32718" and "dos veces" in duda["aviso"]
    sabe = plan_crs('COMPD_CS["WGS 84 + EGM96 height"]', 32718, "EGM2008")  # Metashape ya leyo el tipo de altura
    assert sabe["destino"] == "EPSG::32718+3855" and sabe["origen"] is None and not sabe["aviso"]


# ---- Calibracion fija (vuelos solo nadir) ------------------------------------------------------------------------
def test_calibracion_fija_desde_el_exif_y_realinea(fake_metashape, tmp_path):
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import ops_stages
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.context import Context, OpError

    doc = fake_metashape.Document()
    ch = doc.addChunk()
    doc.save(str(tmp_path / "p.psx"))
    ch.addPhotos(filenames=[f"f{i}.jpg" for i in range(5)])
    ctx = Context(fake_metashape, doc, live=False)
    out = ops_stages.st_align(ctx, ch, {"calibracion_fija": True}, lambda pct: None)
    sensor = ch.sensors[0]
    assert out["calibracion_fija"] == ["sensor"] and sensor.fixed_calibration is True
    assert abs(sensor.user_calib.f - 8.8 / 0.0024) < 1e-6 and "reset_alignment" not in ch.align_kwargs
    ops_stages.st_align(ctx, ch, {"calibracion_fija": True}, lambda pct: None)
    assert ch.align_kwargs.get("reset_alignment") is True                 # ya alineado: realinea
    sensor.focal_length = sensor.calibration = None
    with pytest.raises(OpError, match="focal"):
        calibration.fix_calibration(fake_metashape, ch)
    assert ops_stages.st_align(ctx, ch, {}, lambda pct: None).get("calibracion_fija") is None


def test_poda_los_jobs_terminados_hace_mas_de_un_dia(tmp_path, monkeypatch):
    """`_atlasgeo_jobs` junto al .psx y jobs.json no crecen sin fin; lo que sigue corriendo no se toca."""
    import json
    import time

    from atlasgeo_ai.builtin_mcps.metashape.session import jobs

    monkeypatch.setattr(jobs, "index_path", lambda: tmp_path / "jobs.json")
    root = tmp_path / "proyecto" / "_atlasgeo_jobs"
    viejo = time.time() - 30 * 3600
    idx = {}
    for job_id, state, updated in (("viejo", "done", viejo), ("corriendo", "running", viejo),
                                   ("reciente", "error", time.time())):
        (root / job_id).mkdir(parents=True)
        (root / job_id / "progress.json").write_text(json.dumps({"state": state, "updated_at": updated}))
        idx[job_id] = {"dir": str(root / job_id), "mode": "headless"}
    idx["sin_carpeta"] = {"dir": str(root / "no_existe"), "mode": "headless"}
    (tmp_path / "jobs.json").write_text(json.dumps(idx))

    assert jobs.prune_finished() == 2
    assert sorted(jobs.load_index()) == ["corriendo", "reciente"]
    assert not (root / "viejo").exists()
