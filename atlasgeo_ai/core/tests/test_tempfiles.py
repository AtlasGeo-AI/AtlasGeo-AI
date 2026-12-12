"""Barrido de temporales y papelera: borra lo viejo de AtlasGeo, respeta lo reciente y lo ajeno."""

from __future__ import annotations

import os
import shutil
import time

from atlasgeo_ai.core import tempfiles

DIA = 24 * 3600


def _future(monkeypatch, hours):
    """El barrido se hace `hours` horas despues: todo lo creado ahora es 'viejo' salvo lo que se toque con _usar."""
    later = time.time() + hours * 3600
    monkeypatch.setattr(tempfiles.time, "time", lambda: later)
    return later


def _usar(path, when):
    os.utime(path, (when, when))


def test_sweep_borra_lo_viejo_y_respeta_lo_reciente_y_ajeno(tmp_path, monkeypatch):
    temp, trash = tmp_path / "temp", tmp_path / "trash"
    temp.mkdir()
    trash.mkdir()
    monkeypatch.setattr(tempfiles, "temp_root", lambda: temp)
    monkeypatch.setattr(tempfiles, "trash_dir", lambda: trash)
    monkeypatch.delenv(tempfiles.ENV_SANDBOX_PATH, raising=False)

    viejo = temp / "atlasgeo_autodtm_abc"
    viejo.mkdir()
    (viejo / "tile.tif").write_bytes(b"x" * 10)
    en_uso = temp / "atlasgeo_pdal_xyz"              # carpeta vieja con un archivo recien escrito: sigue en uso
    en_uso.mkdir()
    (en_uso / "err.txt").write_text("ahora")
    ajeno = temp / "otro_programa"
    ajeno.mkdir()
    contenedor = temp / "atlasgeo_qgis_sin_ventana"
    (contenedor / "a1").mkdir(parents=True)
    (contenedor / "b2").mkdir()
    (trash / "nube_vieja.las").write_bytes(b"y" * 5)
    (trash / "recien_borrado.tif").write_bytes(b"z")

    later = _future(monkeypatch, 30)
    for reciente in (en_uso / "err.txt", contenedor / "b2", trash / "recien_borrado.tif"):
        _usar(reciente, later)

    rep = tempfiles.sweep()

    assert not viejo.exists() and en_uso.exists() and ajeno.exists()
    assert contenedor.exists() and not (contenedor / "a1").exists() and (contenedor / "b2").exists()
    assert not (trash / "nube_vieja.las").exists() and (trash / "recien_borrado.tif").exists()
    assert rep["temporales"] == 2 and rep["papelera"] == 1 and rep["bytes"] == 15


def test_una_copia_reciente_con_fecha_vieja_no_se_borra(tmp_path, monkeypatch):
    """copytree conserva la fecha del origen: una carpeta recien copiada no debe parecer abandonada."""
    temp = tmp_path / "temp"
    origen = tmp_path / "origen"
    origen.mkdir()
    (origen / "nodes.jsonl").write_text("{}")
    viejo = time.time() - 10 * DIA
    _usar(origen / "nodes.jsonl", viejo)
    _usar(origen, viejo)
    temp.mkdir()
    copia = temp / "atlasgeo_brain_base_tests_x"
    shutil.copytree(origen, copia)
    monkeypatch.setattr(tempfiles, "temp_root", lambda: temp)
    monkeypatch.setattr(tempfiles, "trash_dir", lambda: tmp_path / "trash")
    tempfiles.sweep()
    assert copia.exists()


def test_mover_a_la_papelera_cuenta_desde_hoy(tmp_path, monkeypatch):
    """`move` conserva la fecha original: sin `touch`, un archivo viejo se borraria al primer barrido."""
    from atlasgeo_ai.tools import console

    trash = tmp_path / "trash"
    monkeypatch.setattr("atlasgeo_ai.paths.trash_dir", lambda: trash)
    viejo = tmp_path / "dato.las"
    viejo.write_bytes(b"x")
    _usar(viejo, time.time() - 100 * 3600)
    console._move_to_trash(viejo)
    assert time.time() - (trash / "dato.las").stat().st_mtime < 60
