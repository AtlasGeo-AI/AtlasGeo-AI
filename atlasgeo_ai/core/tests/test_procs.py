"""Matar un proceso con sus hijos y detectar programas abiertos (una sola implementacion para todo AtlasGeo)."""

from __future__ import annotations

import subprocess
import sys

from atlasgeo_ai.core import procs


def test_kill_popen_termina_y_recoge_el_proceso():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    procs.kill_popen(proc)
    assert proc.poll() is not None


def test_kill_popen_de_un_proceso_ya_terminado_no_falla():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    procs.kill_popen(proc)


def test_running_filtra_por_nombre_y_excluye(monkeypatch):
    monkeypatch.setattr(procs, "list_processes", lambda: [("ENVI.exe", 10), ("idl.exe", 11), ("envi.exe", 12)])
    assert procs.running(("envi.exe",), exclude={12}) == [{"name": "ENVI.exe", "pid": 10}]
