"""`atlasgeo gateway logs` y `atlasgeo lidar commit|discard`."""

from __future__ import annotations

from argparse import Namespace

import pytest

from atlasgeo_ai.commands import lidar_cmd, logs_cmd
from atlasgeo_ai.core import log_view
from atlasgeo_ai.tools import lidar_stage, resources
from atlasgeo_ai.workspaces import pathguard


def _escribir(path, texto):
    with path.open("ab") as fh:
        fh.write(texto.encode("utf-8"))


def test_recent_rows_filtra_un_servidor(tmp_path):
    _escribir(tmp_path / "qgis.log", "2026-12-01 10:00:00 - q - ERROR - fallo\n")
    _escribir(tmp_path / "gee.log", "2026-12-01 10:00:01 - g - INFO - listo\n")
    assert [r["src"] for r in log_view.recent_rows(10, tmp_path)] == ["qgis", "gee"]
    assert [r["text"] for r in log_view.recent_rows(10, tmp_path, source="qgis")] == ["fallo"]
    assert log_view.recent_rows(10, tmp_path, source="../qgis") == []


def test_follower_solo_lineas_nuevas_y_completas(tmp_path):
    log = tmp_path / "gateway.log"
    _escribir(log, "vieja\n")
    follower = log_view.LogFollower(tmp_path)
    _escribir(log, "nueva\nmedia")
    assert [r["text"] for r in follower.poll()] == ["nueva"]
    _escribir(log, " linea\n")
    assert [r["text"] for r in follower.poll()] == ["media linea"]
    log.write_bytes(b"rotado\n")            # truncado: se relee desde el principio
    assert [r["text"] for r in follower.poll()] == ["rotado"]


def test_cmd_logs_sin_follow(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(log_view, "logs_dir", lambda: tmp_path)
    _escribir(tmp_path / "system.log", "[12:00:00] [sys] hola\n")
    logs_cmd.cmd_logs(Namespace(lines=5, follow=False, server=""))
    assert "hola" in capsys.readouterr().out


def test_commit_rechaza_lo_que_no_es_vista_previa(tmp_path, monkeypatch):
    monkeypatch.setattr(lidar_stage, "is_staged", lambda p: False)
    with pytest.raises(SystemExit):
        lidar_cmd.lidar_commit(Namespace(path=str(tmp_path / "nube.las"), nombre=""))


def test_commit_guarda_y_reescanea_el_workspace(tmp_path, monkeypatch, capsys):
    reescaneados = []
    monkeypatch.setattr(lidar_stage, "is_staged", lambda p: True)
    monkeypatch.setattr(lidar_stage, "commit", lambda p, n: str(tmp_path / f"{n}.las"))
    monkeypatch.setattr(pathguard, "workspace_containing", lambda p: "ws")
    monkeypatch.setattr(resources, "rescan_workspace", reescaneados.append)
    lidar_cmd.lidar_commit(Namespace(path=str(tmp_path / "x.las"), nombre="final"))
    assert reescaneados == ["ws"] and "final.las" in capsys.readouterr().out


def test_discard_fuera_de_vista_previa_falla(tmp_path):
    with pytest.raises(SystemExit):
        lidar_cmd.lidar_discard(Namespace(path=str(tmp_path / "nube.las")))
