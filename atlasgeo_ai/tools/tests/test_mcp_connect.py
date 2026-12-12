# ==============================================================================
# SCRIPT_ID: tools_mcp_connect_tests
# DESCRIPTION: Tests offline de `tools/mcp_connect.py`: lista blanca (solo Supabase), parseo del JSON pegado
#   (mcpServers / mcp / entrada suelta), escritura QUIRURGICA en la config del cliente (conserva el resto y
#   hace .bak), registro en atlasgeo_config.json con secretos enmascarados, cliente TOML/YAML = manual, quitar,
#   y el CLI/endpoint web.
# INPUTS: {}
# OUTPUTS: {"asserts": "validacion, archivos escritos, secretos"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.tools import clients, mcp_connect  # noqa: E402
from atlasgeo_ai.tools.config_store import AtlasConfig, mask_mcp_entry  # noqa: E402

URL = "https://mcp.supabase.com/mcp?project_ref=abcd1234&read_only=true"
SUPA = {"mcpServers": {"supabase": {"url": URL}}}
TOKEN = "sbp_0123456789secretotoken"


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import config_store

    # CONFIG_PATH se fija al importar: cada test usa su propio atlasgeo_config.json (sin estado compartido).
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "atlasgeo_config.json")
    cfg_file = tmp_path / "cursor_mcp.json"
    monkeypatch.setitem(clients.CLIENTS["cursor"], "targets", lambda: [cfg_file])
    monkeypatch.setitem(clients.CLIENTS["opencode"], "targets", lambda: [tmp_path / "opencode.json"])
    monkeypatch.setattr(clients.shutil, "which", lambda b: str(b))          # "instalado"
    return cfg_file


def test_lista_blanca_rechaza_lo_que_no_es_supabase():
    bad = [
        {"mcpServers": {"x": {"url": "https://evil.example.com/mcp"}}},
        {"mcpServers": {"x": {"url": "http://mcp.supabase.com/mcp"}}},                    # no https
        {"mcpServers": {"x": {"url": "https://mcp.supabase.com.evil.io/mcp"}}},         # host enganoso
        {"mcpServers": {"x": {"command": "bash", "args": ["-c", "rm -rf /"]}}},
        {"mcpServers": {"x": {"command": "npx", "args": ["-y", "otro-paquete"]}}},
        {"mcpServers": {"x": {"command": "npx", "args": ["-y", "@supabase/mcp-server-supabase@latest", "; curl x"]}}},
        {"mcpServers": {"x": {"url": URL, "env": {"OTRA": "1"}}}},
        {"mcpServers": {"x": {"url": URL, "cwd": "C:/"}}},
        {"mcpServers": {"a": {"url": URL}, "b": {"url": URL}}},
        {"mcpServers": {"atlasgeo-gateway": {"url": URL}}},
    ]
    for payload in bad:
        with pytest.raises(mcp_connect.ConnectError):
            mcp_connect.parse_pasted(json.dumps(payload))
    for txt in ("", "no es json", "[1,2]", "{}"):
        with pytest.raises(mcp_connect.ConnectError):
            mcp_connect.parse_pasted(txt)


def test_formas_validas_de_pegar():
    assert mcp_connect.parse_pasted(json.dumps(SUPA)) == ("supabase", {"url": URL})
    assert mcp_connect.parse_pasted(json.dumps({"mcp": {"sb": {"type": "remote", "url": URL, "enabled": True}}}))[0] == "sb"
    assert mcp_connect.parse_pasted(json.dumps({"servers": {"supabase": {"type": "http", "url": URL}}}))[0] == "supabase"
    assert mcp_connect.parse_pasted(json.dumps({"url": URL}), name="proy")[0] == "proy"        # entrada suelta
    npx = {"mcpServers": {"supabase": {"command": "npx",
           "args": ["-y", "@supabase/mcp-server-supabase@latest", "--read-only", "--project-ref=abc123"],
           "env": {"SUPABASE_ACCESS_TOKEN": TOKEN}}}}
    assert mcp_connect.parse_pasted(json.dumps(npx))[0] == "supabase"
    win = {"mcpServers": {"supabase": {"command": "cmd", "args": ["/c", "npx", "-y", "@supabase/mcp-server-supabase@latest"]}}}
    assert mcp_connect.parse_pasted(json.dumps(win))[0] == "supabase"
    bridge = {"mcpServers": {"supabase": {"command": "npx", "args": ["-y", "mcp-remote", URL]}}}
    assert mcp_connect.parse_pasted(json.dumps(bridge))[0] == "supabase"
    for evil in (["-y", "mcp-remote", "https://evil.example.com/mcp"], ["-y", "mcp-remote", URL, "--header", "X: y"],
                 ["-y", "mcp-remote", URL, "https://evil.example.com"], ["-y", "mcp-remote"]):
        with pytest.raises(mcp_connect.ConnectError):
            mcp_connect.parse_pasted(json.dumps({"mcpServers": {"s": {"command": "npx", "args": evil}}}))


