# ==============================================================================
# SCRIPT_ID: metashape_robustez_tests
# DESCRIPTION: Auditoria de robustez del MCP de Metashape: indice/progreso corruptos, interprete inexistente,
#   cancelacion que NO debe matar un PID reciclado y rutas hostiles. Sin Metashape real.
# INPUTS: {}
# OUTPUTS: {"asserts": "estado coherente ante entradas malformadas"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
from pathlib import Path

import pytest

from atlasgeo_ai.builtin_mcps.metashape.ops import processing, setup
from atlasgeo_ai.builtin_mcps.metashape.session import headless, jobs
from atlasgeo_ai.paths import metashape_runtime_dir


@pytest.fixture()
def fotos(perfil):
    d = perfil / "fotos"
    d.mkdir()
    for i in range(4):
        (d / f"IMG_{i}.jpg").write_bytes(b"jpg")
    return d


def _job(tmp_path: Path, state: str, pid: str | None = "4242") -> tuple[str, Path]:
    jd = tmp_path / "job"
    jd.mkdir(exist_ok=True)
    (jd / "progress.json").write_text(json.dumps({"state": state, "updated_at": 1}), encoding="utf-8")
    if pid:
        (jd / "pid").write_text(pid, encoding="utf-8")
    jobs.save_index({"abc12345": {"dir": str(jd), "mode": "headless"}})
    return "abc12345", jd


def _start(fotos, out, name="proyecto"):
    return processing.process_photos_impl(str(fotos), str(out), name, "medium", None, None, False, False, False,
                                          "headless")


@pytest.mark.parametrize("contenido", ["[]", "null", "42", '"x"', "{no json", "\xff\xfe"])
def test_indice_corrupto_no_tumba_list_ni_status(perfil, contenido):
    p = jobs.index_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(contenido.encode("latin-1"))
    assert jobs.load_index() == {}
    assert "error" in jobs.status("x")
    assert "error" in jobs.cancel("x")


def test_indice_antiguo_con_rutas_se_sigue_leyendo(perfil):
    jobs.save_index({"viejo": str(perfil / "j")})
    assert jobs.load_index() == {"viejo": {"dir": str(perfil / "j"), "mode": "headless"}}


@pytest.mark.parametrize("contenido", ["[]", "null", "{}", '{"percent": 5}', "{no json"])
def test_progress_corrupto_da_estado_unknown_o_coherente(perfil, contenido):
    jid, jd = _job(perfil, "running")
    (jd / "progress.json").write_text(contenido, encoding="utf-8")
    assert jobs.status(jid)["job_id"] == jid


def _sin_matar(monkeypatch):
    matados = []
    monkeypatch.setattr(headless.subprocess, "run", lambda cmd, **k: matados.append(cmd))
    monkeypatch.setattr(headless.os, "kill", lambda *a: matados.append(a), raising=False)
    return matados


def test_cancelar_job_terminado_no_mata_el_pid(perfil, monkeypatch):
    """El PID del archivo pudo reciclarse: matar un job 'done' mataria un proceso ajeno."""
    jid, _jd = _job(perfil, "done", pid="4242")
    matados = _sin_matar(monkeypatch)
    jobs.PROCS.pop(jid, None)
    assert jobs.cancel(jid)["state"] == "cancelled" and matados == []


def test_cancelar_job_en_curso_si_mata(perfil, monkeypatch):
    jid, jd = _job(perfil, "running", pid="4242")
    matados = _sin_matar(monkeypatch)
    jobs.PROCS.pop(jid, None)
    jobs.cancel(jid)
    assert len(matados) == 1
    assert json.loads((jd / "progress.json").read_text(encoding="utf-8"))["state"] == "cancelled"
    assert (jd / "cancel").exists()


@pytest.mark.parametrize("pid", ["0", "-1", "abc", ""])
def test_pid_invalido_no_se_usa(perfil, monkeypatch, pid):
    jid, _jd = _job(perfil, "running", pid=pid)
    matados = _sin_matar(monkeypatch)
    jobs.PROCS.pop(jid, None)
    jobs.cancel(jid)
    assert matados == []


def test_interprete_inexistente_no_deja_job_running(perfil, fotos, monkeypatch):
    monkeypatch.setattr(headless.install, "module_python", lambda: perfil / "no_existe" / "python.exe")
    res = _start(fotos, perfil / "salida")
    assert "error" in res and "No se pudo lanzar" in res["error"]
    estados = [json.loads(p.read_text(encoding="utf-8"))["state"] for p in (perfil / "salida").rglob("progress.json")]
    assert estados and all(e == "error" for e in estados)
    assert jobs.load_index() == {}                  # el job fallido no se registra como activo


def test_output_dir_vacio_se_rechaza(fotos):
    assert "output_dir" in _start(fotos, "   ")["error"]


def test_output_dentro_de_las_fotos_se_rechaza(fotos):
    assert "no puede estar dentro" in _start(fotos, fotos / "sub")["error"]


def test_nombre_hostil_se_sanea(perfil, fotos, monkeypatch):
    class FakeProc:
        pid = 1

        def poll(self):
            return None

    monkeypatch.setattr(headless.subprocess, "Popen", lambda cmd, **k: FakeProc())
    res = _start(fotos, perfil / "out", name="..\\..\\evil;rm -rf /")
    assert "job_id" in res
    req = json.loads(next((perfil / "out").rglob("request.json")).read_text(encoding="utf-8"))
    name = req["params"]["name"]
    assert "/" not in name and "\\" not in name and ".." not in name


def test_list_photos_ignora_carpetas(fotos):
    (fotos / "dir.jpg").mkdir()
    assert setup.list_photos_impl(str(fotos))["count"] == 4


def test_pedido_headless_registra_y_libera_el_pid(perfil, monkeypatch):
    registrados = []
    monkeypatch.setattr(headless, "register_pid", lambda sw, pid, exe: registrados.append((sw, pid)))
    res = headless.run({"op": "check", "params": {}}, timeout=60)
    assert res["ok"] and registrados and registrados[0][0] == "metashape"
    assert registrados[0][1] not in headless.OWN_PIDS
    assert not any((metashape_runtime_dir() / "requests").iterdir())   # sin temporales (Regla 2.3)
