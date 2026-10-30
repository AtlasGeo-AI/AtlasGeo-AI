# ==============================================================================
# SCRIPT_ID: test_claude_code_client
# DESCRIPTION: Claude Code es un cliente propio del instalador: escribe en ~/.claude.json
#   (clave mcpServers) sin tocar el resto del archivo y sin la variable NO_DAEMON.
# INPUTS: {"tmp_path": "carpeta temporal usada como HOME"}
# OUTPUTS: {"asserts": "pytest"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

import json

from atlasgeo_ai.tools import clients


def test_claude_code_esta_registrado_y_apunta_a_claude_json(tmp_path, monkeypatch):
    monkeypatch.setattr(clients, "_home", lambda: tmp_path)
    assert "claude-code" in clients.CLIENT_NAMES
    assert clients.CLIENTS["claude-code"]["targets"]() == [tmp_path / ".claude.json"]


def test_escribe_el_gateway_conservando_el_resto_de_claude_json(tmp_path, monkeypatch):
    monkeypatch.setattr(clients, "_home", lambda: tmp_path)
    cfg = tmp_path / ".claude.json"
    cfg.write_text(json.dumps({"numStartups": 7, "mcpServers": {"otro": {"command": "x"}}}, indent=2), encoding="utf-8")

    payload = clients.build_client_payload("claude-code")
    clients.write_client_config("claude-code", payload, cfg)

    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["numStartups"] == 7
    assert "otro" in data["mcpServers"]
    gateway = data["mcpServers"][clients.GATEWAY_NAME]
    assert "ATLASGEO_GATEWAY_NO_DAEMON" not in gateway.get("env", {})
    assert clients._gateway_configured("claude-code")
