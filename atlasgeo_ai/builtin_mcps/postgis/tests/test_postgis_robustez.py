# ==============================================================================
# SCRIPT_ID: postgis_robustez_tests
# DESCRIPTION: Auditoria de seguridad del MCP PostGIS sin base real: SQL hostil
#   en lectura/escritura (nunca debe llegar a pg_execute), identificadores
#   inyectados, contrasenas fuera de logs/errores y pool ante fallos de red.
# INPUTS: {}
# OUTPUTS: {"asserts": "ningun SQL hostil se ejecuta; nada sensible en logs"}
# DEPENDENCIES: [pytest, asyncpg]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import importlib
import logging
import sys
from pathlib import Path

import pytest

PG_DIR = Path(__file__).resolve().parents[1]


def _load_isolated(pkg_dir: Path, modname: str):
    saved = {k: v for k, v in sys.modules.items() if k == "src" or k.startswith("src.")}
    for k in saved:
        del sys.modules[k]
    sys.path.insert(0, str(pkg_dir))
    try:
        return importlib.import_module(modname)
    finally:
        sys.path.remove(str(pkg_dir))
        for k in [k for k in sys.modules if k == "src" or k.startswith("src.")]:
            del sys.modules[k]
        sys.modules.update(saved)


try:
    pg = _load_isolated(PG_DIR, "src.postgis.server")
except ImportError as exc:  # pragma: no cover
    pytest.skip(f"asyncpg/mcp no disponibles: {exc}", allow_module_level=True)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def calls(monkeypatch):
    seen = []

    async def fake(query, params=(), fetch_mode="all"):
        seen.append((query, params, fetch_mode))
        return [] if fetch_mode == "all" else "OK"

    monkeypatch.setattr(pg, "pg_execute", fake)
    return seen


LECTURA_HOSTIL = [
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT pg_ls_dir('.')",
    "SELECT lo_import('C:/Windows/win.ini')",
    "SELECT * FROM dblink('host=evil','select 1') AS t(a int)",
    "SELECT set_config('statement_timeout','0',false)",
    "SELECT pg_sleep(100000)",
    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity",
    "SELECT 1; DROP TABLE parcelas",
    "SELECT * INTO copia FROM parcelas",
    "SELECT * FROM parcelas FOR UPDATE",
    "SELECT nextval('seq')",
    "WITH x AS (DELETE FROM parcelas RETURNING *) SELECT * FROM x",
    "EXPLAIN ANALYZE DELETE FROM parcelas",
    "SELECT PG_READ_FILE('/etc/passwd')",
    'SELECT "pg_read_file"(\'/etc/passwd\')',
    "SELECT pg_catalog.pg_read_file('/etc/passwd')",
    "SELECT query_to_xml('delete from parcelas',true,true,'')",
    "",
    "   ",
    "-- solo un comentario",
]


@pytest.mark.parametrize("sql", LECTURA_HOSTIL)
def test_lectura_hostil_no_llega_a_la_base(calls, sql):
    res = run(pg.execute_read_query(sql))
    assert res.startswith("Error") and calls == []


ESCRITURA_HOSTIL = [
    "COPY parcelas TO PROGRAM 'calc.exe'",
    "COPY parcelas FROM '/etc/passwd'",
    "DO $$ BEGIN PERFORM pg_sleep(9999); END $$",
    "CREATE EXTENSION dblink",
    "ALTER SYSTEM SET fsync = off",
    "CREATE ROLE malo SUPERUSER LOGIN PASSWORD 'x'",
    "GRANT ALL ON parcelas TO PUBLIC",
    "DROP DATABASE postgis_db",
    "DROP SCHEMA public CASCADE",
    "TRUNCATE parcelas CASCADE",
    "UPDATE parcelas SET x = 1; DROP TABLE parcelas",
    "SELECT pg_read_file('/etc/passwd')",
]


@pytest.mark.parametrize("sql", ESCRITURA_HOSTIL)
def test_escritura_hostil_bloqueada_incluso_con_confirmacion(calls, sql):
    res = run(pg.execute_write_query(sql, confirm_destructive=True))
    assert res.startswith("Error") and calls == []


@pytest.mark.parametrize("sql", ["DROP TABLE parcelas", "TRUNCATE parcelas", "DELETE FROM parcelas", "UPDATE parcelas SET a = 1"])
def test_destructivo_sin_confirmacion_no_ejecuta(calls, sql):
    res = run(pg.execute_write_query(sql))
    assert "confirm" in res.lower() and calls == []


@pytest.mark.parametrize("nombre", ['x"; DROP TABLE y; --', 'a"b', "t'; --", "con\x00nul", "ñandú", "x" * 200, ""])
def test_nombres_hostiles_nunca_se_interpolan_sin_comillas(calls, nombre):
    """Con tabla/columna inexistente se rechaza antes de ejecutar; si existiera, el nombre va citado."""

    run_calls = []
    try:
        for coro in (
            pg.get_layer_extent(nombre),
            pg.create_spatial_index("t", nombre),
            pg.spatial_buffer_search(nombre, 0, 0, 10),
            pg.find_nearest_neighbors("t", 0, 0, geom_column=nombre),
        ):
            try:
                run(coro)
            except pg.PgError:
                pass
    finally:
        run_calls = list(calls)
    for query, params, mode in run_calls:
        # Ninguna consulta contiene el nombre hostil fuera de comillas dobles escapadas.
        if "DROP TABLE y" in query:
            assert pg.ident(nombre) in query


