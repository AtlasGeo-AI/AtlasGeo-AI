"""Puente RustGIS: eleccion de modo, argumentos de rustgis-cli y deteccion."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

import pytest  # noqa: E402

pytest.importorskip("mcp")
from atlas_ai.builtin_mcps.rustgis import server as rg  # noqa: E402


def test_args_siempre_con_yes_y_attach_solo_en_attach():
    assert rg.cli_args("standalone") == ["mcp", "--yes"]
    assert rg.cli_args("attach") == ["mcp", "--attach", "--yes"]


def test_modo_auto_sigue_al_relay(monkeypatch):
    monkeypatch.delenv("RUSTGIS_MCP_MODE", raising=False)
    monkeypatch.setattr(rg, "relay_open", lambda *_: True)
    assert rg.wanted_mode() == "attach"
    monkeypatch.setattr(rg, "relay_open", lambda *_: False)
    assert rg.wanted_mode() == "standalone"


def test_modo_forzado(monkeypatch):
    monkeypatch.setenv("RUSTGIS_MCP_MODE", "standalone")
    monkeypatch.setattr(rg, "relay_open", lambda *_: True)
    assert rg.wanted_mode() == "standalone"


def test_relay_cerrado_en_puerto_libre():
    assert rg.relay_open(1) is False


def test_detect_rustgis_con_ruta_explicita(monkeypatch, tmp_path):
    from atlas_ai.tools import installer

    exe = tmp_path / "rustgis-cli.exe"
    exe.write_text("")
    monkeypatch.setenv("RUSTGIS_CLI_PATH", str(exe))
    assert installer._detect_rustgis() == {"instalado": True, "cli_path": str(exe)}


def test_sin_ventana_avisa_siempre(monkeypatch):
    monkeypatch.setattr(rg, "app_running", lambda: False)
    full = rg._notice("standalone", None, True)
    corto = rg._notice("standalone", "standalone", False)
    assert "NO vera" in full and "Ctrl+K" in full
    assert corto and "sin ventana" in corto


def test_app_abierta_sin_relay_pide_activarlo(monkeypatch):
    monkeypatch.setattr(rg, "app_running", lambda: True)
    assert "esta apagado" in rg._notice("standalone", None, True)


def test_attach_no_avisa_salvo_al_cambiar_de_modo():
    assert rg._notice("attach", "attach", False) is None
    assert rg._notice("attach", None, True) is None
    assert "proyecto propio" in rg._notice("attach", "standalone", True)
