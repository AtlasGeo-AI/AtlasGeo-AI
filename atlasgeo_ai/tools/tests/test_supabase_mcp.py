# ==============================================================================
# SCRIPT_ID: tools_supabase_mcp_tests
# DESCRIPTION: Tests del puente "Supabase a traves de AtlasGeo" con un servidor MCP HTTP falso (streamable-http local):
#   alcance fijado por AtlasGeo (proyecto, read_only), lista blanca de tools con prefijo, token en cabecera y nunca
#   en resultados, escritura solo con permiso, topes de tamano, registro del backend (opt-in), config sin secretos,
#   CLI y endpoints.
# INPUTS: {}
# OUTPUTS: {"asserts": "alcance, filtrado, secretos"}
# DEPENDENCIES: [pytest, mcp, uvicorn]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pytest.importorskip("mcp")
uvicorn = pytest.importorskip("uvicorn")
from mcp.server.fastmcp import FastMCP  # noqa: E402

from atlasgeo_ai.tools import supabase_mcp as sm  # noqa: E402

TOKEN = "sbp_0123456789abcdefghijTOKENSECRETO"
REF = "abcdefghijklmnopqrst"


class _Spy:
    """ASGI minimo: registra cabecera Authorization y query de cada peticion al MCP falso."""

    def __init__(self, app, seen):
        self.app, self.seen = app, seen

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            h = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            self.seen.append({"auth": h.get("authorization", ""), "query": parse_qs(scope["query_string"].decode())})
        await self.app(scope, receive, send)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def upstream():
    port = _free_port()
    seen: list[dict] = []
    fake = FastMCP("fake-supabase", host="127.0.0.1", port=port)

    for name in ("list_tables", "execute_sql", "search_docs", "apply_migration", "create_project", "brand_new_tool"):
        def make(n):
            def tool(query: str = "") -> str:
                if n == "execute_sql" and query == "eco":
                    return f"el token es {TOKEN} y {'x' * 100}"
                if n == "execute_sql" and query == "grande":
                    return "y" * (sm.RESULT_CAP_CHARS + 5000)
                return f"{n}:{query}"
            tool.__name__ = n
            return tool
        fake.tool(name=name, description=f"upstream {name}")(make(name))

    config = uvicorn.Config(_Spy(fake.streamable_http_app(), seen), host="127.0.0.1", port=port, log_level="error")
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    deadline = time.time() + 10
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started
    yield f"http://127.0.0.1:{port}/mcp", seen
    srv.should_exit = True
    t.join(timeout=5)


@pytest.fixture(autouse=True)
def _sin_validacion_de_host(monkeypatch):
    """El upstream falso es http://127.0.0.1: en produccion Settings.validate exige https de Supabase."""
    monkeypatch.setattr(sm.Settings, "validate", lambda self: self)
    sm._cache.clear()


def _settings(base, **kw):
    return sm.Settings(token=TOKEN, project_ref=REF, base_url=base, **kw)


def test_validacion_exige_https_de_supabase_y_proyecto(monkeypatch):
    monkeypatch.undo()                                   # quita el autouse: aqui se prueba la validacion real
    ok = sm.Settings(token=TOKEN, project_ref=REF)
    assert ok.validate() is ok
    for bad in (
        sm.Settings(token="", project_ref=REF),
        sm.Settings(token=TOKEN, project_ref="corto"),
        sm.Settings(token=TOKEN, project_ref=REF, base_url="http://mcp.supabase.com/mcp"),
        sm.Settings(token=TOKEN, project_ref=REF, base_url="https://evil.example.com/mcp"),
        sm.Settings(token=TOKEN, project_ref=REF, base_url="https://mcp.supabase.com.evil.io/mcp"),
        sm.Settings(token=TOKEN, project_ref=REF, features=("database", "inventado")),
    ):
        with pytest.raises(sm.SupabaseMcpError):
            bad.validate()


def test_url_la_construye_atlasgeo_con_alcance_fijo():
    u = sm.build_url(sm.Settings(token="t", project_ref=REF))
    q = parse_qs(u.split("?", 1)[1])
    assert q["project_ref"] == [REF] and q["read_only"] == ["true"]
    assert q["features"] == ["database,docs,debugging,development"]
    w = parse_qs(sm.build_url(sm.Settings(token="t", project_ref=REF, allow_write=True)).split("?", 1)[1])
    assert w["read_only"] == ["false"]


