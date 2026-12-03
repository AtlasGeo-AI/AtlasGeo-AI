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
    "DROP TABLE catastro", "TRUNCATE a, b", "DELETE FROM parcelas", "UPDATE parcelas SET a = 1",
])
def test_destructivo_exige_confirmacion(calls, sql):
    out = run(pg.execute_write_query(sql))
    assert out.startswith("Error") and "confirm_destructive" in out and not calls
    ok = run(pg.execute_write_query(sql, confirm_destructive=True))
    assert "Resultado" in ok and len(calls) == 1


@pytest.mark.parametrize("sql", [
    "DROP DATABASE catastro", "drop  schema public cascade", "ALTER SYSTEM SET work_mem='1GB'",
    "TRUNCATE a, b CASCADE", "DROP EXTENSION postgis", "COPY t TO PROGRAM 'id'", "DO $$ BEGIN END $$",
    "CREATE EXTENSION dblink", "ALTER ROLE postgres PASSWORD 'x'", "GRANT ALL ON t TO u",
    "DELETE FROM t WHERE id = 1; DROP TABLE t",
])
def test_bloqueado_incluso_con_confirmacion(calls, sql):
    out = run(pg.execute_write_query(sql, confirm_destructive=True))
    assert out.startswith("Error") and not calls


def test_escritura_normal_y_comentarios_no_son_falsos_positivos(calls):
    assert "Resultado" in run(pg.execute_write_query("-- limpiar luego: DROP DATABASE x\nCREATE TABLE a(id int)"))
    assert "Resultado" in run(pg.execute_write_query("DROP TABLE tmp_resultados", confirm_destructive=True))
    assert "Resultado" in run(pg.execute_write_query("UPDATE t SET a = 'DROP TABLE x;' WHERE id = 1"))
    # el SQL que llega al motor va normalizado (sin comentarios ni ';' final)
    assert calls[0][0] == "CREATE TABLE a(id int)" or "--" not in calls[0][0]


@pytest.mark.parametrize("sql", [
    "SELECT 1; DROP TABLE t",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT dblink('host=x', 'select 1')",
    "SELECT lo_import('/etc/passwd')",
    "SELECT set_config('x', 'y', false)",
    "SELECT * INTO nueva FROM t",
    "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
    "SELECT pg_sleep(60)",
    "/* x */ delete from t",
])
def test_lectura_rechaza_construcciones_peligrosas(calls, sql):
    assert run(pg.execute_read_query(sql)).startswith("Error") and not calls


def test_lectura_permite_literales_con_palabras_peligrosas(calls):
    out = run(pg.execute_read_query("SELECT 'drop table x; --' AS v -- fin\n;"))
    assert json.loads(out)
    # el literal se conserva intacto; el comentario "-- fin" y el ';' final se eliminan
    assert "'drop table x; --'" in calls[0][0] and "fin" not in calls[0][0] and ";" not in calls[0][0].replace(
        "x; --", ""
    )


def test_list_tables_devuelve_nombres(monkeypatch):
    async def fake(query, params=(), fetch_mode="all"):
        return [{"table_name": "parcelas"}, {"table_name": "lotes"}]

    monkeypatch.setattr(pg, "pg_execute", fake)
    assert run(pg.list_tables("public")) == ["parcelas", "lotes"]


# ----------------------------- tanda A: errores SQL no son resultados -----------------------------

def _failing(monkeypatch):
    async def fake(query, params=(), fetch_mode="all"):
        raise pg.PgError('relation "x" does not exist')

    monkeypatch.setattr(pg, "pg_execute", fake)


def test_error_sql_se_propaga_en_herramientas_de_esquema(monkeypatch):
    _failing(monkeypatch)
    for coro in (pg.list_tables("public"), pg.list_spatial_layers("public"), pg.get_table_schema("x")):
        with pytest.raises(pg.PgError):
            run(coro)                                       # antes devolvian [] como si no hubiera tablas


def test_validate_and_fix_no_dice_exito_si_falla(monkeypatch):
    _failing(monkeypatch)
    with pytest.raises(pg.PgError):
        run(pg.validate_and_fix_geometries("x"))


