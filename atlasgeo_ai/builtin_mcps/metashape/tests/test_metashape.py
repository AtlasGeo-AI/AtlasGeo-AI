# ==============================================================================
# SCRIPT_ID: metashape_mcp_tests
# DESCRIPTION: Tests del MCP de Metashape SIN Metashape real: el runtime corre como subproceso real contra
#   un modulo `Metashape` simulado (tests/fixtures/fake_metashape_env). Cubre check, validaciones, pipeline
#   completo con progreso y productos, fallo de alineacion, cancelacion, proyectos, importar rasters,
#   etapas sueltas, GCP y calidad. NO prueba la API real de Agisoft.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de ops/, session/ y atlasgeo_metashape/"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
import time
from pathlib import Path

from atlasgeo_ai.builtin_mcps.metashape.core import install
from atlasgeo_ai.builtin_mcps.metashape.ops import gcp, processing, project, setup
from atlasgeo_ai.builtin_mcps.metashape.session import headless, jobs
from atlasgeo_ai.builtin_mcps.metashape.tests.conftest import wait_job


def test_check_sin_metashape_da_instrucciones(perfil, monkeypatch):
    monkeypatch.delenv("METASHAPE_PYTHON_PATH", raising=False)
    res = setup.check_impl()
    assert res["available"] is False and "METASHAPE_EXE" in res["error"]


def test_check_con_modulo_simulado(env):
    res = setup.check_impl()
    assert res["available"] is True and res["version"] == "fake-2.1" and res["licensed"] is True
    assert res["gpus"][0]["name"] == "FakeGPU" and res["target"] == "headless"


def test_check_python_sin_modulo_explica_el_motivo(perfil, monkeypatch):
    """El python.exe de la instalacion de Agisoft no trae el modulo: hay que decirlo claro."""
    monkeypatch.setenv("PYTHONPATH", "")
    res = setup.check_impl()
    assert res["available"] is False and "METASHAPE_EXE" in res["error"] and "python.exe" in res["error"]


def test_runner_exe_usa_modo_r(monkeypatch):
    monkeypatch.delenv("METASHAPE_PYTHON_PATH", raising=False)
    monkeypatch.setattr(install, "find_exe", lambda: Path("C:/Metashape/metashape.exe"))
    cmd, err = headless.runner()
    assert err is None and cmd[1] == "-r" and cmd[2].endswith("run_in_metashape.py")


def test_autodeteccion_en_program_files(tmp_path, monkeypatch):
    exe = tmp_path / "Agisoft" / "Metashape Pro" / "metashape.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.delenv("METASHAPE_EXE", raising=False)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path))
    monkeypatch.setenv("PROGRAMFILES(X86)", "")
    assert install.find_exe() == exe


def test_list_photos(env):
    _, photos = env
    res = setup.list_photos_impl(str(photos))
    assert res["count"] == 5 and res["extensions"] == [".jpg"]
    assert "error" in setup.list_photos_impl(str(photos / "no"))
    (photos / "solo").mkdir()
    assert "warning" in setup.list_photos_impl(str(photos / "solo"))


def _start(photos, out, **kw):
    args = {"name": "proyecto", "quality": "medium", "products": None, "crs_epsg": None, "overwrite": False,
            "multispectral": False, "use_sun_sensor": False, "target": "headless", **kw}
    return processing.process_photos_impl(str(photos), str(out), args.pop("name"), args.pop("quality"),
                                          args.pop("products"), args.pop("crs_epsg"), args.pop("overwrite"),
                                          args.pop("multispectral"), args.pop("use_sun_sensor"), args.pop("target"))


def test_pipeline_completo_con_progreso_y_productos(env):
    tmp, photos = env
    started = _start(photos, tmp / "salida", name="Sitio 1", quality="low", crs_epsg=32718)
    assert "job_id" in started, started
    st = wait_job(started["job_id"])
    assert st["state"] == "done" and st["percent"] == 100.0, st
    prods = st["products"]
    assert set(prods) == {"project", "dem", "orthomosaic", "point_cloud", "report"}
    assert all(Path(p).is_file() for p in prods.values())
    assert Path(prods["dem"]).name == "Sitio_1_dem.tif"
    assert (photos / "IMG_0.jpg").read_bytes() == b"jpg"          # fotos originales intactas
    assert [j["job_id"] for j in jobs.list_all()] == [started["job_id"]]


