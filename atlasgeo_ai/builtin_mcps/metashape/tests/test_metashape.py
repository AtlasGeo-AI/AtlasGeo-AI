# ==============================================================================
# SCRIPT_ID: metashape_mcp_tests
# DESCRIPTION: Tests del MCP de Metashape (F8) SIN Metashape real: el worker
#   corre como subproceso real contra un modulo `Metashape` simulado
#   (tests/fixtures/fake_metashape_env). Cubre check, validaciones, pipeline
#   completo con progreso y productos, fallo de alineacion, cancelacion y estado
#   de jobs. NO prueba la API real de Agisoft (ver aviso en server.py).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de server.py y worker.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.metashape import server as ms  # noqa: E402

FAKE_DIR = Path(__file__).parent / "fixtures" / "fake_metashape_env"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setenv("METASHAPE_PYTHON_PATH", sys.executable)
    monkeypatch.delenv("METASHAPE_EXE", raising=False)
    monkeypatch.setenv("PYTHONPATH", str(FAKE_DIR) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    monkeypatch.delenv("FAKE_METASHAPE_FAIL_ALIGN", raising=False)
    monkeypatch.delenv("FAKE_METASHAPE_SLEEP", raising=False)
    photos = tmp_path / "fotos"
    photos.mkdir()
    for i in range(5):
        (photos / f"IMG_{i}.jpg").write_bytes(b"jpg")
    (photos / "notas.txt").write_text("x", encoding="utf-8")
    return tmp_path, photos


def _wait(job_id: str, timeout: float = 40.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        st = ms._status_impl(job_id)
        if st.get("state") not in ("running", None):
            return st
        time.sleep(0.3)
    raise AssertionError(f"job {job_id} no terminó: {ms._status_impl(job_id)}")


def test_check_sin_configurar_da_instrucciones(monkeypatch):
    monkeypatch.delenv("METASHAPE_PYTHON_PATH", raising=False)
    monkeypatch.delenv("METASHAPE_EXE", raising=False)
    res = ms._check_impl()
    assert res["available"] is False and "METASHAPE_PYTHON_PATH" in res["error"]


def test_check_con_modulo_simulado(env):
    res = ms._check_impl()
    assert res["available"] is True and res["version"] == "fake-2.1" and res["licensed"] is True


def test_check_sin_modulo_metashape(env, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "")
    res = ms._check_impl()
    assert res["available"] is False and "Metashape" in res["error"]


def test_runner_exe_usa_modo_headless(monkeypatch):
    monkeypatch.delenv("METASHAPE_PYTHON_PATH", raising=False)
    monkeypatch.setenv("METASHAPE_EXE", "C:/Metashape/metashape.exe")
    cmd = ms._runner("spec.json")
    assert cmd[:2] == ["C:/Metashape/metashape.exe", "-r"] and cmd[-1] == "spec.json"


def test_list_photos(env):
    _, photos = env
    res = ms._list_photos_impl(str(photos))
    assert res["count"] == 5 and res["extensions"] == [".jpg"]
    assert "error" in ms._list_photos_impl(str(photos / "no"))
    (photos / "solo").mkdir()
    assert "warning" in ms._list_photos_impl(str(photos / "solo"))


def test_pipeline_completo_con_progreso_y_productos(env):
    tmp, photos = env
    out = tmp / "salida"
    started = ms._start_impl(str(photos), str(out), name="Sitio 1", quality="low", crs_epsg=32718)
    assert "job_id" in started, started
    st = _wait(started["job_id"])
    assert st["state"] == "done" and st["percent"] == 100.0, st
    prods = st["products"]
    assert set(prods) == {"project", "dem", "orthomosaic", "point_cloud", "report"}
    assert all(Path(p).is_file() for p in prods.values())
    assert Path(prods["dem"]).name == "Sitio_1_dem.tif"
    assert (photos / "IMG_0.jpg").read_bytes() == b"jpg"          # fotos originales intactas
    assert [j["job_id"] for j in [ms._status_impl(started["job_id"])]] == [started["job_id"]]


def test_productos_seleccionados(env):
    tmp, photos = env
    started = ms._start_impl(str(photos), str(tmp / "s"), products=["dem"])
    st = _wait(started["job_id"])
    assert st["state"] == "done" and set(st["products"]) == {"project", "dem"}


def test_pocas_camaras_alineadas_falla_con_mensaje(env, monkeypatch):
    tmp, photos = env
    monkeypatch.setenv("FAKE_METASHAPE_FAIL_ALIGN", "1")
    started = ms._start_impl(str(photos), str(tmp / "s"))
    st = _wait(started["job_id"])
    assert st["state"] == "error" and "cámaras alineadas" in st["error"]


def test_validaciones(env):
    tmp, photos = env
    assert "quality" in ms._start_impl(str(photos), str(tmp / "o"), quality="ultra")["error"]
    assert "products" in ms._start_impl(str(photos), str(tmp / "o"), products=["xx"])["error"]
    assert "No existe" in ms._start_impl(str(tmp / "nada"), str(tmp / "o"))["error"]
    vacia = tmp / "vacia"
    vacia.mkdir()
    assert "3 fotos" in ms._start_impl(str(vacia), str(tmp / "o"))["error"]
    assert "photos_dir" in ms._start_impl(str(photos), str(photos / "dentro"))["error"]


def test_no_sobrescribe_proyecto_existente(env):
    tmp, photos = env
    out = tmp / "s"
    out.mkdir()
    (out / "proyecto.psx").write_text("x", encoding="utf-8")
    assert "Ya existe" in ms._start_impl(str(photos), str(out))["error"]
    started = ms._start_impl(str(photos), str(out), overwrite=True)
    assert "job_id" in started
    _wait(started["job_id"])


def test_sin_metashape_configurado_no_lanza(monkeypatch, tmp_path):
    monkeypatch.delenv("METASHAPE_PYTHON_PATH", raising=False)
    monkeypatch.delenv("METASHAPE_EXE", raising=False)
    assert "METASHAPE_PYTHON_PATH" in ms._start_impl(str(tmp_path), str(tmp_path / "o"))["error"]


def test_cancelar_un_job_en_curso(env, monkeypatch):
    tmp, photos = env
    monkeypatch.setenv("FAKE_METASHAPE_SLEEP", "60")
    started = ms._start_impl(str(photos), str(tmp / "s"))
    job_id = started["job_id"]
    time.sleep(1.5)
    assert ms._status_impl(job_id)["state"] == "running"
    assert ms._cancel_impl(job_id)["state"] == "cancelled"
    proc = ms._PROCS[job_id]
    proc.wait(timeout=15)
    assert proc.poll() is not None
    assert ms._status_impl(job_id)["state"] == "cancelled"


def test_job_desconocido():
    assert "desconocido" in ms._status_impl("zzzz")["error"]
    assert "desconocido" in ms._cancel_impl("zzzz")["error"]
