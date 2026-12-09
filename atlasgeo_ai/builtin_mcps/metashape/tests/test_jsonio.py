# ==============================================================================
# SCRIPT_ID: metashape_jsonio_tests
# DESCRIPTION: El servidor lee progress.json mientras Metashape lo reemplaza: en Windows esa lectura falla un instante
#   (Acceso denegado). La lectura reintenta y el estado del job no cae en "unknown" por ese bloqueo pasajero.
# INPUTS: {}
# OUTPUTS: {"asserts": "atlasgeo_metashape/jsonio.py, session/jobs.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path

import pytest

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import jsonio
from atlasgeo_ai.builtin_mcps.metashape.session import jobs


@pytest.fixture
def bloqueado(monkeypatch):
    """Las primeras `veces` lecturas de un archivo fallan como si el otro proceso lo estuviera reemplazando."""
    monkeypatch.setattr(jsonio, "_REPLACE_WAIT_S", 0)
    leer = Path.read_text
    estado = {"veces": 0}

    def read_text(self, *args, **kwargs):
        if self.name == "progress.json" and estado["veces"] > 0:
            estado["veces"] -= 1
            raise PermissionError(13, "Acceso denegado", str(self))
        return leer(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    return estado


def test_la_lectura_reintenta_mientras_el_archivo_esta_bloqueado(tmp_path, bloqueado):
    archivo = tmp_path / "progress.json"
    jsonio.write_json(archivo, {"state": "running"})
    bloqueado["veces"] = 3
    assert jsonio.read_json(archivo) == {"state": "running"}


def test_si_sigue_bloqueado_se_rinde_con_el_error(tmp_path, bloqueado):
    archivo = tmp_path / "progress.json"
    jsonio.write_json(archivo, {"state": "running"})
    bloqueado["veces"] = jsonio._REPLACE_TRIES
    with pytest.raises(PermissionError):
        jsonio.read_text(archivo)
    bloqueado["veces"] = jsonio._REPLACE_TRIES
    assert jsonio.read_json(archivo) is None


def test_el_estado_del_job_no_cae_en_unknown_por_un_bloqueo(tmp_path, monkeypatch, bloqueado):
    jsonio.write_json(tmp_path / "progress.json", {"state": "done", "stage": "Terminado"})
    monkeypatch.setattr(jobs, "load_index", lambda: {"abc123": {"dir": str(tmp_path), "mode": "headless"}})
    bloqueado["veces"] = 2
    assert jobs.status("abc123")["state"] == "done"
