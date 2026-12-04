# ==============================================================================
# SCRIPT_ID: qgis_config_tests
# DESCRIPTION: Configuracion: puerto no numerico, token y puerto leidos del perfil del usuario.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json as _json

from qgis_testkit import QGIS_DIR, load_isolated

from atlasgeo_ai.paths import qgis_port_path, qgis_token_path

def test_config_tolera_puerto_no_numerico(monkeypatch):
    monkeypatch.setenv("QGIS_MCP_PORT", "abc")
    monkeypatch.setenv("QGIS_MCP_TIMEOUT", "")
    cfg = load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.PORT == 9876 and cfg.TIMEOUT_DEFAULT == 30.0
    monkeypatch.setenv("QGIS_MCP_PORT", "9999")
    monkeypatch.setenv("QGIS_MCP_TIMEOUT", "45")
    cfg = load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.PORT == 9999 and cfg.TIMEOUT_DEFAULT == 45.0


def test_config_token_y_puerto_se_leen_del_perfil(perfil, monkeypatch):
    cfg = load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.read_token() == "" and cfg.resolve_port() == 9876 and cfg.auth_enabled() is True
    qgis_token_path().parent.mkdir(parents=True)
    qgis_token_path().write_text("abc123\n", encoding="utf-8")
    qgis_port_path().write_text(_json.dumps({"port": 9911}), encoding="utf-8")
    assert cfg.read_token() == "abc123" and cfg.resolve_port() == 9911
    monkeypatch.setenv("QGIS_MCP_TOKEN", "desde_env")
    monkeypatch.setenv("QGIS_MCP_PORT", "9922")
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    cfg = load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.read_token() == "desde_env" and cfg.resolve_port() == 9922 and cfg.auth_enabled() is False


def test_el_host_por_defecto_es_ipv4_como_el_plugin(monkeypatch):
    """El plugin escucha solo en 127.0.0.1: con "localhost" Windows prueba antes ::1 (~2 s) y la sonda de QGIS
    abierto (0,5 s) lo daba por cerrado, asi que todo se procesaba sin ventana."""
    monkeypatch.delenv("QGIS_MCP_HOST", raising=False)
    assert load_isolated(QGIS_DIR, "src.setting.config").HOST == "127.0.0.1"
