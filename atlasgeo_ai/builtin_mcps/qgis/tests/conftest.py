"""Fixtures compartidas por las pruebas del MCP de QGIS (los ayudantes viven en ``qgis_testkit``)."""

from __future__ import annotations

import pytest
from qgis_testkit import Q, FakeClient


@pytest.fixture()
def fake(monkeypatch):
    """Sustituye la conexion TCP por un cliente falso con respuestas encoladas."""

    def install(*replies):
        c = FakeClient(replies)

        async def get_conn():
            return c

        async def noop(*a, **k):
            return None

        async def nosleep(_):
            return None

        async def listening():
            return True                      # cliente falso = QGIS abierto

        monkeypatch.setattr(Q.connection, "plugin_listening", listening)
        monkeypatch.setattr(Q.connection, "get_qgis_connection", get_conn)
        monkeypatch.setattr(Q.connection, "invalidate_connection", noop)
        monkeypatch.setattr(Q.connection.asyncio, "sleep", nosleep)
        monkeypatch.setattr(Q.connection, "_first_successful_connection", True)
        return c

    return install


@pytest.fixture
def strict(monkeypatch, tmp_path):
    """Modo estricto de ``run_qgis_code`` con el log y los scripts guardados en una carpeta temporal."""
    monkeypatch.delenv("ATLASGEO_QGIS_STRICT", raising=False)
    monkeypatch.setattr(Q.code_policy, "DIR_LOG", tmp_path / "logs")
    monkeypatch.setattr(Q.script_persistence, "GENERATED_SCRIPTS_PATH", tmp_path / "qgis")
    Q.code_policy.reset_code_calls()
    return tmp_path


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    """Workspace de prueba: la guarda de rutas solo deja escribir dentro de el."""
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("QGIS_MCP_ALLOWED_ROOTS", str(root))
    monkeypatch.setattr(Q.outguard, "allowed_roots", lambda: [root.resolve()])
    return root


@pytest.fixture()
def perfil(monkeypatch, tmp_path):
    """Perfil de usuario aislado (ATLASGEO_HOME) y sin variables de autenticacion heredadas."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    for var in ("QGIS_MCP_TOKEN", "QGIS_MCP_AUTH", "QGIS_MCP_PORT"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path / "perfil"