def test_lectura_y_escritura_devuelven_error_explicito(monkeypatch):
    _failing(monkeypatch)
    assert run(pg.execute_read_query("SELECT 1")).startswith("Error SQL")
    out = run(pg.execute_write_query("UPDATE t SET a = 1 WHERE id = 2"))
    assert out.startswith("Error SQL") and "Resultado de ejecución" not in out


def test_alias_table_va_entre_comillas_y_limit_se_acota(calls):
    run(pg.list_spatial_layers("public"))
    assert 'AS "table"' in calls[0][0]
    run(pg.execute_read_query("select 1", limit=100000))
    assert calls[-1][1] == (pg.MAX_ROW_LIMIT,)
    run(pg.execute_read_query("select 1", limit=0))
    assert calls[-1][1] == (1,)


def test_pool_se_recrea_si_cambian_credenciales(monkeypatch):
    creados = []

    class FakePool:
        def __init__(self, kw):
            self.kw, self.closed = kw, False

        async def close(self):
            self.closed = True

    async def fake_create(**kw):
        creados.append(FakePool(kw))
        return creados[-1]

    monkeypatch.setattr(pg.asyncpg, "create_pool", fake_create)
    monkeypatch.setattr(pg, "pool", None)
    monkeypatch.setattr(pg, "_pool_key", None)
    monkeypatch.setattr(pg, "_pool_lock", None)
    monkeypatch.setattr(pg, "DB_PASSWORD", "p@ss:w/rd#1%")

    async def go():
        a = await pg.get_pool()
        assert await pg.get_pool() is a                         # cacheado
        monkeypatch.setattr(pg, "DB_PASSWORD", "otra")
        b = await pg.get_pool()
        return a, b

    a, b = run(go())
    assert a is not b and a.closed and b.kw["password"] == "otra"
    assert creados[0].kw["password"] == "p@ss:w/rd#1%" and isinstance(creados[0].kw["port"], int)


# ----------------------------- tanda B: identificadores, logs, config -----------------------------

def test_ident_cita_y_escapa():
    assert pg.ident("parcelas") == '"parcelas"'
    assert pg.ident('a"b') == '"a""b"'
    assert pg.ident("Red Vial") == '"Red Vial"'
    for bad in ("", None, "x\x00y", "a" * 64):
        with pytest.raises(pg.IdentifierError):
            pg.ident(bad)


@pytest.fixture()
def esquema(monkeypatch):
    """pg_execute falso: information_schema devuelve la columna pedida; el resto se registra."""
    seen = []

    async def fake(query, params=(), fetch_mode="all"):
        seen.append((query, params, fetch_mode))
        if "information_schema.columns" in query and "ANY($3" in query:
            return [{"column_name": c} for c in params[2] if c != "no_existe"]
        if fetch_mode == "val" and "FROM geometry_columns" in query:
            return 4326
        if fetch_mode == "val" and "FROM spatial_ref_sys" in query:
            return 'GEOGCS["WGS 84"]'
        return [] if fetch_mode == "all" else "OK"

    monkeypatch.setattr(pg, "pg_execute", fake)
    return seen


def test_identificadores_inyectados_quedan_citados(esquema):
    run(pg.get_layer_extent('t"; DROP TABLE x; --', 'g"eom', 'pub"lic'))
    q = esquema[-1][0]
    assert '"pub""lic"."t""; DROP TABLE x; --"' in q and 'ST_Extent("g""eom")' in q
    run(pg.create_standard_index("Red Vial", "c1"))
    assert 'ON "public"."Red Vial" ("c1")' in esquema[-1][0] and '"idx_Red Vial_c1"' in esquema[-1][0]
    run(pg.create_spatial_index("t", "geom"))
    assert 'USING GIST ("geom")' in esquema[-1][0]


def test_columna_inexistente_se_rechaza_sin_ejecutar_sql(esquema):
    with pytest.raises(pg.IdentifierError):
        run(pg.get_layer_extent("t", "no_existe"))
    assert all("ST_Extent" not in q for q, _, _ in esquema)


def test_geojson_usa_parametros_para_el_literal(esquema):
    run(pg.get_geojson_layer("t", "geom", limit=10))
    q, params, mode = esquema[-1]
    assert "- $2::text" in q and "'geom'" not in q and params == (10, "geom") and mode == "val"


