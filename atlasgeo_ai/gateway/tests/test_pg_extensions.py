# ==============================================================================
# SCRIPT_ID: gateway_pg_extensions_tests
# DESCRIPTION: Extensiones espaciales con LISTA CERRADA: estado, plan con requisitos, instalacion todo-o-nada, SQL de
#   Supabase (esquema `extensions`, excepto postgis_topology), rechazo de nombres fuera de la lista (incluida la
#   inyeccion), tool `enable_extension` (estado / plan / confirm_install), CLI y endpoints de la WebUI.
# INPUTS: {}
# OUTPUTS: {"asserts": "lista cerrada, plan, instalacion, tool, CLI, endpoints"}
# DEPENDENCIES: [pytest, asyncpg]
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pytest.importorskip("asyncpg")
import asyncpg  # noqa: E402

from atlasgeo_ai.gateway import local_tools, migrate, pg_extensions, postgis  # noqa: E402

CONNS = {
    "supa": {"host": "aws-0-us-east-1.pooler.supabase.com", "port": 5432, "user": "postgres.abc", "password": "x", "dbname": "postgres"},
    "local": {"host": "localhost", "port": 5432, "user": "postgres", "password": "", "dbname": "gis"},
}


class FakeServer:
    """Servidor con PostGIS instalado; las demas extensiones se crean con CREATE EXTENSION."""

    def __init__(self, *, offered=None, installed=None, deny=False, fail_on=None):
        self.installed = {"postgis": "3.6.2", **(installed or {})}
        self.offered = set(pg_extensions.ALLOWED) | {"postgis"} if offered is None else set(offered)
        self.deny, self.fail_on = deny, fail_on
        self.executed: list[str] = []

    async def fetch(self, sql, *a):
        if "FROM pg_extension" in sql:
            return [{"extname": n, "extversion": v} for n, v in self.installed.items()]
        if "pg_available_extensions" in sql:
            return [{"name": n} for n in self.offered]
        return []

    async def execute(self, sql, *a):
        if self.deny:
            raise asyncpg.InsufficientPrivilegeError("permission denied")
        if self.fail_on and self.fail_on in sql:
            raise asyncpg.PostgresError("boom")
        self.executed.append(sql)
        if sql.startswith("CREATE EXTENSION IF NOT EXISTS "):
            name = sql.split()[5]
            self.installed[name] = "1.0"

    def transaction(self):
        server = self

        class _T:
            async def __aenter__(s):
                s.before = dict(server.installed)
                return s

            async def __aexit__(s, et, ev, tb):
                if et is not None:                       # rollback simulado
                    server.installed = s.before
                return False
        return _T()

    async def close(self):
        pass


@pytest.fixture
def servidor(monkeypatch):
    monkeypatch.setattr(postgis, "registered_conns", lambda: CONNS)

    def install(server: FakeServer) -> FakeServer:
        async def open_target(name):
            return server
        monkeypatch.setattr(migrate, "_open_target", open_target)
        return server
    return install


def run(coro):
    return asyncio.run(coro)


def test_la_lista_cerrada_es_espacial_y_excluye_lo_peligroso():
    assert set(pg_extensions.ALLOWED) == {"postgis_raster", "postgis_topology", "postgis_sfcgal", "pgrouting", "h3", "h3_postgis"}
    for fuera in ("ogr_fdw", "postgis_tiger_geocoder", "plpython3u", "dblink", "file_fdw"):
        assert fuera not in pg_extensions.ALLOWED


@pytest.mark.parametrize("malo", ["ogr_fdw", "", "postgis; DROP TABLE x", "pgrouting CASCADE", "h3 --", "../x"])
def test_nombres_fuera_de_la_lista_se_rechazan(servidor, malo):
    s = servidor(FakeServer())
    with pytest.raises(migrate.MigrationError, match="lista permitida"):
        run(pg_extensions.install_extension("local", malo))
    assert s.executed == []


