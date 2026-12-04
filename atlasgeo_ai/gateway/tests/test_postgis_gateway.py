# ==============================================================================
# SCRIPT_ID: gateway_postgis_tests
# DESCRIPTION: Tests de gateway/postgis.py sin servidor: parametros de conexion (contrasenas con
#   caracteres especiales), pool por nombre con lock e invalidacion por cambio de credenciales,
#   cierre de todos los pools, limite acotado y alias "table" entre comillas.
# INPUTS: {}
# OUTPUTS: {"asserts": "pool, credenciales, limit, SQL"}
# DEPENDENCIES: [pytest, asyncpg]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pytest.importorskip("asyncpg")
from atlasgeo_ai.gateway import postgis as pgw  # noqa: E402


class FakePool:
    def __init__(self, kw):
        self.kw, self.closed, self.terminated = kw, False, False

    async def close(self):
        self.closed = True

    def terminate(self):
        self.terminated = True


@pytest.fixture()
def fake(monkeypatch):
    conns = {"c1": {"host": "h", "port": "5432", "user": "u", "password": "p@ss:w/rd#1%", "dbname": "d"}}
    creados: list[FakePool] = []

    async def create_pool(**kw):
        await asyncio.sleep(0)
        creados.append(FakePool(kw))
        return creados[-1]

    monkeypatch.setattr(pgw, "registered_conns", lambda: conns)
    monkeypatch.setattr(pgw.asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(pgw, "_POOLS", {})
    monkeypatch.setattr(pgw, "_POOL_KEYS", {})
    monkeypatch.setattr(pgw, "_LOCKS", {})
    monkeypatch.setattr(pgw, "_POOL_LOOPS", {})
    return conns, creados


def test_kwargs_en_vez_de_dsn_y_un_solo_pool_concurrente(fake):
    conns, creados = fake

    async def go():
        return await asyncio.gather(*[pgw._pool("c1") for _ in range(5)])

    pools = asyncio.run(go())
    assert len(creados) == 1 and all(p is pools[0] for p in pools)
    kw = creados[0].kw
    assert kw["password"] == "p@ss:w/rd#1%" and kw["port"] == 5432 and kw["database"] == "d" and "dsn" not in kw


def test_credenciales_nuevas_cierran_el_pool_viejo(fake):
    conns, creados = fake

    async def go():
        a = await pgw._pool("c1")
        conns["c1"] = {**conns["c1"], "password": "nueva"}
        b = await pgw._pool("c1")
        return a, b

    a, b = asyncio.run(go())
    assert a.closed and a is not b and b.kw["password"] == "nueva"


def test_otro_bucle_de_eventos_crea_su_propio_pool(fake):
    """La WebUI consulta desde hilos con su propio asyncio.run: el pool del bucle anterior (ya cerrado) no sirve."""
    conns, creados = fake
    first = asyncio.run(pgw._pool("c1"))
    second = asyncio.run(pgw._pool("c1"))
    assert first is not second and first.terminated and len(creados) == 2

    async def same_loop():
        return await pgw._pool("c1"), await pgw._pool("c1")

    a, b = asyncio.run(same_loop())
    assert a is b


def test_esquemas_del_sistema():
    assert pgw.is_system_schema("auth") and pgw.is_system_schema("pg_toast") and pgw.is_system_schema("_realtime")
    assert not pgw.is_system_schema("public") and not pgw.is_system_schema("oxapampa")


def test_close_all_pools(fake):
    conns, creados = fake
    conns["c2"] = dict(conns["c1"])

    async def go():
        await pgw._pool("c1")
        await pgw._pool("c2")
        await pgw.close_all_pools()

    asyncio.run(go())
    assert len(creados) == 2 and all(p.closed for p in creados) and not pgw._POOLS


def test_query_acota_limit_y_truncated_exacto(monkeypatch):
    seen = []

    async def fake_exec(name, q, params=(), fetch_mode="all"):
        seen.append(q)
        return [{"a": i} for i in range(4)]

    monkeypatch.setattr(pgw, "execute", fake_exec)
    res = asyncio.run(pgw.query("c1", "SELECT 1", limit=3))
    assert seen[0].endswith("LIMIT 4") and len(res["rows"]) == 3 and res["truncated"] is True
    asyncio.run(pgw.query("c1", "SELECT 1", limit=99999))
    assert seen[1].endswith(f"LIMIT {pgw.MAX_ROW_LIMIT + 1}")
    asyncio.run(pgw.query("c1", "SELECT 1", limit=-5))
    assert seen[2].endswith("LIMIT 2")


def test_list_layers_alias_table_entre_comillas(monkeypatch):
    seen = []

    async def fake_exec(name, q, params=(), fetch_mode="all"):
        seen.append(q)
        return []

    monkeypatch.setattr(pgw, "execute", fake_exec)
    asyncio.run(pgw.list_layers("c1"))
    assert 'AS "table"' in seen[0]


# ---------------------------------------------------- tanda B: seguridad SQL

from atlasgeo_ai.executor.sql_guard import SQLGuardError  # noqa: E402


def test_pool_con_timeouts_y_solo_lectura(fake):
    conns, creados = fake
    asyncio.run(pgw._pool("c1"))
    kw = creados[0].kw
    assert kw["command_timeout"] == pgw.COMMAND_TIMEOUT_S
    ss = kw["server_settings"]
    assert ss["statement_timeout"] == str(pgw.STATEMENT_TIMEOUT_MS)
    assert ss["default_transaction_read_only"] == "on"


class _Tx:
    def __init__(self, log, readonly):
        self.log, self.readonly = log, readonly

    async def __aenter__(self):
        self.log.append(("tx", self.readonly))

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, log):
        self.log = log

    def transaction(self, readonly=False, **kw):
        return _Tx(self.log, readonly)

    async def fetch(self, q, *params):
        self.log.append(("fetch", q, params))
        return [{"a": 1}]

    def cursor(self, q, *params, prefetch=50):
        self.log.append(("fetch", q, params))

        async def _gen():
            yield {"a": 1}

        return _gen()