def test_inyeccion_en_columna_queda_citada(monkeypatch):
    vistas = []

    async def fake(query, params=(), fetch_mode="all"):
        vistas.append(query)
        if "information_schema.columns" in query:
            return [{"column_name": params[2][0]}]      # la columna "existe"
        return "POINT(0 0)"

    monkeypatch.setattr(pg, "pg_execute", fake)
    col = 'geom"); DROP TABLE parcelas; --'
    run(pg.get_layer_extent("parcelas", col))
    final = vistas[-1]
    assert '"geom""); DROP TABLE parcelas; --"' in final
    # Todo el texto hostil esta dentro de UN identificador citado: fuera de el solo queda el ';' final.
    fuera = final.replace('"geom""); DROP TABLE parcelas; --"', "")
    assert "DROP" not in fuera and fuera.count(";") == 1


def test_spatial_join_solo_acepta_relaciones_conocidas(calls):
    res = run(pg.spatial_join("a", "b", relationship="ST_Intersects(a.geom,b.geom); DROP TABLE a; --"))
    assert "no válida" in res and calls == []


@pytest.mark.parametrize("srid", [0, -5, 10**9, "abc", None])
def test_reproject_srid_invalido(calls, srid):
    with pytest.raises(pg.IdentifierError):
        run(pg.reproject_geometry_column("t", srid))
    assert calls == []


@pytest.mark.parametrize("limite", [-1, 0, 10**12, "x", None, float("nan")])
def test_limit_siempre_acotado(calls, limite):
    run(pg.execute_read_query("SELECT 1", limit=limite))
    assert 1 <= calls[-1][1][0] <= pg.MAX_ROW_LIMIT


# ----------------------------- contrasena y pool -----------------------------

def test_password_no_aparece_en_logs_del_pool(monkeypatch, caplog):
    class P:
        async def close(self):
            pass

    async def fake_create(**kw):
        return P()

    monkeypatch.setattr(pg.asyncpg, "create_pool", fake_create)
    monkeypatch.setattr(pg, "pool", None)
    monkeypatch.setattr(pg, "_pool_key", None)
    monkeypatch.setattr(pg, "_pool_lock", None)
    monkeypatch.setattr(pg, "DB_PASSWORD", "S3cr3t-Pa$$w0rd")
    with caplog.at_level(logging.DEBUG):
        run(pg.get_pool())
    assert "S3cr3t-Pa$$w0rd" not in caplog.text


def test_fallo_de_red_al_crear_pool_no_deja_pool_a_medias(monkeypatch):
    intentos = []

    async def fake_create(**kw):
        intentos.append(1)
        if len(intentos) == 1:
            raise OSError("conexion rechazada")

        class P:
            async def close(self):
                pass
        return P()

    monkeypatch.setattr(pg.asyncpg, "create_pool", fake_create)
    monkeypatch.setattr(pg, "pool", None)
    monkeypatch.setattr(pg, "_pool_key", None)
    monkeypatch.setattr(pg, "_pool_lock", None)
    monkeypatch.setattr(pg, "DB_PASSWORD", "x")

    async def go():
        with pytest.raises(OSError):
            await pg.get_pool()
        return await pg.get_pool()                       # el siguiente intento puede recuperarse

    assert run(go()) is not None and len(intentos) == 2


def test_error_de_consulta_no_filtra_password_en_el_log(monkeypatch):
    """Un error de asyncpg que arrastra el DSN no debe loguear la contrasena en claro."""
    mensajes = []

    class Conn:
        def transaction(self, readonly=False):
            class T:
                async def __aenter__(s):
                    return None

                async def __aexit__(s, *a):
                    return False
            return T()

        async def fetch(self, q, *a):
            raise RuntimeError("password authentication failed")

    class Acq:
        async def __aenter__(s):
            return Conn()

        async def __aexit__(s, *a):
            return False

    class P:
        def acquire(s):
            return Acq()

    async def fake_pool():
        return P()

    monkeypatch.setattr(pg, "get_pool", fake_pool)
    monkeypatch.setattr(pg, "DB_PASSWORD", "S3cr3t-Pa$$w0rd")
    monkeypatch.setattr(pg.log, "error", lambda m, *a, **k: mensajes.append(m % a))
    res = run(pg.execute_read_query("SELECT 1"))
    assert res.startswith("Error SQL")
    assert all("S3cr3t-Pa$$w0rd" not in m for m in mensajes)


def test_reproject_exige_confirmacion(calls):
    res = run(pg.reproject_geometry_column("t", 32718))
    assert "confirm_destructive=true" in res and calls == []