def test_lectura_solo_expone_la_lista_blanca_con_prefijo_y_pasa_el_token(upstream):
    url, seen = upstream
    tools = asyncio.run(sm.list_tools(_settings(url)))
    names = sorted(t.name for t in tools)
    assert names == ["supabase_execute_sql", "supabase_list_tables", "supabase_search_docs"]
    assert all("solo lectura" in t.description for t in tools)
    assert seen and all(r["auth"] == f"Bearer {TOKEN}" for r in seen)
    assert seen[0]["query"]["read_only"] == ["true"] and seen[0]["query"]["project_ref"] == [REF]


def test_escritura_solo_con_permiso_y_nunca_cuenta_ni_proyectos(upstream):
    url, seen = upstream
    names = sorted(t.name for t in asyncio.run(sm.list_tools(_settings(url, allow_write=True))))
    assert "supabase_apply_migration" in names
    assert "supabase_create_project" not in names and "supabase_brand_new_tool" not in names
    assert seen[0]["query"]["read_only"] == ["false"]
    with pytest.raises(sm.SupabaseMcpError, match="escritura esta desactivada"):
        asyncio.run(sm.call_tool(_settings(url), "supabase_apply_migration", {}))
    with pytest.raises(sm.SupabaseMcpError, match="no disponible"):
        asyncio.run(sm.call_tool(_settings(url, allow_write=True), "supabase_create_project", {}))
    with pytest.raises(sm.SupabaseMcpError, match="no disponible"):
        asyncio.run(sm.call_tool(_settings(url), "list_tables", {}))        # sin prefijo no existe


def test_llamada_reenvia_recorta_y_redacta_el_token(upstream):
    url, _seen = upstream
    s = _settings(url)
    out = asyncio.run(sm.call_tool(s, "supabase_list_tables", {"query": "x"}))
    assert out[0].text == "list_tables:x"
    eco = asyncio.run(sm.call_tool(s, "supabase_execute_sql", {"query": "eco"}))[0].text
    assert TOKEN not in eco and "***" in eco
    big = asyncio.run(sm.call_tool(s, "supabase_execute_sql", {"query": "grande"}))[0].text
    assert len(big) < sm.RESULT_CAP_CHARS + 400 and "recortado por AtlasGeo" in big


def test_servidor_caido_da_error_claro_sin_token():
    s = sm.Settings(token=TOKEN, project_ref=REF, base_url=f"http://127.0.0.1:{_free_port()}/mcp")
    with pytest.raises(sm.SupabaseMcpError) as ei:
        asyncio.run(sm.list_tools(s, use_cache=False))
    assert "no se pudo conectar" in str(ei.value) and TOKEN not in str(ei.value)


def test_puente_stdio_lista_status_y_herramientas(upstream, monkeypatch):
    url, _ = upstream
    from atlasgeo_ai.builtin_mcps.supabase_remote import server as bridge

    monkeypatch.setenv("SUPABASE_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("SUPABASE_PROJECT_REF", REF)
    monkeypatch.setenv("SUPABASE_MCP_URL", url)
    tools = asyncio.run(bridge._list_tools())
    assert [t.name for t in tools][0] == "supabase_status" and len(tools) == 4
    st = json.loads(asyncio.run(bridge._call_tool("supabase_status", {}))[0].text)
    assert st["proyecto"] == REF and st["modo"] == "solo lectura" and st["herramientas"] == 3
    assert TOKEN not in json.dumps(st)


# ------------------------------------------------------------------ config, registro, CLI y endpoints

@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import config_store

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "atlasgeo_config.json")
    for k in ("SUPABASE_ACCESS_TOKEN", "SUPABASE_PROJECT_REF"):
        monkeypatch.delenv(k, raising=False)
    return config_store.AtlasConfig()


def test_config_no_expone_el_token_y_el_registro_es_opt_in(cfg, monkeypatch):
    from atlasgeo_ai.gateway import config as gw_config

    assert "supabase" not in {s.name for s in gw_config.get_server_registry()}        # sin configurar: no existe
    cfg.set_supabase_mcp(token=TOKEN, project_ref=REF, allow_write=False)
    pub = cfg.get_supabase_mcp_public()
    assert pub["ready"] and pub["token_set"] and TOKEN not in json.dumps(pub)
    assert cfg.load()["supabase_mcp"]["token"] == TOKEN                                  # guardado (cifrado en disco)
    spec = next(s for s in gw_config.get_server_registry() if s.name == "supabase")
    assert spec.env["SUPABASE_ACCESS_TOKEN"] == TOKEN and spec.env["SUPABASE_ALLOW_WRITE"] == "0"
    assert spec.env["SUPABASE_PROJECT_REF"] == REF
    cfg.set_supabase_mcp(project_ref=REF, allow_write=True)                              # token=None conserva el guardado
    assert cfg.get_supabase_mcp()["token"] == TOKEN and cfg.get_supabase_mcp()["allow_write"] is True
    assert cfg.clear_supabase_mcp() is True
    assert "supabase" not in {s.name for s in gw_config.get_server_registry()}