def test_estado_marca_instaladas_y_disponibles(servidor):
    servidor(FakeServer(installed={"pgrouting": "4.0.1"}, offered=["postgis", "pgrouting", "h3"]))
    st = run(pg_extensions.extension_status("local"))
    by = {e["name"]: e for e in st["extensions"]}
    assert st["postgis"] == "3.6.2" and by["pgrouting"]["installed"] and by["pgrouting"]["version"] == "4.0.1"
    assert by["h3"]["available"] and not by["h3"]["installed"] and by["h3"]["sql"] == ["CREATE EXTENSION IF NOT EXISTS h3"]
    assert not by["postgis_raster"]["available"]


def test_instala_y_es_idempotente(servidor):
    s = servidor(FakeServer())
    res = run(pg_extensions.install_extension("local", "postgis_raster"))
    assert res["version"] == "1.0" and res["ya_estaba"] is False and s.executed == ["CREATE EXTENSION IF NOT EXISTS postgis_raster"]
    again = run(pg_extensions.install_extension("local", "postgis_raster"))
    assert again["ya_estaba"] is True and again["ejecutado"] == [] and len(s.executed) == 1


def test_instala_primero_los_requisitos_que_faltan(servidor):
    s = servidor(FakeServer())
    run(pg_extensions.install_extension("local", "h3_postgis"))
    assert s.executed == ["CREATE EXTENSION IF NOT EXISTS h3", "CREATE EXTENSION IF NOT EXISTS h3_postgis"]


def test_si_falla_un_paso_no_quedan_requisitos_sueltos(servidor):
    s = servidor(FakeServer(fail_on="h3_postgis"))
    with pytest.raises(migrate.MigrationError, match="no se pudo instalar"):
        run(pg_extensions.install_extension("local", "h3_postgis"))
    assert "h3" not in s.installed


def test_supabase_usa_el_esquema_extensions_salvo_topology(servidor):
    s = servidor(FakeServer())
    run(pg_extensions.install_extension("supa", "pgrouting"))
    assert s.executed == ["CREATE SCHEMA IF NOT EXISTS extensions", "CREATE EXTENSION IF NOT EXISTS pgrouting WITH SCHEMA extensions"]
    s.executed.clear()
    run(pg_extensions.install_extension("supa", "postgis_topology"))         # crea su propio esquema `topology`
    assert s.executed == ["CREATE EXTENSION IF NOT EXISTS postgis_topology"]


def test_servidor_que_no_la_ofrece_y_sin_permiso_dan_mensaje_claro(servidor):
    servidor(FakeServer(offered=["postgis"]))
    with pytest.raises(migrate.MigrationError, match="no ofrece: pgrouting"):
        run(pg_extensions.install_extension("local", "pgrouting"))
    servidor(FakeServer(deny=True))
    with pytest.raises(migrate.MigrationError, match="no tiene permiso"):
        run(pg_extensions.install_extension("local", "h3"))


def _texto(res):
    assert res["isError"] is False, res
    return json.loads(res["content"][0]["text"])


def test_tool_sin_extension_lista_el_estado_y_no_cambia_nada(servidor):
    s = servidor(FakeServer())
    out = _texto(run(local_tools._handle_enable_extension({"conn": "local"})))
    assert {e["name"] for e in out["extensiones"]} == set(pg_extensions.ALLOWED) and s.executed == []


def test_tool_sin_confirmacion_solo_muestra_el_plan(servidor):
    s = servidor(FakeServer())
    out = _texto(run(local_tools._handle_enable_extension({"conn": "local", "extension": "pgrouting"})))
    assert out["estado"].startswith("plan") and out["sql"] == ["CREATE EXTENSION IF NOT EXISTS pgrouting"]
    assert "confirm_install=true" in out["siguiente_paso"] and s.executed == []


