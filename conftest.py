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


# El cerebro BASE esta versionado en el repo y el modo "development" escribe ahi: sin esto, cada corrida de la
# suite dejaba fixtures de tests (fuente_ok, skill_mala2...) en atlas_ai/brain_base/nodes.jsonl.
if not os.environ.get("ATLAS_AI_BRAIN_BASE"):
    _BASE_TESTS = tempfile.mkdtemp(prefix="atlas_brain_base_tests_")
    _real = os.path.join(os.path.dirname(os.path.abspath(__file__)), "atlas_ai", "brain_base")
    if os.path.isdir(_real):
        shutil.copytree(_real, _BASE_TESTS, dirs_exist_ok=True)
    os.environ["ATLAS_AI_BRAIN_BASE"] = _BASE_TESTS
    atexit.register(shutil.rmtree, _BASE_TESTS, ignore_errors=True)


@pytest.fixture(autouse=True)
def _aislar_registro_de_workspaces(tmp_path_factory, monkeypatch):
    from atlas_ai.tools import config_store

    reg = tmp_path_factory.mktemp("ws_registry") / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", reg)
