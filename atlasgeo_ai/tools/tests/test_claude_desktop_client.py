# ==============================================================================
# SCRIPT_ID: test_claude_desktop_client
# DESCRIPTION: `setup --auto --client claude` funciona con la instalacion clasica de Claude Desktop
#   (%APPDATA%\Claude) y con la nueva (%LOCALAPPDATA%\Claude-Data\claude_<hash>), y con las dos a la vez; la app se
#   detecta aunque no este en el PATH y `claude` (Claude Code) no cuenta como Claude Desktop.
# INPUTS: {"tmp_path": "APPDATA, LOCALAPPDATA y HOME simulados"}
# OUTPUTS: {"asserts": "pytest"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

import json

import pytest

from atlasgeo_ai.tools import clients

HASH = "claude_pzs8sxrjxfjjc"


@pytest.fixture
def maquina(tmp_path, monkeypatch):
    roaming, local, home = tmp_path / "Roaming", tmp_path / "Local", tmp_path / "home"
    for d in (roaming, local, home):
        d.mkdir()
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(clients, "_home", lambda: home)
    monkeypatch.setattr(clients.shutil, "which", lambda name: None)
    monkeypatch.setattr(clients, "_store_package_installed", lambda packages: False)
    return {"clasica": roaming / "Claude", "nueva": local / "Claude-Data" / HASH}


def _con_gateway(path):
    return clients.GATEWAY_NAME in json.loads(path.read_text(encoding="utf-8"))["mcpServers"]


def _config(folder):
    return folder / clients.CLAUDE_DESKTOP_CONFIG


@pytest.mark.parametrize("version", ["clasica", "nueva"])
def test_una_sola_instalacion_recibe_el_gateway(maquina, version):
    maquina[version].mkdir(parents=True)                       # la carpeta la crea la app; el archivo aun no existe
    rep = clients.autoconfigure("claude")
    assert not rep["skipped"] and len(rep["written"]) == 1
    assert _con_gateway(_config(maquina[version]))
    assert clients._gateway_configured("claude")


def test_con_las_dos_instalaciones_se_escribe_en_ambas_y_se_quita_de_ambas(maquina):
    for folder in maquina.values():
        folder.mkdir(parents=True)
    _config(maquina["clasica"]).write_text(json.dumps({"mcpServers": {"otro": {"command": "x"}}}), encoding="utf-8")
    clients.autoconfigure("claude")
    assert all(_con_gateway(_config(f)) for f in maquina.values())
    assert "otro" in json.loads(_config(maquina["clasica"]).read_text(encoding="utf-8"))["mcpServers"]
    rep = clients.remove_client_config("claude")
    assert rep["estado"] == "eliminado" and str(_config(maquina["nueva"])) in rep["path"]
    assert not any(_con_gateway(_config(f)) for f in maquina.values())


def test_sin_instalacion_no_escribe_y_dice_como_indicarla(maquina):
    rep = clients.autoconfigure("claude")
    assert not rep["written"] and "--target" in rep["skipped"][0]["claude"]
    assert not maquina["clasica"].exists()


def test_claude_code_en_el_path_no_es_claude_desktop(maquina, monkeypatch):
    monkeypatch.setattr(clients.shutil, "which", lambda name: "/bin/claude" if name == "claude" else None)
    assert not clients._binary_installed(clients.CLIENTS["claude"])
    assert clients._binary_installed(clients.CLIENTS["claude-code"])


def test_target_explicito_escribe_solo_ahi(maquina, tmp_path):
    maquina["nueva"].mkdir(parents=True)
    destino = tmp_path / "otro" / "claude_desktop_config.json"
    destino.parent.mkdir()
    clients.autoconfigure("claude", target=str(destino))
    assert _con_gateway(destino) and not _config(maquina["nueva"]).exists()