def test_tool_con_confirmacion_instala_y_rechaza_lo_no_permitido(servidor):
    s = servidor(FakeServer())
    out = _texto(run(local_tools._handle_enable_extension({"conn": "local", "extension": "pgrouting", "confirm_install": True})))
    assert out["version"] == "1.0" and s.executed == ["CREATE EXTENSION IF NOT EXISTS pgrouting"]
    bad = run(local_tools._handle_enable_extension({"conn": "local", "extension": "ogr_fdw", "confirm_install": True}))
    assert bad["isError"] is True and "lista permitida" in bad["content"][0]["text"]
    assert run(local_tools._handle_enable_extension({}))["isError"] is True


def test_tool_registrada_con_esquema_y_marcada_como_peligrosa():
    from atlasgeo_ai.gateway.lazy_catalog import DANGEROUS_TOOLS

    tools = {t.name: t for t, _h in local_tools.build_local_tools(None, None, None, None)}
    tool = tools["enable_extension"]
    assert "enable_extension" in DANGEROUS_TOOLS
    props = tool.inputSchema["properties"]
    assert set(props["extension"]["enum"]) == set(pg_extensions.ALLOWED)       # esquema y lista cerrada no divergen
    assert props["confirm_install"]["default"] is False and tool.inputSchema["required"] == ["conn"]


def test_cli_extensions_check_e_install(servidor, capsys):
    from atlasgeo_ai.commands import db_cmd
    from atlasgeo_ai.views.cli.parser import build_parser

    s = servidor(FakeServer(offered=["postgis", "pgrouting", "h3"]))
    p = build_parser()
    db_cmd.postgis_extensions(p.parse_args(["postgis", "extensions", "local", "--check"]))
    out = capsys.readouterr().out
    assert "pgrouting" in out and "disponible, sin instalar" in out and "no la ofrece" in out and s.executed == []
    db_cmd.postgis_extensions(p.parse_args(["postgis", "extensions", "local", "--install", "h3"]))
    assert "h3 1.0 instalada" in capsys.readouterr().out and s.executed == ["CREATE EXTENSION IF NOT EXISTS h3"]
    with pytest.raises(SystemExit, match="lista permitida"):
        db_cmd.postgis_extensions(p.parse_args(["postgis", "extensions", "local", "--install", "ogr_fdw"]))


def test_cli_extensions_checklist_instala_solo_lo_marcado_y_confirmado(servidor, monkeypatch, capsys):
    from atlasgeo_ai.commands import db_cmd
    from atlasgeo_ai.views.cli import ux
    from atlasgeo_ai.views.cli.parser import build_parser

    s = servidor(FakeServer(offered=["postgis", "pgrouting", "h3"]))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(ux, "checklist", lambda title, items: ["pgrouting"])
    monkeypatch.setattr(ux, "confirm", lambda *a, **k: False)                      # el usuario dice que no
    db_cmd.postgis_extensions(build_parser().parse_args(["postgis", "extensions", "local"]))
    assert s.executed == []
    monkeypatch.setattr(ux, "confirm", lambda *a, **k: True)
    db_cmd.postgis_extensions(build_parser().parse_args(["postgis", "extensions", "local"]))
    assert s.executed == ["CREATE EXTENSION IF NOT EXISTS pgrouting"]


def test_endpoints_webui(servidor):
    from atlasgeo_ai.views.webui.routes import supabase as route

    s = servidor(FakeServer(offered=["postgis", "h3"]))
    assert run(route.api_postgis_extensions({"conn": ""})).status_code == 400
    r = run(route.api_postgis_extensions({"conn": "local"}))
    body = json.loads(r.body)
    assert r.status_code == 200 and {e["name"] for e in body["extensions"]} == set(pg_extensions.ALLOWED)
    assert "password" not in r.body.decode()
    r = run(route.api_postgis_extension_enable({"conn": "local", "name": "ogr_fdw"}))
    assert r.status_code == 400 and s.executed == []
    r = run(route.api_postgis_extension_enable({"conn": "local", "name": "h3"}))
    assert r.status_code == 200 and json.loads(r.body)["name"] == "h3"
