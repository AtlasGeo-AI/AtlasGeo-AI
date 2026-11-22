"""Puente RustGIS: eleccion de modo, argumentos de rustgis-cli y deteccion."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

import pytest  # noqa: E402

pytest.importorskip("mcp")
from atlasgeo_ai.builtin_mcps.rustgis import server as rg  # noqa: E402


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
    from atlasgeo_ai.tools import installer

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


def test_hijo_muerto_se_reinicia_y_reintenta_una_vez(monkeypatch):
    import asyncio

    import anyio

    class Sess:
        def __init__(self, fail):
            self.fail = fail

        async def call_tool(self, name, args):
            if self.fail:
                raise anyio.ClosedResourceError()          # str() vacio: era el "error vacio" que veia el usuario
            from mcp.types import CallToolResult, TextContent
            return CallToolResult(content=[TextContent(type="text", text="ok")], isError=False)

    sessions = [Sess(True), Sess(False)]
    stops = []

    async def ensure():
        rg._child.mode = "attach"
        return sessions.pop(0)

    async def stop():
        stops.append(1)

    monkeypatch.setattr(rg._child, "ensure", ensure)
    monkeypatch.setattr(rg._child, "stop", stop)
    out = asyncio.run(rg._call_tool("rustgis_list_layers", {}))
    assert out[-1].text == "ok" and stops == [1]


def test_si_el_reintento_tambien_falla_el_error_no_es_vacio(monkeypatch):
    import asyncio

    import anyio
    import pytest

    class Dead:
        async def call_tool(self, name, args):
            raise anyio.BrokenResourceError()

    async def ensure():
        rg._child.mode = "attach"
        return Dead()

    async def stop():
        return None

    monkeypatch.setattr(rg._child, "ensure", ensure)
    monkeypatch.setattr(rg._child, "stop", stop)
    with pytest.raises(RuntimeError, match="BrokenResourceError"):
        asyncio.run(rg._call_tool("rustgis_list_layers", {}))


def test_vectorizar_sin_geometria_es_error():
    from types import SimpleNamespace
    import json

    lost = {"layers": [], "tables": ["RasterToVectorPolygons"],
            "notices": ["RasterToVectorPolygons: 12 features couldn't be converted to longitude/latitude and have no geometry"]}
    msg = rg._geometry_lost([SimpleNamespace(text="AVISO sin json"), SimpleNamespace(text=json.dumps(lost))])
    assert msg and "EPSG:4326" in msg and "12 features" in msg
    ok = {"layersAdded": ["Poligonos"], "result": {"layers": [12], "tables": []}, "notices": []}
    assert rg._geometry_lost([SimpleNamespace(text=json.dumps(ok))]) is None