def test_buffer_search_acota_filas(esquema):
    run(pg.spatial_buffer_search("t", -77.0, -12.0, 100.0, limit=10 ** 6))
    q, params, _ = esquema[-1]
    assert "LIMIT $4" in q and params[-1] == pg.MAX_ROW_LIMIT


def test_reproject_valida_srid(esquema):
    with pytest.raises(pg.IdentifierError):
        run(pg.reproject_geometry_column("t", "4326; DROP TABLE t"))
    run(pg.reproject_geometry_column("t", 32718, confirm_destructive=True))
    assert "geometry(Geometry, 32718)" in esquema[-1][0]


def test_redact_sql_no_loguea_literales_y_trunca():
    out = pg.redact_sql("SELECT * FROM t WHERE dni = '12345678' AND n = E'a''b' AND x = $$secreto$$ " + "x" * 400)
    assert "12345678" not in out and "secreto" not in out and "a''b" not in out and "'?'" in out
    assert len(out) <= 203


def test_error_sql_se_loguea_sin_literales(monkeypatch):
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
            raise RuntimeError("boom")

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
    monkeypatch.setattr(pg.log, "error", lambda m, *a, **k: mensajes.append(m % a))
    with pytest.raises(pg.PgError):
        run(pg.pg_execute("SELECT * FROM t WHERE dni = '99999999'", (), "all"))
    assert mensajes and "99999999" not in mensajes[0] and "'?'" in mensajes[0]


def test_sin_password_error_claro(monkeypatch):
    monkeypatch.setattr(pg, "DB_PASSWORD", None)
    monkeypatch.setattr(pg, "pool", None)
    monkeypatch.setattr(pg, "_pool_key", None)
    monkeypatch.setattr(pg, "_pool_lock", None)
    with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD"):
        run(pg.get_pool())


def test_pool_con_timeouts(monkeypatch):
    creados = []

    async def fake_create(**kw):
        creados.append(kw)

        class P:
            async def close(self):
                pass
        return P()

    monkeypatch.setattr(pg.asyncpg, "create_pool", fake_create)
    monkeypatch.setattr(pg, "pool", None)
    monkeypatch.setattr(pg, "_pool_key", None)
    monkeypatch.setattr(pg, "_pool_lock", None)
    monkeypatch.setattr(pg, "DB_PASSWORD", "s3cret")
    run(pg.get_pool())
    kw = creados[0]
    assert kw["command_timeout"] > 0 and int(kw["server_settings"]["statement_timeout"]) > 0


# ----------------------------------------------------------- tools espaciales sin CRS fijo

SRTEXT = {
    4326: 'GEOGCS["WGS 84",DATUM["WGS_1984"],UNIT["degree",0.0174532925199433]]',
    32718: 'PROJCS["WGS 84 / UTM zone 18S",GEOGCS["WGS 84"],PROJECTION["Transverse_Mercator"],UNIT["metre",1]]',
    32618: 'PROJCS["WGS 84 / UTM zone 18N",GEOGCS["WGS 84"],PROJECTION["Transverse_Mercator"],UNIT["metre",1]]',
    2263: 'PROJCS["NAD83 / New York Long Island (ftUS)",GEOGCS["NAD83"],UNIT["US survey foot",0.3048006096012192]]',
}


def _crs_fake(monkeypatch, srids, cols=("id", "nombre"), center=(-75.0, -10.0)):
    """pg_execute falso con CRS por tabla: srids={'tabla': srid}. Devuelve la lista de consultas vistas."""
    seen = []

    async def fake(query, params=(), fetch_mode="all"):
        seen.append((query, params, fetch_mode))
        if "information_schema.columns" in query and "ANY($3" in query:
            return [{"column_name": c} for c in params[2]]
        if "information_schema.columns" in query and "udt_name NOT IN" in query:
            return [{"column_name": c} for c in cols]
        if "FROM geometry_columns" in query:
            return srids[params[1]]
        if "FROM spatial_ref_sys" in query:
            return SRTEXT[params[0]]
        if "ST_Extent" in query:
            return [{"lon": center[0], "lat": center[1]}]
        return []

    monkeypatch.setattr(pg, "pg_execute", fake)
    return seen


def test_crs_kind_distingue_geografico_metros_y_pies():
    assert pg.crs_kind(SRTEXT[4326]) == (True, False)
    assert pg.crs_kind(SRTEXT[32718]) == (False, True)
    assert pg.crs_kind(SRTEXT[2263]) == (False, False)          # proyectado en pies: no es metrico
    assert pg.crs_kind(None) == (False, False)