class _Acq:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *a):
        return False


class _QPool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        return _Acq(self.conn)


def test_query_valida_con_guard_y_usa_transaccion_readonly(monkeypatch):
    log: list = []
    pool = _QPool(_Conn(log))

    async def fake_pool(name):
        return pool

    monkeypatch.setattr(pgw, "_pool", fake_pool)
    res = asyncio.run(pgw.query("c1", "select 'a;b' as v -- x\n;", limit=10_000))
    assert res["rows"] == [{"a": 1}]
    assert log[0] == ("tx", True)
    q = log[1][1]
    assert q.endswith(f"LIMIT {pgw.MAX_ROW_LIMIT + 1}") and "--" not in q
    for bad in ("SELECT 1; DROP TABLE t", "DELETE FROM t", "SELECT pg_read_file('/etc/passwd')",
                "SELECT dblink('x','y')", "SELECT * INTO t2 FROM t", "COPY t TO PROGRAM 'x'"):
        with pytest.raises(SQLGuardError):
            asyncio.run(pgw.query("c1", bad))
    assert len([e for e in log if e[0] == "fetch"]) == 1   # lo rechazado nunca llego al servidor


def test_login_rechazado_da_un_mensaje_accionable_sin_la_contrasena(fake, monkeypatch):
    conns, _ = fake

    async def rota(**kw):
        raise pgw.asyncpg.ConnectionDoesNotExistError("connection was closed in the middle of operation")

    monkeypatch.setattr(pgw.asyncpg, "create_pool", rota)
    with pytest.raises(ConnectionError) as ei:
        asyncio.run(pgw._pool("c1"))
    msg = str(ei.value)
    assert "usuario/contrasena" in msg and "h:5432/d" in msg and "WebUI" in msg
    assert conns["c1"]["password"] not in msg                        # nunca se filtra la contrasena


def test_explain_connect_error_distingue_causas():
    e = {"host": "h", "port": 5432, "dbname": "d", "user": "u"}
    assert "no existe" in pgw.explain_connect_error("c", e, pgw.asyncpg.InvalidCatalogNameError("x"))
    assert "no se alcanza" in pgw.explain_connect_error("c", e, ConnectionRefusedError())
    assert "incorrectos" in pgw.explain_connect_error("c", e, pgw.asyncpg.InvalidPasswordError("x"))
