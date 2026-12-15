"""Aislamiento global de tests: nunca deben tocar el perfil real (`~/.atlasgeo`) ni su registro de workspaces."""

import atexit
import os
import shutil
import tempfile

import pytest

# Se fija al IMPORTAR este archivo (antes de recoger los tests): los módulos crean sus loggers al importarse y, si el perfil
# no estaba ya redirigido, los errores de prueba (un .laz inexistente a propósito, un servidor que no responde...) acababan en
# ~/.atlasgeo/logs y salían en el «Registro en vivo» de la WebUI como si fueran errores reales.
if not os.environ.get("ATLASGEO_HOME"):
    _PERFIL_TESTS = tempfile.mkdtemp(prefix="atlasgeo_home_tests_")
    os.environ["ATLASGEO_HOME"] = _PERFIL_TESTS
    os.environ.pop("LOGS_PATH", None)   # heredada del gateway apuntaria a los logs reales del perfil
    atexit.register(shutil.rmtree, _PERFIL_TESTS, ignore_errors=True)


# El cerebro BASE esta versionado en el repo y un checkout del repo puede escribir ahi: sin esto, cada corrida de la
# suite dejaba fixtures de tests (fuente_ok, skill_mala2...) en atlasgeo_ai/brain_base/nodes.jsonl.
if not os.environ.get("ATLASGEO_BRAIN_BASE"):
    _BASE_TESTS = tempfile.mkdtemp(prefix="atlasgeo_brain_base_tests_")
    _real = os.path.join(os.path.dirname(os.path.abspath(__file__)), "atlasgeo_ai", "brain_base")
    if os.path.isdir(_real):
        shutil.copytree(_real, _BASE_TESTS, dirs_exist_ok=True)
    os.environ["ATLASGEO_BRAIN_BASE"] = _BASE_TESTS
    atexit.register(shutil.rmtree, _BASE_TESTS, ignore_errors=True)


# WebUI: el TestClient usa Host `testserver` (solo permitido con ATLASGEO_WEBUI_TESTING) y toda peticion no segura
# exige el token de sesion; se inyecta por defecto en cada TestClient (los tests de seguridad lo sobreescriben).
os.environ.setdefault("ATLASGEO_WEBUI_TESTING", "1")
os.environ.setdefault("ATLASGEO_WEBUI_TOKEN", "atlasgeo-test-token")
try:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from starlette.testclient import TestClient as _TestClient

    _orig_init = _TestClient.__init__

    def _init_con_token(self, *args, **kwargs):
        _orig_init(self, *args, **kwargs)
        self.headers.setdefault("X-AtlasGeo-Token", os.environ["ATLASGEO_WEBUI_TOKEN"])

    _TestClient.__init__ = _init_con_token
except ImportError:  # sin starlette/httpx no hay tests de WebUI
    pass



@pytest.fixture(autouse=True)
def _aislar_registro_de_workspaces(tmp_path_factory, monkeypatch):
    from atlasgeo_ai.core import config_store

    reg = tmp_path_factory.mktemp("ws_registry") / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", reg)
