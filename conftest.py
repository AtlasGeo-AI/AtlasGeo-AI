"""Aislamiento global de tests: nunca deben tocar el perfil real (`~/.atlasai`) ni su registro de workspaces."""

import atexit
import os
import shutil
import tempfile

import pytest

# Se fija al IMPORTAR este archivo (antes de recoger los tests): los módulos crean sus loggers al importarse y, si el perfil
# no estaba ya redirigido, los errores de prueba (un .laz inexistente a propósito, un ODM que no responde...) acababan en
# ~/.atlasai/logs y salían en el «Registro en vivo» de la WebUI como si fueran errores reales.
if not os.environ.get("ATLAS_AI_HOME"):
    _PERFIL_TESTS = tempfile.mkdtemp(prefix="atlas_home_tests_")
    os.environ["ATLAS_AI_HOME"] = _PERFIL_TESTS
    atexit.register(shutil.rmtree, _PERFIL_TESTS, ignore_errors=True)


@pytest.fixture(autouse=True)
def _aislar_registro_de_workspaces(tmp_path_factory, monkeypatch):
    from atlas_ai.tools import config_store

    reg = tmp_path_factory.mktemp("ws_registry") / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", reg)
