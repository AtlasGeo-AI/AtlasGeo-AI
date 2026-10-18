# ==============================================================================
# SCRIPT_ID: tools_process_control_tests
# DESCRIPTION: Tests de process_control.kill_software: solo PIDs de AtlasGeo por
#   defecto, confirmacion (force_all) para el resto y distincion de
#   "acceso denegado" frente a "no esta en ejecucion". Sin procesos reales.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento de kill_software y del registro de PIDs"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from atlasgeo_ai.tools import process_control as pc

pytestmark = pytest.mark.skipif(not sys.platform.startswith("win"), reason="comandos taskkill de Windows")


def _runner(returncodes, calls):
    def fake(cmd, **kw):
        calls.append(cmd)
        code = returncodes.get(tuple(cmd), returncodes.get("default", 0))
        stderr = "ERROR: Access is denied." if code == 5 else ("ERROR: not found." if code == 128 else "")
        return SimpleNamespace(returncode=code, stdout="", stderr=stderr)

    return fake


def test_mata_solo_los_pids_lanzados_por_atlas(tmp_path):
    reg = tmp_path / "pids.json"
    pc.register_pid("qgis", 1111, "qgis-bin.exe", registry=reg)
    pc.register_pid("qgis", 2222, registry=reg)
    calls: list = []
    res = pc.kill_software("qgis", run=_runner({"default": 0}, calls), registry=reg)
    assert res["scope"] == "launched_by_atlas" and res["killed"] == ["pid 1111", "pid 2222"]
    assert calls == [["taskkill", "/F", "/T", "/PID", "1111"], ["taskkill", "/F", "/T", "/PID", "2222"]]
    assert all("/IM" not in c for c in calls)                  # nunca por nombre de imagen
    assert pc.registered_pids("qgis", registry=reg) == []      # los muertos salen del registro


def test_sin_pids_registrados_pide_confirmacion_y_no_mata(tmp_path):
    calls: list = []
    res = pc.kill_software("qgis", run=_runner({}, calls), registry=tmp_path / "vacio.json",
                           find_pids=lambda exe: [999] if exe == "qgis-bin.exe" else [])
    assert res["requires_confirmation"] is True and res["running"] == {"qgis-bin.exe": [999]}
    assert calls == [] and res["killed"] == []


def test_force_all_mata_por_nombre_de_imagen(tmp_path):
    calls: list = []
    res = pc.kill_software("arcgispro", run=_runner({"default": 0}, calls), registry=tmp_path / "vacio.json",
                           force_all=True)
    assert res["scope"] == "all_instances" and res["killed"] == ["ArcGISPro.exe"]
    assert calls == [["taskkill", "/F", "/T", "/IM", "ArcGISPro.exe"]]


def test_nada_en_ejecucion_no_pide_confirmacion(tmp_path):
    res = pc.kill_software("metashape", run=_runner({}, []), registry=tmp_path / "vacio.json",
                           find_pids=lambda exe: [])
    assert "requires_confirmation" not in res and res["not_running"] == ["metashape.exe"]


def test_distingue_acceso_denegado_de_no_encontrado(tmp_path):
    reg = tmp_path / "pids.json"
    pc.register_pid("envi", 10, registry=reg)
    pc.register_pid("envi", 11, registry=reg)
    pc.register_pid("envi", 12, registry=reg)
    codes = {("taskkill", "/F", "/T", "/PID", "10"): 5, ("taskkill", "/F", "/T", "/PID", "11"): 128,
             ("taskkill", "/F", "/T", "/PID", "12"): 0}
    res = pc.kill_software("envi", run=_runner(codes, []), registry=reg)
    assert res["denied"] == ["pid 10"] and res["not_running"] == ["pid 11"] and res["killed"] == ["pid 12"]
    assert pc.registered_pids("envi", registry=reg) == [10]     # el denegado sigue vivo: se conserva


def test_software_fuera_de_la_lista_cerrada_se_rechaza(tmp_path):
    assert "error" in pc.kill_software("cmd.exe && del *", registry=tmp_path / "x.json")