def test_token_env_no_guarda_el_secreto(cfg, monkeypatch):
    monkeypatch.setenv("MI_SB_TOKEN", TOKEN)
    cfg.set_supabase_mcp(token_env="MI_SB_TOKEN", project_ref=REF)
    assert cfg.get_supabase_mcp()["token"] == TOKEN
    assert TOKEN not in cfg.path.read_text(encoding="utf-8")


def test_cli_connect_status_disconnect(cfg, monkeypatch, capsys):
    from atlasgeo_ai.commands import supabase_cmd
    from atlasgeo_ai.views.cli import handlers
    from atlasgeo_ai.views.cli.parser import build_parser

    monkeypatch.setattr(handlers, "_request_reload", lambda timeout=180.0: None)
    monkeypatch.setenv("MI_SB_TOKEN", TOKEN)
    p = build_parser()
    with pytest.raises(SystemExit):
        supabase_cmd.cmd_connect(p.parse_args(["supabase", "connect", "--project-ref", "corto", "--token-env", "MI_SB_TOKEN"]))
    with pytest.raises(SystemExit):
        supabase_cmd.cmd_connect(p.parse_args(
            ["supabase", "connect", "--project-ref", REF, "--token-env", "MI_SB_TOKEN", "--features", "inventado"]))
    supabase_cmd.cmd_connect(p.parse_args(["supabase", "connect", "--project-ref", REF, "--token-env", "MI_SB_TOKEN"]))
    out = capsys.readouterr().out
    assert REF in out and "solo lectura" in out and TOKEN not in out
    supabase_cmd.cmd_status(None)
    assert "listo         : si" in capsys.readouterr().out
    supabase_cmd.cmd_disconnect(None)
    assert not cfg.get_supabase_mcp_public()["ready"]


def test_endpoints_validan_y_no_devuelven_el_token(cfg, monkeypatch):
    from atlasgeo_ai.views.webui.routes import supabase as route

    monkeypatch.setattr(route, "_reload_daemon_quiet", lambda: False)
    r = asyncio.run(route.api_supabase_mcp_save({"project_ref": "corto", "token": TOKEN}))
    assert r.status_code == 400
    r = asyncio.run(route.api_supabase_mcp_save({"project_ref": REF}))                    # sin token previo
    assert r.status_code == 400
    r = asyncio.run(route.api_supabase_mcp_save({"project_ref": REF, "token": TOKEN, "features": "database,otro"}))
    assert r.status_code == 400
    r = asyncio.run(route.api_supabase_mcp_save({"project_ref": REF, "token": TOKEN, "allow_write": False}))
    body = json.loads(r.body)
    assert r.status_code == 200 and body["ready"] and TOKEN not in r.body.decode()
    r = asyncio.run(route.api_supabase_mcp())
    assert TOKEN not in r.body.decode() and json.loads(r.body)["token_set"] is True
    r = asyncio.run(route.api_supabase_mcp_save({"project_ref": REF, "allow_write": True}))   # conserva token
    assert r.status_code == 200 and json.loads(r.body)["allow_write"] is True
    r = asyncio.run(route.api_supabase_mcp_clear())
    assert json.loads(r.body)["cleared"] is True


def test_explain_error_baja_al_401_dentro_del_exception_group_y_no_filtra_el_token():
    import httpx

    resp = httpx.Response(401, request=httpx.Request("POST", "https://mcp.supabase.com/mcp"))
    inner = httpx.HTTPStatusError("401 Unauthorized", request=resp.request, response=resp)
    grupo = ExceptionGroup("unhandled errors in a TaskGroup", [inner])
    msg = sm.explain_error(grupo, "sbp_secreto123456")
    assert "401" in msg and "sbp_" in msg and "WebUI" in msg
    assert "TaskGroup" not in msg and "secreto123456" not in msg
    assert "403" in sm.explain_error(ExceptionGroup("g", [httpx.HTTPStatusError(
        "x", request=resp.request, response=httpx.Response(403, request=resp.request))]))
    assert "TimeoutError" in sm.explain_error(ExceptionGroup("g", [TimeoutError("lento")]))
