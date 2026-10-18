# ==============================================================================
# SCRIPT_ID: gateway_postgis_requisito_tests
# DESCRIPTION: PostGIS como REQUISITO para migrar a Supabase: el plan lo senala, la ejecucion se detiene sin el (no lo
#   instala en silencio), `install_postgis=True`/comando/boton lo instalan con el SQL de Supabase (esquema
#   `extensions`), estado y comando `postgis enable`, y endpoints de la WebUI.
# INPUTS: {}
# OUTPUTS: {"asserts": "plan, requisito, SQL, CLI, endpoints"}
# DEPENDENCIES: [pytest, asyncpg, aiosqlite]
# EPSG_TARGET: n/a
# ==============================================================================

# ruff: noqa: F811  (el fixture `entorno` se reutiliza importandolo de test_migrate)

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pytest.importorskip("asyncpg")
from atlasgeo_ai.gateway import migrate, postgis  # noqa: E402
from atlasgeo_ai.gateway.tests.test_migrate import FakeTarget, entorno  # noqa: E402,F401  (fixture reutilizado)


class NoPostgis(FakeTarget):
    """Destino SIN PostGIS: `geometry` no existe hasta que se ejecuta CREATE EXTENSION."""

    def __init__(self, *, available: bool = True, deny: bool = False, **kw):
        super().__init__(**kw)
        self.installed = False
        self.available, self.deny = available, deny

    async def fetchval(self, sql, *a):
        if "pg_type" in sql:
            return "extensions" if self.installed else None
        if "pg_available_extensions" in sql:
            return 1 if self.available else None
        return await super().fetchval(sql, *a)

    async def fetchrow(self, sql, *a):
        if "pg_extension" in sql:
            return {"version": "3.4.2", "schema": "extensions"} if self.installed else None
        return None

    async def execute(self, sql, *a):
        if sql.startswith("CREATE EXTENSION"):
            if self.deny:
                import asyncpg
                raise asyncpg.InsufficientPrivilegeError("permission denied to create extension")
            self.installed = True
        return await super().execute(sql, *a)


def run(coro):
    return asyncio.run(coro)


def test_el_plan_senala_el_requisito(entorno):
    entorno(NoPostgis())
    rep = run(migrate.migrate("campo", "supabase"))
    assert rep["postgis_en_destino"] is False
    assert "PostGIS no esta instalado" in rep["requisito"] and "Primero instala PostGIS" in rep["siguiente_paso"]


def test_ejecutar_sin_postgis_se_detiene_y_no_instala_en_silencio(entorno):
    t = NoPostgis()
    entorno(t)
    with pytest.raises(migrate.MigrationError, match="PostGIS no esta instalado"):
        run(migrate.migrate("campo", "supabase", dry_run=False))
    assert t.installed is False and t.executed == []


def test_install_postgis_true_usa_el_sql_de_supabase_y_migra(entorno):
    t = NoPostgis()
    entorno(t)
    rep = run(migrate.migrate("campo", "supabase", dry_run=False, install_postgis=True))
    assert rep["ok"] is True and t.installed is True
    assert t.executed[0] == "CREATE SCHEMA IF NOT EXISTS extensions"
    assert t.executed[1] == "CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA extensions"


def test_status_e_install_son_idempotentes(entorno):
    t = NoPostgis()
    entorno(t)
    st = run(migrate.postgis_status("supabase"))
    assert st["installed"] is False and st["available"] is True and st["supabase"] is True
    assert st["sql"] == ["CREATE SCHEMA IF NOT EXISTS extensions",
                         "CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA extensions"]
    res = run(migrate.install_postgis("supabase"))
    assert res["installed"] is True and res["version"] == "3.4.2" and res["ya_estaba"] is False
    n = len(t.executed)
    again = run(migrate.install_postgis("supabase"))                 # ya instalado: no ejecuta nada mas
    assert again["ya_estaba"] is True and again["ejecutado"] == [] and len(t.executed) == n


def test_sin_permiso_da_mensaje_claro(entorno):
    entorno(NoPostgis(deny=True))
    with pytest.raises(migrate.MigrationError, match="no tiene permiso para crear extensiones"):
        run(migrate.install_postgis("supabase"))


def test_servidor_no_supabase_instala_sin_crear_el_esquema_extensions(entorno, monkeypatch):
    t = NoPostgis()
    entorno(t)
    monkeypatch.setattr(postgis, "registered_conns", lambda: {
        "pg_local": {"host": "localhost", "port": 5432, "user": "postgres", "password": "", "dbname": "gis"}})
    run(migrate.install_postgis("pg_local"))
    assert t.executed == ["CREATE EXTENSION IF NOT EXISTS postgis"]


def test_cli_postgis_enable_check_y_endpoints(entorno, capsys):
    from atlasgeo_ai.commands import db_cmd
    from atlasgeo_ai.views.cli.parser import build_parser
    from atlasgeo_ai.views.webui.routes import supabase as route

    t = NoPostgis()
    entorno(t)
    p = build_parser()
    db_cmd.postgis_enable(p.parse_args(["postgis", "enable", "supabase", "--check"]))
    assert "NO esta instalado" in capsys.readouterr().out and t.installed is False
    db_cmd.postgis_enable(p.parse_args(["postgis", "enable", "supabase"]))
    out = capsys.readouterr().out
    assert "CREATE SCHEMA IF NOT EXISTS extensions;" in out and "instalado en el esquema 'extensions'" in out
    db_cmd.postgis_enable(p.parse_args(["postgis", "enable", "supabase"]))
    assert "ya esta instalado" in capsys.readouterr().out
    # CLI migrate: bandera nueva
    assert p.parse_args(["migrate", "a", "b", "--instalar-postgis"]).instalar_postgis is True
    # endpoints
    r = run(route.api_postgis_status({"conn": ""}))
    assert r.status_code == 400
    r = run(route.api_postgis_status({"conn": "supabase"}))
    assert json.loads(r.body)["installed"] is True and "secreta" not in r.body.decode()
    t2 = NoPostgis()
    entorno(t2)
    r = run(route.api_postgis_enable({"conn": "supabase"}))
    assert r.status_code == 200 and t2.installed is True


def test_lista_de_tablas_del_origen_para_la_ui(entorno):
    from atlasgeo_ai.views.webui.routes import supabase as route

    entorno(NoPostgis())
    r = run(route.api_migrate_tables({"source": ""}))
    assert r.status_code == 400
    r = run(route.api_migrate_tables({"source": "campo"}))
    assert r.status_code == 200 and isinstance(json.loads(r.body)["tables"], list)
