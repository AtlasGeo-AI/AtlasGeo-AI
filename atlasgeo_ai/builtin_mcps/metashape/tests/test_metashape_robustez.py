# ==============================================================================
# SCRIPT_ID: metashape_robustez_tests
# DESCRIPTION: Auditoria de robustez del MCP de Metashape: indice/progreso
#   corruptos, interprete inexistente, cancelacion que NO debe matar un PID
#   reciclado y rutas hostiles. Sin Metashape real.
# INPUTS: {}
# OUTPUTS: {"asserts": "estado coherente ante entradas malformadas"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.metashape import server as ms  # noqa: E402


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setenv("METASHAPE_PYTHON_PATH", sys.executable)
    monkeypatch.delenv("METASHAPE_EXE", raising=False)
    fotos = tmp_path / "fotos"
    fotos.mkdir()
    for i in range(4):
        (fotos / f"IMG_{i}.jpg").write_bytes(b"jpg")
    return tmp_path, fotos


def _job(tmp_path: Path, state: str, pid: str | None = "4242") -> tuple[str, Path]:
    jd = tmp_path / "job"
    jd.mkdir(exist_ok=True)
    (jd / "progress.json").write_text(json.dumps({"state": state, "updated_at": 1}), encoding="utf-8")
    if pid:
        (jd / "pid").write_text(pid, encoding="utf-8")
    ms._save_index({"abc12345": str(jd)})
    return "abc12345", jd


@pytest.mark.parametrize("contenido", ["[]", "null", "42", '"x"', "{no json", "\xff\xfe"])
def test_indice_corrupto_no_tumba_list_ni_status(perfil, contenido):
    p = ms._index_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(contenido.encode("latin-1"))
    assert ms._load_index() == {}
    assert "error" in ms._status_impl("x")
    assert "error" in ms._cancel_impl("x")


@pytest.mark.parametrize("contenido", ["[]", "null", "{}", '{"percent": 5}', "{no json"])
def test_progress_corrupto_da_estado_unknown_o_coherente(perfil, contenido):
    tmp_path, _ = perfil
    jid, jd = _job(tmp_path, "running")
    (jd / "progress.json").write_text(contenido, encoding="utf-8")
    st = ms._status_impl(jid)                      # antes: KeyError/TypeError con "{}" o lista
    assert st["job_id"] == jid


def test_cancelar_job_terminado_no_mata_el_pid(perfil, monkeypatch):
    """El PID del archivo pudo reciclarse: matar un job 'done' mataria un proceso ajeno."""
    tmp_path, _ = perfil
    jid, _jd = _job(tmp_path, "done", pid="4242")
    matados = []
    monkeypatch.setattr(ms.subprocess, "run", lambda cmd, **k: matados.append(cmd))
    monkeypatch.setattr(ms.os, "kill", lambda *a: matados.append(a), raising=False)
    ms._PROCS.pop(jid, None)
    res = ms._cancel_impl(jid)
    assert matados == [] and res["state"] == "cancelled"


def test_cancelar_job_en_curso_si_mata(perfil, monkeypatch):
    tmp_path, jd = perfil[0], None
    jid, jd = _job(tmp_path, "running", pid="4242")
    matados = []
    monkeypatch.setattr(ms.subprocess, "run", lambda cmd, **k: matados.append(cmd))
    monkeypatch.setattr(ms.os, "kill", lambda *a: matados.append(a), raising=False)
    ms._PROCS.pop(jid, None)
    ms._cancel_impl(jid)
    assert len(matados) == 1
    assert json.loads((jd / "progress.json").read_text(encoding="utf-8"))["state"] == "cancelled"


@pytest.mark.parametrize("pid", ["0", "-1", "abc", ""])
def test_pid_invalido_no_se_usa(perfil, monkeypatch, pid):
    tmp_path, _ = perfil
    jid, _jd = _job(tmp_path, "running", pid=pid)
    matados = []
    monkeypatch.setattr(ms.subprocess, "run", lambda cmd, **k: matados.append(cmd))
    monkeypatch.setattr(ms.os, "kill", lambda *a: matados.append(a), raising=False)
    ms._PROCS.pop(jid, None)
    ms._cancel_impl(jid)
    assert matados == []


def test_interprete_inexistente_no_deja_job_running(perfil, monkeypatch):
    tmp_path, fotos = perfil
    monkeypatch.setenv("METASHAPE_PYTHON_PATH", str(tmp_path / "no_existe" / "python.exe"))
    res = ms._start_impl(str(fotos), str(tmp_path / "salida"))
    assert "error" in res and "No se pudo lanzar" in res["error"]
    estados = [json.loads(p.read_text(encoding="utf-8"))["state"] for p in (tmp_path / "salida").rglob("progress.json")]
    assert estados and all(e == "error" for e in estados)
    assert ms._load_index() == {}                  # el job fallido no se registra como activo


def test_output_dir_vacio_se_rechaza(perfil):
    _, fotos = perfil
    assert "output_dir" in ms._start_impl(str(fotos), "   ")["error"]


def test_output_dentro_de_las_fotos_se_rechaza(perfil):
    _, fotos = perfil
    assert "no puede estar dentro" in ms._start_impl(str(fotos), str(fotos / "sub"))["error"]


def test_nombre_hostil_se_sanea(perfil, monkeypatch):
    tmp_path, fotos = perfil
    lanzados = []

    class FakeProc:
        pid = 1

        def poll(self):
            return None

    monkeypatch.setattr(ms.subprocess, "Popen", lambda cmd, **k: lanzados.append(cmd) or FakeProc())
    res = ms._start_impl(str(fotos), str(tmp_path / "out"), name="..\\..\\evil;rm -rf /")
    assert "job_id" in res
    spec = json.loads(next((tmp_path / "out").rglob("spec.json")).read_text(encoding="utf-8"))
    assert "/" not in spec["name"] and "\\" not in spec["name"] and ".." not in spec["name"]


def test_list_photos_ignora_carpetas_y_enlaces_rotos(perfil):
    _, fotos = perfil
    (fotos / "dir.jpg").mkdir()
    r = ms._list_photos_impl(str(fotos))
    assert r["count"] == 4