@pytest.mark.parametrize("srid", [32718, 32618])
def test_busqueda_por_radio_en_utm_mide_en_metros_sin_geography(monkeypatch, srid):
    seen = _crs_fake(monkeypatch, {"t": srid})
    out = json.loads(run(pg.spatial_buffer_search("t", -75.0, -10.0, 500.0)))
    q = seen[-1][0]
    assert out["crs_capa"] == srid
    assert "::geography" not in q and f"ST_Transform(ST_SetSRID(ST_MakePoint($1::float8, $2::float8), 4326), {srid})" in q
    assert "ST_DWithin(a.\"geom\"" in q and "geom_wkt" not in q                     # sin geometria en hexadecimal
    assert 'a."id", a."nombre"' in q


def test_busqueda_por_radio_en_4326_usa_geography(monkeypatch):
    seen = _crs_fake(monkeypatch, {"t": 4326})
    run(pg.spatial_buffer_search("t", -75.0, -10.0, 500.0))
    q = seen[-1][0]
    assert 'a."geom"::geography' in q and "ST_Transform(a" not in q


def test_capa_proyectada_en_pies_se_mide_sobre_el_esferoide(monkeypatch):
    seen = _crs_fake(monkeypatch, {"t": 2263})
    run(pg.find_nearest_neighbors("t", -73.9, 40.7, 3))
    q = seen[-1][0]
    assert 'ST_Transform(a."geom", 4326)::geography' in q and "<->" not in q


def test_punto_en_el_mismo_crs_de_la_capa_no_se_reproyecta(monkeypatch):
    seen = _crs_fake(monkeypatch, {"t": 32718})
    run(pg.find_nearest_neighbors("t", 500000.0, 8890000.0, 4, input_srid=32718))
    q = seen[-1][0]
    assert "ST_SetSRID(ST_MakePoint($1::float8, $2::float8), 32718)" in q and "ST_Transform" not in q
    assert 'a."geom" <-> ' in q and seen[-1][1] == (500000.0, 8890000.0, 4)


def test_vecinos_incluyen_wkt_solo_si_se_pide(monkeypatch):
    seen = _crs_fake(monkeypatch, {"t": 32718})
    run(pg.find_nearest_neighbors("t", -75.0, -10.0, 2, include_geometry=True))
    assert "ST_AsText(a.\"geom\", 3) AS geom_wkt" in seen[-1][0]


def test_spatial_join_no_asume_la_columna_id_y_reproyecta_si_el_crs_difiere(monkeypatch):
    seen = _crs_fake(monkeypatch, {"a": 32718, "b": 4326}, cols=("codigo", "nombre"))
    run(pg.spatial_join("a", "b"))
    q = seen[-1][0]
    assert "b.id" not in q and "joined_feature_id" not in q                       # antes fallaba en tablas sin 'id'
    assert 'ST_Intersects(a."geom", ST_Transform(b."geom", 32718))' in q
    assert 'b."codigo" AS "join_codigo"' in q and 'a."nombre"' in q
    seen = _crs_fake(monkeypatch, {"a": 32718, "b": 32718})
    run(pg.spatial_join("a", "b"))
    assert 'ST_Intersects(a."geom", b."geom")' in seen[-1][0]


def test_dbscan_mide_en_metros_reales(monkeypatch):
    seen = _crs_fake(monkeypatch, {"t": 32718})
    out = json.loads(run(pg.cluster_points_dbscan("t", 3000, 2)))
    assert out["crs_medicion"] == 32718 and "ST_Transform" not in seen[-1][0]       # ya esta en metros: tal cual
    seen = _crs_fake(monkeypatch, {"t": 4326}, center=(-75.0, -10.0))
    out = json.loads(run(pg.cluster_points_dbscan("t", 3000, 2)))
    assert out["crs_medicion"] == 32718 and "ST_Transform(\"geom\", 32718)" in seen[-1][0]   # zona UTM 18 sur, no 3857
    seen = _crs_fake(monkeypatch, {"t": 4326}, center=(-74.0, 4.6))
    assert json.loads(run(pg.cluster_points_dbscan("t", 100)))["crs_medicion"] == 32618       # hemisferio norte
