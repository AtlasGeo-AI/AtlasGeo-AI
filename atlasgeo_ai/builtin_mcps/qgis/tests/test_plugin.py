"""Plugin de QGIS (con QGIS/Qt simulado): token, handshake, confirm en delete_file y serializacion."""

from __future__ import annotations

import json as _json

from qgis_testkit import QGIS_DIR, _feed, _plugin, _server_with_socket

from atlasgeo_ai.paths import qgis_port_path, qgis_token_path, tools_dir


def test_enumeraciones_compatibles_con_qt5_y_qt6(perfil, monkeypatch):
    from types import SimpleNamespace

    plugin = _plugin(monkeypatch)
    enum_member = plugin.ui.enum_member
    qt5 = SimpleNamespace(NoGeometry=1)
    qt6 = SimpleNamespace(Flag=SimpleNamespace(NoGeometry=2))
    assert enum_member(qt5, "Flag", "NoGeometry") == 1
    assert enum_member(qt6, "Flag", "NoGeometry") == 2
    assert enum_member(SimpleNamespace(Flag=SimpleNamespace(Optional=0)), "Flag", "Optional") == 0

def test_plugin_genera_token_solo_usuario_y_lo_reutiliza(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    token = plugin.atlas_paths.load_or_create_token()
    assert len(token) >= 32 and qgis_token_path().read_text(encoding="utf-8") == token
    assert plugin.atlas_paths.load_or_create_token() == token
    plugin.atlas_paths.write_port_file(9911)
    assert _json.loads(qgis_port_path().read_text(encoding="utf-8"))["port"] == 9911
    plugin.atlas_paths.remove_port_file()
    assert not qgis_port_path().exists()


def test_cerrar_una_qgis_no_borra_el_puerto_de_otra(perfil, monkeypatch):
    """Con dos QGIS abiertas, el archivo de puerto es de la ultima que arranco: la otra no lo borra al cerrarse."""
    plugin = _plugin(monkeypatch)
    qgis_port_path().parent.mkdir(parents=True, exist_ok=True)
    qgis_port_path().write_text(_json.dumps({"port": 9912, "pid": -1}), encoding="utf-8")
    plugin.atlas_paths.remove_port_file()
    assert _json.loads(qgis_port_path().read_text(encoding="utf-8"))["port"] == 9912


def test_plugin_cierra_la_conexion_sin_token_valido(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"type": "run_qgis_code", "params": {"code": "import os"}})   # sin handshake
    assert sock.disconnectFromHost.called and replies[-1]["message"] == "unauthorized"
    assert all(r.get("result", {}).get("ran") is None for r in replies)           # no se ejecuto nada

    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"auth": "token-incorrecto"})
    assert sock.disconnectFromHost.called and replies[-1]["status"] == "error"


def test_plugin_acepta_comandos_tras_el_handshake_correcto(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"auth": srv.token}, {"type": "ping", "params": {}})
    assert not sock.disconnectFromHost.called
    assert replies[0]["result"] == {"authenticated": True} and replies[1]["result"] == {"ran": "ping"}


def test_plugin_auth_desactivada_con_qgis_mcp_auth_0(perfil, monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    plugin = _plugin(monkeypatch)
    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"type": "ping", "params": {}})
    assert not sock.disconnectFromHost.called and replies[0]["result"] == {"ran": "ping"}
    assert not qgis_token_path().exists()


def test_plugin_no_ejecuta_codigo_con_autenticacion_desactivada(perfil, monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    plugin = _plugin(monkeypatch)
    srv = plugin.server.QgisMCPServer(port=1)
    result = srv.execute_command({"type": "run_qgis_code", "params": {"code": "_result = 1"}})
    assert result["status"] == "error"
    assert "autenticacion" in result["message"]


def test_plugin_delete_file_exige_confirm_true(perfil, monkeypatch, tmp_path):
    plugin = _plugin(monkeypatch)
    srv = plugin.server.QgisMCPServer(port=1)
    f = tmp_path / "p.qgz"
    f.write_text("x", encoding="utf-8")
    assert "confirm" in srv.delete_file(str(f))["error"] and f.exists()
    assert "confirm" in srv.delete_file(str(f), confirm="true")["error"] and f.exists()
    assert srv.delete_file(str(f), confirm=True)["status"] == "success" and not f.exists()


def test_el_plugin_serializa_fechas_en_iso_y_el_tipo_de_geometria_por_nombre():
    serialize = (QGIS_DIR / "plugin_mcp_qgis" / "serialize.py").read_text(encoding="utf-8")
    project = (QGIS_DIR / "plugin_mcp_qgis" / "commands" / "project.py").read_text(encoding="utf-8")
    assert "isinstance(value, (QDateTime, QDate, QTime))" in serialize and "Qt.DateFormat.ISODate" in serialize
    assert "QgsWkbTypes.geometryDisplayString" in project


def test_plugin_recarga_el_grupo_atlasgeo_de_la_caja_de_herramientas(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    calls = []

    class Provider:
        def refreshAlgorithms(self):
            calls.append("refresh")

        def summary(self):
            return {"algorithms": ["atlasgeoai:area_poligonos"], "errors": {}}

    class Module:
        PROVIDER_ID = "atlasgeoai"

        @staticmethod
        def register(folder, icon=None):
            calls.append(("register", folder))
            return Provider()

    monkeypatch.setattr(plugin.commands.system, "atlasgeo_provider", Module)
    registry = plugin.commands.system.QgsApplication.processingRegistry.return_value
    srv = plugin.server.QgisMCPServer(port=1)

    registry.providerById.return_value = None                       # aun no registrado: se registra
    out = srv.execute_command({"type": "refresh_atlasgeo_tools", "params": {}})
    assert out == {"status": "success", "result": {"algorithms": ["atlasgeoai:area_poligonos"], "errors": {}}}
    assert calls == [("register", tools_dir("qgis"))]

    registry.providerById.return_value = Provider()                 # ya registrado: solo se recarga
    srv.execute_command({"type": "refresh_atlasgeo_tools", "params": {}})
    assert calls[-1] == "refresh"