def test_productos_seleccionados(env):
    tmp, photos = env
    st = wait_job(_start(photos, tmp / "s", products=["dem"])["job_id"])
    assert st["state"] == "done" and set(st["products"]) == {"project", "dem"}


def test_pocas_camaras_alineadas_falla_con_mensaje(env, monkeypatch):
    tmp, photos = env
    monkeypatch.setenv("FAKE_METASHAPE_FAIL_ALIGN", "1")
    st = wait_job(_start(photos, tmp / "s")["job_id"])
    assert st["state"] == "error" and "cámaras alineadas" in st["error"]


def test_validaciones(env):
    tmp, photos = env
    assert "quality" in _start(photos, tmp / "o", quality="extrema")["error"]
    assert "products" in _start(photos, tmp / "o", products=["xx"])["error"]
    assert "No existe" in _start(tmp / "nada", tmp / "o")["error"]
    vacia = tmp / "vacia"
    vacia.mkdir()
    assert "3 fotos" in _start(vacia, tmp / "o")["error"]
    assert "photos_dir" in _start(photos, photos / "dentro")["error"]
    assert "target" in _start(photos, tmp / "o", target="nube")["error"]


def test_no_sobrescribe_proyecto_ni_productos_existentes(env):
    tmp, photos = env
    out = tmp / "s"
    out.mkdir()
    (out / "proyecto_dem.tif").write_text("x", encoding="utf-8")
    assert "Ya existe" in _start(photos, out)["error"]
    started = _start(photos, out, overwrite=True)
    assert wait_job(started["job_id"])["state"] == "done"


def test_cancelar_un_job_en_curso(env, monkeypatch):
    tmp, photos = env
    monkeypatch.setenv("FAKE_METASHAPE_SLEEP", "60")
    job_id = _start(photos, tmp / "s")["job_id"]
    time.sleep(1.5)
    assert jobs.status(job_id)["state"] == "running"
    assert jobs.cancel(job_id)["state"] == "cancelled"
    proc = jobs.PROCS[job_id]
    proc.wait(timeout=15)
    assert proc.poll() is not None and jobs.status(job_id)["state"] == "cancelled"


def test_job_desconocido():
    assert "desconocido" in jobs.status("zzzz")["error"]
    assert "desconocido" in jobs.cancel("zzzz")["error"]


# ---- proyectos, rasters y etapas -----------------------------------------------------------------------------
def test_crear_proyecto_importar_raster_e_info(perfil):
    psx = perfil / "proy" / "p.psx"
    res = project.create_impl(str(psx), "Orto", 32718, False, "headless")
    assert res["chunks"][0]["label"] == "Orto" and psx.is_file(), res
    assert "Ya existe" in project.create_impl(str(psx), None, None, False, "headless")["error"]
    tif = perfil / "orto.tif"
    tif.write_bytes(b"II*\x00")
    imp = project.import_raster_impl(str(psx), str(tif), "orthomosaic", None, False, None, None, None,
                                     "headless", 60)
    assert imp["chunk"] == "Orto" and imp["raster_type"] == "orthomosaic", imp
    info = project.info_impl(str(psx), None, True, "headless")
    assert info["chunks"][0]["products"]["orthomosaic"] is not None


def test_headless_sin_proyecto_pide_la_ruta(perfil):
    assert "project" in project.info_impl(None, None, False, "headless")["error"]
    assert "No existe" in project.info_impl(str(perfil / "no.psx"), None, False, "headless")["error"]


