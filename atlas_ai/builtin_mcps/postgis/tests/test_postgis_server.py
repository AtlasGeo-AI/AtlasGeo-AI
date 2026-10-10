# ==============================================================================
# SCRIPT_ID: postgis_mcp_tests
# DESCRIPTION: Tests del MCP PostGIS sin base de datos real: se sustituye
#   `pg_execute` y se comprueba el filtrado de lectura/escritura y la
#   confirmacion de operaciones destructivas.
# INPUTS: {}
# OUTPUTS: {"asserts": "guards y forma de las consultas"}
# DEPENDENCIES: [pytest, asyncpg]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from pathlib import Path

import pytest

PG_DIR = Path(__file__).resolve().parents[1]          # .../builtin_mcps/postgis
def _load_isolated(pkg_dir: Path, modname: str):
    """Importa un MCP cuyo paquete interno se llama `src` sin pisar el `src` de otro MCP."""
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
        return [{"id": 1, "geom": "POINT(0 0)"}] if fetch_mode == "all" else "OK"

    monkeypatch.setattr(pg, "pg_execute", fake)
    return seen


def test_lectura_rechaza_escritura(calls):
    out = run(pg.execute_read_query("DELETE FROM t"))
    assert out.startswith("Error") and not calls


def test_lectura_envuelve_con_limit_parametrizado(calls):
    out = run(pg.execute_read_query("select id from t", limit=5))
    assert json.loads(out) == [{"id": 1, "geom": "POINT(0 0)"}]
    q, params, mode = calls[0]
    assert q.startswith("SELECT * FROM (") and q.endswith("LIMIT $1") and params == (5,) and mode == "all"


def test_escritura_rechaza_select(calls):
    assert run(pg.execute_write_query("SELECT 1")).startswith("Error") and not calls


@pytest.mark.parametrize("sql", [
    "DROP DATABASE catastro", "drop  schema public cascade", "ALTER SYSTEM SET work_mem='1GB'",
    "TRUNCATE a, b CASCADE", "DROP EXTENSION postgis",
])
def test_destructivo_exige_confirmacion(calls, sql):
    out = run(pg.execute_write_query(sql))
    assert out.startswith("Error") and "confirm_destructive" in out and not calls
    ok = run(pg.execute_write_query(sql, confirm_destructive=True))
    assert "Resultado" in ok and len(calls) == 1


def test_escritura_normal_y_comentarios_no_son_falsos_positivos(calls):
    assert "Resultado" in run(pg.execute_write_query("-- limpiar luego: DROP DATABASE x\nCREATE TABLE a(id int)"))
    assert "Resultado" in run(pg.execute_write_query("DROP TABLE tmp_resultados"))
    assert pg.destructive_operation("/* DROP SCHEMA x */ UPDATE t SET a=1") is None


def test_list_tables_devuelve_nombres(monkeypatch):
    async def fake(query, params=(), fetch_mode="all"):
        return [{"table_name": "parcelas"}, {"table_name": "lotes"}]

    monkeypatch.setattr(pg, "pg_execute", fake)
    assert run(pg.list_tables("public")) == ["parcelas", "lotes"]
