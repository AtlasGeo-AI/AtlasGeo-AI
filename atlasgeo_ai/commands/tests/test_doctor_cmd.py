# ==============================================================================
# SCRIPT_ID: commands_doctor_tests
# DESCRIPTION: Tests de las comprobaciones de `atlasgeo doctor` (sin producto GIS real).
# INPUTS: {}
# OUTPUTS: {"asserts": "forma de los checks y tolerancia a fallos"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.commands import doctor_cmd

LEVELS = {"ok", "warn", "err"}


def test_run_checks_devuelve_tuplas_validas():
    checks = doctor_cmd.run_checks()
    assert checks
    for level, label, detail in checks:
        assert level in LEVELS and label and isinstance(detail, str)


def test_una_comprobacion_rota_no_tumba_el_diagnostico(monkeypatch):
    def boom():
        raise RuntimeError("fallo simulado")

    monkeypatch.setattr(doctor_cmd, "check_qgis", boom)
    checks = doctor_cmd.run_checks()
    assert any(c[1] == "boom" or "fallo simulado" in c[2] for c in checks)
    assert len(checks) > 1


def test_qgis_ausente_es_aviso_no_error(monkeypatch):
    monkeypatch.setattr(doctor_cmd.shutil, "which", lambda *_: None)
    monkeypatch.setattr(doctor_cmd.glob, "glob", lambda *_: [])
    (level, label, _), = doctor_cmd.check_qgis()
    assert (level, label) == ("warn", "QGIS")


def test_puerto_ocupado_se_detecta():
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    try:
        assert doctor_cmd._port_in_use(s.getsockname()[1]) is True
    finally:
        s.close()
