# ==============================================================================
# SCRIPT_ID: installer_postgis_local_tests
# DESCRIPTION: _setup_postgis_local: sin TTY no pregunta nada (requiere_interactivo)
#   y no sobrescribe un alias existente sin confirmacion.
# INPUTS: {}
# OUTPUTS: {"asserts": "estados de _setup_postgis_local"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.tools import installer  # noqa: E402


@pytest.fixture()
def pg_instalado(monkeypatch):
    monkeypatch.setattr(installer, "_detect_postgres", lambda: {"instalado": True, "psql": "psql", "origen": "x"})


def test_sin_tty_no_pregunta(monkeypatch, pg_instalado):
    class NoTty:
        def isatty(self):
            return False

    monkeypatch.setattr(sys, "stdin", NoTty())

    def boom(*a, **k):
        raise AssertionError("no debe pedir entrada sin TTY")

    monkeypatch.setattr("builtins.input", boom)
    monkeypatch.setattr("getpass.getpass", boom)
    assert installer._setup_postgis_local(yes=True)["estado"] == "requiere_interactivo"


def test_sin_postgres_se_reporta_antes_que_el_tty(monkeypatch):
    monkeypatch.setattr(installer, "_detect_postgres", lambda: {"instalado": False, "psql": None})
    assert installer._setup_postgis_local()["estado"] == "sin_postgres"


def test_alias_existente_no_se_sobrescribe_sin_confirmar(monkeypatch, pg_instalado):
    class Tty:
        def isatty(self):
            return True

    monkeypatch.setattr(sys, "stdin", Tty())
    monkeypatch.setattr(installer, "ask_yes", lambda *a, **k: False)

    class FakeCfg:
        def list_postgis_conns(self):
            return {"postgis_local": {"host": "h"}}

        def add_postgis_conn(self, *a, **k):
            raise AssertionError("no debe sobrescribir")

    monkeypatch.setattr("atlasgeo_ai.tools.config_store.AtlasConfig", FakeCfg)
    monkeypatch.setattr("builtins.input", lambda *a: (_ for _ in ()).throw(AssertionError("no debe preguntar")))
    out = installer._setup_postgis_local(yes=True)
    assert out["estado"] == "alias_existente" and out["conn"] == "postgis_local"
