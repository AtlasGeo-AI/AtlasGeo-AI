"""`atlasgeo gateway running|cancel|kill`: los mismos servicios que la vista Workflow."""

from __future__ import annotations

from argparse import Namespace

from atlasgeo_ai.commands import processes_cmd
from atlasgeo_ai.core import ux
from atlasgeo_ai.tools import process_control


def test_kill_sin_confirmar_no_cierra_nada(monkeypatch, capsys):
    monkeypatch.setattr(ux, "confirm", lambda msg: False)
    monkeypatch.setattr(process_control, "kill_software", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    processes_cmd.cmd_kill(Namespace(programa="envi", todas=False, yes=False))
    assert "Cancelado" in capsys.readouterr().out


def test_kill_de_una_ventana_del_usuario_no_la_toca(monkeypatch, capsys):
    descartadas = []
    monkeypatch.setattr(process_control, "kill_software", lambda name, force_all: {
        "software": name, "requires_confirmation": True, "running": {"envi.exe": [12]},
        "message": "las instancias pueden ser del usuario. Repite con force_all=true para terminarlas"})
    monkeypatch.setattr(process_control, "cancel_running", lambda **k: descartadas.append(k))
    processes_cmd.cmd_kill(Namespace(programa="envi", todas=False, yes=True))
    out = capsys.readouterr().out
    assert "--todas" in out and "PID 12" in out and descartadas == []


def test_kill_cierra_y_descarta_sus_llamadas(monkeypatch, capsys):
    descartadas = []
    monkeypatch.setattr(process_control, "kill_software", lambda name, force_all: {
        "software": name, "killed": ["pid 7"], "not_running": [], "denied": [], "failed": []})
    monkeypatch.setattr(process_control, "cancel_running", lambda **k: descartadas.append(k))
    processes_cmd.cmd_kill(Namespace(programa="qgis", todas=True, yes=True))
    assert descartadas == [{"server": "qgis"}] and "pid 7" in capsys.readouterr().out


def test_cancel_un_servidor(monkeypatch, capsys):
    monkeypatch.setattr(process_control, "cancel_running",
                        lambda call_id, server: {"cancelled": {"server": server}})
    processes_cmd.cmd_cancel(Namespace(call_id="", server="envi"))
    assert "envi" in capsys.readouterr().out