def test_etapas_sueltas_sobre_un_proyecto(env):
    tmp, photos = env
    psx = tmp / "e" / "p.psx"
    project.create_impl(str(psx), None, None, False, "headless")

    def stage(name, **params):
        res = processing.run_stage_impl(str(psx), name, None, {"quality": "low", **params}, "headless")
        assert "job_id" in res, res
        return wait_job(res["job_id"])

    assert stage("add_photos", photos_dir=str(photos))["state"] == "done"
    aligned = stage("align")
    assert aligned["state"] == "done" and aligned["products"]["aligned"] == 5, aligned
    assert stage("orthomosaic")["state"] == "error"            # sin DEM ni malla no hay superficie
    assert stage("dem")["state"] == "done"
    out = tmp / "e" / "dem.tif"
    st = stage("export", product="dem", path=str(out))
    assert st["state"] == "done" and out.is_file()
    assert "Ya existe" in processing.run_stage_impl(str(psx), "export", None,
                                                    {"product": "dem", "path": str(out)}, "headless")["error"]
    assert "stage" in processing.run_stage_impl(str(psx), "volar", None, {}, "headless")["error"]


def test_gcp_con_puntos_de_chequeo_y_calidad(perfil):
    psx = perfil / "g" / "p.psx"
    project.create_impl(str(psx), None, 32718, False, "headless")
    csv = perfil / "gcp.csv"
    csv.write_text("GCP1,1,2,3\nGCP2,4,5,6\nCHK1,7,8,9\n", encoding="utf-8")
    res = gcp.import_markers_impl(str(psx), str(csv), None, {"check_points": ["CHK1", "NOESTA"], "accuracy_m": None},
                                  "headless", 60)
    roles = {m["label"]: m["role"] for m in res["markers"]}
    assert roles == {"GCP1": "control", "GCP2": "control", "CHK1": "check"}, res
    assert "NOESTA" in res["warning"]
    assert res["sin_ubicar"] == ["GCP1", "GCP2", "CHK1"] and res["next_step"].startswith("DETENTE")
    q = gcp.quality_impl(str(psx), None, "headless")
    assert q["cameras"] == 0 and "note" in q, q


def test_optimize_avisa_gcp_sin_ubicar(fake_metashape):
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import ops_stages
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.context import Context

    doc = fake_metashape.Document()
    ch = doc.addChunk()
    ctx = Context(fake_metashape, doc, live=False)
    assert "aviso" not in ops_stages.st_optimize(ctx, ch, {}, lambda pct: None)       # sin GCP: nada que avisar
    ch.markers = [fake_metashape._Marker("GCP1", [1, 2, 3]),
                  fake_metashape._Marker("CHK1", [4, 5, 6], enabled=False)]           # el de chequeo no cuenta
    out = ops_stages.st_optimize(ctx, ch, {}, lambda pct: None)
    assert "['GCP1']" in out["aviso"]
    ch.markers[0].projections["foto1"] = (10, 10)
    assert "aviso" not in ops_stages.st_optimize(ctx, ch, {}, lambda pct: None)


def test_parametros_de_las_tools_no_tapan_los_modulos_del_servidor():
    """Un parametro `project` tapaba el modulo ops.project: la tool fallaba con 'NoneType has no info_impl'."""
    import ast

    tree = ast.parse((Path(headless.ENTRY).parent / "server.py").read_text(encoding="utf-8"))
    imported = {a.asname or a.name for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    for fn in (n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)):
        params = {a.arg for a in fn.args.args + fn.args.kwonlyargs}
        assert not params & imported, f"{fn.name}: {params & imported}"


def test_tool_project_info_de_punta_a_punta(perfil):
    import asyncio

    from atlasgeo_ai.builtin_mcps.metashape import server

    psx = perfil / "t" / "p.psx"
    project.create_impl(str(psx), "A", None, False, "headless")
    res = asyncio.run(server.metashape_project_info(project=str(psx), target="headless"))
    assert res["chunks"][0]["label"] == "A", res


def test_python_del_runtime_es_compatible_con_3_9():
    """El runtime corre en el Python 3.9 de Metashape: nada de `match` ni anotaciones evaluadas `X | Y`."""
    import ast

    root = Path(headless.ENTRY).parent / "atlasgeo_metashape"
    for f in root.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"), feature_version=(3, 9))
        assert not any(type(n).__name__ == "Match" for n in ast.walk(tree)), f
    assert sys.version_info >= (3, 9)