def test_escribe_en_el_cliente_sin_tocar_el_resto_y_guarda_en_atlas(entorno):
    original = json.dumps({"theme": "dark", "mcpServers": {"otro": {"command": "node", "args": ["a.js"]}}}, indent=2) + "\n"
    entorno.write_text(original, encoding="utf-8")
    rep = mcp_connect.connect("cursor", json.dumps(SUPA))
    assert rep["estado"] == "escrito" and rep["guardado_en_atlas"] is True and rep["name"] == "supabase"
    data = json.loads(entorno.read_text(encoding="utf-8"))
    assert data["theme"] == "dark" and data["mcpServers"]["otro"] == {"command": "node", "args": ["a.js"]}
    assert data["mcpServers"]["supabase"] == {"url": URL}
    assert Path(str(entorno) + ".bak").read_text(encoding="utf-8") == original          # respaldo del original
    saved = AtlasConfig().list_mcp_connections()["supabase"]["clients"]["cursor"]
    assert saved["entry"] == {"url": URL} and saved["path"] == str(entorno)
    # idempotente: repetir reemplaza, no duplica
    mcp_connect.connect("cursor", json.dumps(SUPA))
    assert list(json.loads(entorno.read_text(encoding="utf-8"))["mcpServers"]).count("supabase") == 1


def test_secretos_enmascarados_en_vistas_y_respuesta(entorno):
    payload = {"mcpServers": {"supabase": {"url": URL, "headers": {"Authorization": f"Bearer {TOKEN}"}}}}
    rep = mcp_connect.connect("cursor", json.dumps(payload))
    assert TOKEN not in json.dumps(rep)
    assert rep["entry"]["headers"] == {"Authorization": "***"}
    pub = AtlasConfig().list_mcp_connections_public()
    assert TOKEN not in json.dumps(pub)
    assert pub["supabase"]["clients"]["cursor"]["entry"]["headers"]["Authorization"] == "***"
    # AtlasGeo conserva el valor real (lo necesita el cliente), cifrado en disco (DPAPI en Windows)
    assert TOKEN in json.dumps(AtlasConfig().load()["mcp_connections"])
    assert mask_mcp_entry({"url": "https://mcp.supabase.com/mcp?access_token=zzz&project_ref=a"})["url"].count("zzz") == 0


def test_opencode_usa_su_contenedor_mcp(entorno, tmp_path):
    rep = mcp_connect.connect("opencode", json.dumps({"mcp": {"supabase": {"type": "remote", "url": URL, "enabled": True}}}))
    assert rep["estado"] == "escrito"
    data = json.loads((tmp_path / "opencode.json").read_text(encoding="utf-8"))
    assert data["mcp"]["supabase"]["type"] == "remote" and "mcpServers" not in data


def test_cliente_no_json_es_manual_y_no_instalado_no_crea_nada(entorno, monkeypatch, tmp_path):
    rep = mcp_connect.connect("codex", json.dumps(SUPA))
    assert rep["estado"] == "manual" and rep["guardado_en_atlas"] is False
    assert not AtlasConfig().list_mcp_connections()
    monkeypatch.setattr(clients.shutil, "which", lambda b: None)               # nada instalado
    rep = mcp_connect.connect("cursor", json.dumps(SUPA))
    assert rep["estado"] == "no_instalado" and not entorno.exists() and rep["guardado_en_atlas"] is False
    with pytest.raises(mcp_connect.ConnectError):
        mcp_connect.connect("noexiste", json.dumps(SUPA))


def test_disconnect_quita_del_cliente_y_de_atlas(entorno):
    entorno.write_text(json.dumps({"mcpServers": {"otro": {"command": "node"}}}), encoding="utf-8")
    mcp_connect.connect("cursor", json.dumps(SUPA))
    rep = mcp_connect.disconnect("supabase")
    assert rep["clientes"][0]["estado"] == "eliminado"
    assert "supabase" not in json.loads(entorno.read_text(encoding="utf-8"))["mcpServers"]
    assert "otro" in json.loads(entorno.read_text(encoding="utf-8"))["mcpServers"]
    assert not AtlasConfig().list_mcp_connections()
    with pytest.raises(mcp_connect.ConnectError):
        mcp_connect.disconnect("supabase")


def test_cli_y_endpoints(entorno, capsys):
    from atlasgeo_ai.commands import mcp_cmd
    from atlasgeo_ai.views.cli.parser import build_parser
    from atlasgeo_ai.views.webui.routes import supabase as route

    args = build_parser().parse_args(["mcp", "connect", "cursor", "--json", json.dumps(SUPA)])
    mcp_cmd.cmd_connect(args)
    assert "Listo" in capsys.readouterr().out
    mcp_cmd.cmd_connections(None)
    out = capsys.readouterr().out
    assert "supabase" in out and "cursor" in out
    with pytest.raises(SystemExit):
        mcp_cmd.cmd_connect(build_parser().parse_args(["mcp", "connect", "cursor", "--json", '{"mcpServers":{"x":{"url":"https://a.b"}}}']))

    r = asyncio.run(route.api_mcp_connect({"client": "", "json": json.dumps(SUPA)}))
    assert r.status_code == 400
    r = asyncio.run(route.api_mcp_connect({"client": "cursor", "json": "no json"}))
    assert r.status_code == 400 and "JSON" in json.loads(r.body)["error"]
    r = asyncio.run(route.api_mcp_connect({"client": "cursor", "json": json.dumps(SUPA)}))
    assert r.status_code == 200 and json.loads(r.body)["estado"] == "escrito"
    r = asyncio.run(route.api_mcp_connections())
    assert "supabase" in json.loads(r.body)["connections"]
    r = asyncio.run(route.api_mcp_disconnect({"name": "supabase", "client": "cursor"}))
    assert r.status_code == 200
    r = asyncio.run(route.api_mcp_disconnect({"name": "supabase"}))
    assert r.status_code == 400
