# ==============================================================================
# SCRIPT_ID: gateway_migrate_tests
# DESCRIPTION: Tests offline de gateway/migrate.py: saneo de nombres, WKB->EWKB, cabecera GeoPackage,
#   mapeo de tipos, esquemas reservados y migracion GeoPackage -> PostGIS con un destino simulado
#   (plan sin escribir, carga por lotes, if_exists, RLS, sin secretos en el reporte).
# INPUTS: {}
# OUTPUTS: {"asserts": "plan, DDL, COPY, errores"}
# DEPENDENCIES: [pytest, asyncpg, aiosqlite]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sqlite3
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pytest.importorskip("asyncpg")
pytest.importorskip("aiosqlite")
from atlasgeo_ai.gateway import migrate, postgis, spatial  # noqa: E402


def wkb_point(x: float, y: float) -> bytes:
    return b"\x01" + struct.pack("<I", 1) + struct.pack("<dd", x, y)


def gpkg_blob(x: float, y: float, srid: int = 4326, empty: bool = False) -> bytes:
    flags = 0x01 | (0x10 if empty else 0)           # little endian, sin envolvente
    return b"GP" + bytes([0, flags]) + struct.pack("<i", srid) + (b"" if empty else wkb_point(x, y))


def make_gpkg(path: Path, n: int = 12) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, geometry_type_name TEXT,
            srs_id INTEGER, z INTEGER, m INTEGER);
        CREATE TABLE "Puntos Medicion" (fid INTEGER PRIMARY KEY, nombre TEXT, valor REAL, activo BOOLEAN,
            fecha DATE, geom BLOB);
        INSERT INTO gpkg_geometry_columns VALUES ('Puntos Medicion','geom','POINT',4326,0,0);
        """
    )
    for i in range(n):
        con.execute(
            'INSERT INTO "Puntos Medicion" VALUES (?,?,?,?,?,?)',
            (i, f"p{i}", i * 1.5, i % 2, "2026-01-%02d" % (i % 27 + 1), gpkg_blob(-76 + i * 0.01, -10.0)),
        )
    con.execute('INSERT INTO "Puntos Medicion" VALUES (99,"vacio",NULL,NULL,NULL,?)', (gpkg_blob(0, 0, empty=True),))
    con.commit()
    con.close()


# ------------------------------------------------------------------ funciones puras

def test_slug_y_unicos():
    assert migrate.slug("Red Vial 2024!") == "red_vial_2024"
    assert migrate.slug("1abc") == "t_1abc"
    assert migrate.slug("") == "x"
    assert len(migrate.slug("a" * 200)) == 63
    assert migrate._unique(["a", "a", "b"]) == ["a", "a_2", "b"]


def test_to_ewkb_agrega_srid_y_respeta_el_existente():
    e = migrate.to_ewkb(wkb_point(1, 2), 32718)
    assert int.from_bytes(e[1:5], "little") & 0x20000000
    assert struct.unpack("<i", e[5:9])[0] == 32718
    assert migrate.to_ewkb(e, 4326) == e               # ya traia SRID
    assert migrate.to_ewkb(wkb_point(1, 2), 0) == wkb_point(1, 2)


def test_gpkg_cabecera_y_vacio():
    ewkb = migrate.gpkg_to_ewkb(gpkg_blob(5, 6, 4326))
    assert struct.unpack("<i", ewkb[5:9])[0] == 4326
    assert migrate.gpkg_to_ewkb(gpkg_blob(0, 0, empty=True)) is None
    with pytest.raises(ValueError):
        migrate.gpkg_to_ewkb(b"no es gpkg....")


def test_tipos_sqlite():
    f = migrate.pg_type_from_sqlite
    assert f("INTEGER") == "bigint" and f("MEDIUMINT") == "bigint"
    assert f("VARCHAR(20)") == "text" and f("REAL") == "double precision"
    assert f("BOOLEAN") == "boolean" and f("DATETIME") == "timestamp" and f("DATE") == "date"
    assert f("BLOB") == "bytea" and f(None) == "text" and f("raro") == "text"


def test_fechas_con_y_sin_zona_se_normalizan_segun_el_tipo_destino():
    """Regresion: 'can't subtract offset-naive and offset-aware datetimes' al copiar DATETIME de un GeoPackage."""
    from datetime import datetime, timezone
    naive = migrate._coercer("timestamp")
    aware = migrate._coercer("timestamp with time zone")
    for raw in ("2020-05-01T10:00:00Z", "2020-05-01T10:00:00", datetime(2020, 5, 1, 10, tzinfo=timezone.utc)):
        assert naive(raw).tzinfo is None
        assert aware(raw).tzinfo is not None
    assert naive("2020-05-01T10:00:00Z") == datetime(2020, 5, 1, 10)


def test_lote_cancelado_por_tiempo_se_parte_a_la_mitad():
    import asyncpg

    class _Tx:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    class _Conn:
        def __init__(self): self.sizes = []
        def transaction(self): return _Tx()
        async def copy_records_to_table(self, table, records, columns, schema_name):
            if len(records) > 4:
                raise asyncpg.QueryCanceledError("statement timeout")
            self.sizes.append(len(records))

    c = _Conn()
    asyncio.run(migrate._copy_chunk(c, "t", list(range(10)), ["a"], "s"))
    assert sum(c.sizes) == 10 and max(c.sizes) <= 4


def test_esquemas_reservados():
    for s in ("auth", "storage", "extensions", "pg_catalog", "supabase_functions"):
        with pytest.raises(migrate.MigrationError):
            migrate.validate_schema(s)
    assert migrate.validate_schema("AtlasGeo Proyecto") == "atlasgeo_proyecto"


# ------------------------------------------------------------------ migracion con destino simulado

class FakeTarget:
    def __init__(self, *, existing: set[str] | None = None, fail_typmod: bool = False):
        self.existing = existing or set()
        self.fail_typmod = fail_typmod
        self.executed: list[str] = []
        self.copied: dict[str, list[tuple]] = {}
        self.codecs: list[str] = []
        self.closed = False

    async def fetchval(self, sql, *a):
        if "pg_type" in sql:
            return "extensions"
        if "information_schema.tables" in sql and a:
            return 1 if a[-1] in self.existing else None
        if sql.startswith("SELECT count(*)"):
            return sum(len(v) for v in self.copied.values())
        return None

    async def fetch(self, sql, *a):
        return [{"table_name": t} for t in self.existing]

    async def execute(self, sql, *a):
        self.executed.append(sql)
        if self.fail_typmod and "geometry(POINT" in sql:
            import asyncpg
            raise asyncpg.PostgresError("Geometry type (MultiPoint) does not match column type (Point)")

    def transaction(self):
        class _T:
            async def __aenter__(s):
                return s

            async def __aexit__(s, *e):
                return False
        return _T()

    async def copy_records_to_table(self, table, *, records, columns, schema_name):
        self.copied.setdefault(table, []).extend(records)
        self.columns = columns

    async def set_type_codec(self, name, **kw):
        self.codecs.append(name)

    async def close(self):
        self.closed = True


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    gp = tmp_path / "campo.gpkg"
    make_gpkg(gp)
    monkeypatch.setattr(postgis, "registered_conns", lambda: {
        "supabase": {"host": "aws-0-us-east-1.pooler.supabase.com", "port": 5432, "user": "postgres.abc",
                     "password": "S3creta!@#", "dbname": "postgres"}})
    monkeypatch.setattr(spatial, "resolve_db_path", lambda n: str(gp) if n == "campo" else (_ for _ in ()).throw(ValueError("no")))
    holder: dict = {}

    def install(target: FakeTarget):
        holder["t"] = target

        async def connect(**kw):
            holder["kw"] = kw
            return target

        monkeypatch.setattr(migrate.asyncpg, "connect", connect)
        return holder

    return install


def run(coro):
    return asyncio.run(coro)


def test_plan_no_escribe_y_no_filtra_secretos(entorno):
    t = FakeTarget()
    h = entorno(t)
    rep = run(migrate.migrate("campo", "supabase"))
    assert rep["dry_run"] is True and rep["esquema_destino"] == "atlasgeo_campo"
    tab = rep["tablas"][0]
    assert tab["origen"] == "Puntos Medicion" and tab["destino"] == "puntos_medicion"
    assert tab["filas"] == 13 and tab["geometria"] == {"columna": "geom", "tipo": "POINT", "srid": 4326}
    assert t.executed == [] and t.copied == {}
    assert h["kw"]["ssl"] == "require"                # Supabase exige SSL
    assert "S3creta" not in json.dumps(rep)


def test_migracion_real_carga_filas_geometria_indice_y_rls(entorno):
    t = FakeTarget()
    entorno(t)
    rep = run(migrate.migrate("campo", "supabase", dry_run=False, batch_rows=5))
    tab = rep["tablas"][0]
    assert tab["estado"] == "ok" and tab["filas_copiadas"] == 13 and tab["coincide"] is True
    assert rep["ok"] is True
    ddl = " ".join(t.executed)
    assert 'CREATE SCHEMA IF NOT EXISTS "atlasgeo_campo"' in ddl
    assert '"extensions".geometry(POINT, 4326)' in ddl
    assert "USING gist" in ddl and "ENABLE ROW LEVEL SECURITY" in ddl
    assert t.codecs == ["geometry"]
    rows = t.copied["puntos_medicion"]
    assert len(rows) == 13
    geom = rows[0][-1]
    assert struct.unpack("<i", geom[5:9])[0] == 4326   # EWKB con SRID
    assert rows[-1][-1] is None                        # geometria vacia -> NULL
    assert rows[0][3] is False and rows[1][3] is True  # BOOLEAN de SQLite


def test_if_exists_fail_por_defecto_y_replace_pide_confirmacion(entorno):
    entorno(FakeTarget(existing={"puntos_medicion"}))
    rep = run(migrate.migrate("campo", "supabase", dry_run=False))
    assert rep["tablas"][0]["estado"].startswith("error") and "ya existe" in rep["tablas"][0]["estado"]
    rep = run(migrate.migrate("campo", "supabase", dry_run=False, if_exists="replace"))
    assert "confirm_replace" in rep["tablas"][0]["estado"]
    t = FakeTarget(existing={"puntos_medicion"})
    entorno(t)
    rep = run(migrate.migrate("campo", "supabase", dry_run=False, if_exists="replace", confirm_replace=True))
    assert rep["tablas"][0]["estado"].startswith("ok")
    assert any(s.startswith("DROP TABLE") for s in t.executed)


def test_reintenta_con_geometria_generica_si_los_tipos_se_mezclan(entorno):
    t = FakeTarget(fail_typmod=True)
    entorno(t)
    rep = run(migrate.migrate("campo", "supabase", dry_run=False))
    assert rep["tablas"][0]["estado"].startswith("ok (geometria generica")
    assert any("geometry(GEOMETRY, 4326)" in s for s in t.executed)


def test_errores_claros(entorno):
    entorno(FakeTarget())
    with pytest.raises(migrate.MigrationError, match="no registrada"):
        run(migrate.migrate("campo", "no_existe"))
    with pytest.raises(migrate.MigrationError, match="ni una BD espacial"):
        run(migrate.migrate("fantasma", "supabase"))
    with pytest.raises(migrate.MigrationError, match="misma conexion"):
        run(migrate.migrate("supabase", "supabase"))
    with pytest.raises(migrate.MigrationError, match="sistema"):
        run(migrate.migrate("campo", "supabase", schema="auth"))
    with pytest.raises(migrate.MigrationError, match="no existen"):
        run(migrate.migrate("campo", "supabase", tables=["nada"]))


def test_subset_where_y_columns(tmp_path):
    db = tmp_path / "a.sqlite"
    con = sqlite3.connect(db)
    con.execute("create table t(id integer, n text, a real)")
    con.executemany("insert into t values(?,?,?)", [(i, f"n{i}", i * 10) for i in range(10)])
    con.commit()
    con.close()

    async def go():
        src = migrate._SqliteSource(str(db))
        try:
            specs = await src.tables(None)
            await migrate._apply_subset(src, specs, {"T": "WHERE a > 50"}, {"t": ["id", "a"]})
            got = [r async for ch in src.rows(specs[0], 100, None) for r in ch]
            return specs[0], got
        finally:
            await src.close()

    spec, got = asyncio.run(go())
    assert spec.rows == 4 and [c.src for c in spec.cols] == ["id", "a"]
    assert [r[0] for r in got] == [6, 7, 8, 9]


@pytest.mark.parametrize("cond", ["1=1; drop table t", "a > 1 -- x", "/* x */ 1=1", ""])
def test_check_where_rechaza_peligrosos(cond):
    with pytest.raises(migrate.MigrationError):
        migrate.check_where("t", cond)


def test_esquema_por_defecto_desde_una_ruta_usa_solo_el_nombre_del_archivo():
    assert migrate._default_schema(r"C:\Users\cesar\Documents\Prueba2\outputs\db_test\atlas_db_test.gpkg") == "atlasgeo_atlas_db_test"
    assert migrate._default_schema("/home/u/datos/Campo 2026.sqlite") == "atlasgeo_campo_2026"
    assert migrate._default_schema("campo") == "atlasgeo_campo"                 # nombre registrado: igual que antes


def test_el_plan_refleja_limit_rows_y_avisa_si_la_tabla_ya_existe(entorno):
    entorno(FakeTarget(existing={"puntos_medicion"}))
    tab = run(migrate.migrate("campo", "supabase", limit_rows=5))["tablas"][0]
    assert tab["filas"] == 13 and tab["filas_a_copiar"] == 5 and tab["existe_en_destino"] is True
    assert any("ya existe" in a for a in tab["avisos"])
    tab = run(migrate.migrate("campo", "supabase", if_exists="append"))["tablas"][0]
    assert "filas_a_copiar" not in tab and tab["avisos"] == []                    # append: no hay nada que avisar


# ----------------------------------------------------------------- destino GeoPackage (PostGIS/SpatiaLite -> .gpkg)

def test_ruta_gpkg_se_reconoce_como_destino_geopackage():
    assert migrate.is_gpkg_target(r"C:\datos\salida.GPKG") and migrate.is_gpkg_target("/tmp/a.gpkg")
    assert not migrate.is_gpkg_target("prueba12") and not migrate.is_gpkg_target("") and not migrate.is_gpkg_target(None)


def _gpkg_origen(tmp_path):
    import geopandas as gpd
    from shapely.geometry import Point, box

    src = tmp_path / "origen.gpkg"
    gpd.GeoDataFrame({"nombre": ["a", "b", "c"], "pob": [10.5, 20.0, 5.0]}, geometry=[box(0, 0, 2, 3), box(5, 5, 6, 6), box(8, 8, 9, 9)],
                     crs=4326).to_file(src, layer="distritos", driver="GPKG")
    gpd.GeoDataFrame({"n": [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs=4326).to_file(src, layer="puntos", driver="GPKG")
    return src


def test_exporta_a_geopackage_plan_real_y_modos(tmp_path, monkeypatch):
    import pyogrio

    monkeypatch.setattr("atlasgeo_ai.gateway.pathguard.within_workspace", lambda p, allow_root=True: True)
    monkeypatch.setattr(migrate.spatial, "resolve_db_path", lambda name: str(name))
    src, out = _gpkg_origen(tmp_path), tmp_path / "salida" / "nuevo.gpkg"

    def go(**kw):
        return run(migrate.migrate(str(src), str(out), **kw))

    plan = go()
    assert plan["dry_run"] is True and plan["formato"] == "geopackage" and not out.exists()        # el plan no escribe
    assert {t["capa"] for t in plan["tablas"]} == {"distritos", "puntos"}

    rep = go(dry_run=False)
    assert rep["ok"] is True and all(t["coincide"] for t in rep["tablas"])
    assert {n for n, _ in pyogrio.list_layers(str(out))} == {"distritos", "puntos"}
    info = pyogrio.read_info(str(out), layer="distritos")
    assert info["features"] == 3 and info["crs"] == "EPSG:4326"

    rep = go(dry_run=False, tables=["puntos"])                                                      # fail por defecto
    assert rep["ok"] is False and "ya existe" in rep["tablas"][0]["estado"]
    rep = go(dry_run=False, tables=["puntos"], if_exists="append")
    assert rep["ok"] is True and rep["tablas"][0]["filas_en_destino"] == 4
    rep = go(dry_run=False, tables=["puntos"], if_exists="replace")
    assert rep["ok"] is False and "confirm_replace" in rep["tablas"][0]["estado"]
    rep = go(dry_run=False, tables=["puntos"], if_exists="replace", confirm_replace=True, limit_rows=1)
    assert rep["ok"] is True and pyogrio.read_info(str(out), layer="puntos")["features"] == 1
    assert pyogrio.read_info(str(out), layer="distritos")["features"] == 3                         # las demas capas intactas


def test_exporta_solo_una_parte_con_where_y_columns(tmp_path, monkeypatch):
    import pyogrio

    monkeypatch.setattr("atlasgeo_ai.gateway.pathguard.within_workspace", lambda p, allow_root=True: True)
    monkeypatch.setattr(migrate.spatial, "resolve_db_path", lambda name: str(name))
    src, out = _gpkg_origen(tmp_path), tmp_path / "parte.gpkg"
    rep = run(migrate.migrate(str(src), str(out), tables=["distritos"], where={"distritos": "pob > 6"},
                              columns={"distritos": ["nombre", "geom"]}, dry_run=False))
    assert rep["ok"] is True and rep["tablas"][0]["filas_copiadas"] == 2
    df = pyogrio.read_dataframe(str(out), layer="distritos")
    assert list(df.columns) == ["nombre", "geometry"] and sorted(df["nombre"]) == ["a", "b"]


def test_exportar_fuera_de_un_workspace_se_rechaza(tmp_path, monkeypatch):
    monkeypatch.setattr("atlasgeo_ai.gateway.pathguard.within_workspace", lambda p, allow_root=True: False)
    with pytest.raises(migrate.MigrationError, match="workspace"):
        run(migrate.migrate(str(_gpkg_origen(tmp_path)), str(tmp_path / "x.gpkg"), dry_run=False))
    assert not (tmp_path / "x.gpkg").exists()


def test_origen_postgis_lee_con_un_cursor_que_se_await_ea():
    """Regresion: asyncpg devuelve un CursorFactory que hay que AWAIT-ear; sin await, `.fetch` no existe."""
    class Cursor:
        def __init__(self):
            self.left = [[{"a": 1}, {"a": 2}], [{"a": 3}]]

        async def fetch(self, n):
            return self.left.pop(0) if self.left else []

    class Factory:                                    # como asyncpg: solo se puede esperar (no tiene .fetch)
        def __await__(self):
            async def _go():
                return Cursor()
            return _go().__await__()

    class Tx:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    class Conn:
        def cursor(self, sql, **kw):
            assert "prefetch" not in kw               # con prefetch asyncpg exige un cursor iterable
            return Factory()

        def transaction(self, readonly=False): return Tx()

    async def go():
        src = migrate._PgSource("c", "public")
        src._conn = Conn()
        spec = migrate.TableSpec("t", "t", [migrate.Col("a", "a", "integer")])
        return [r async for ch in src.rows(spec, 2, None) for r in ch]

    assert run(go()) == [(1,), (2,), (3,)]


def test_segunda_columna_geometrica_se_copia_como_wkt_y_no_como_hexadecimal():
    """Una tabla PostGIS con dos columnas geometricas migra una como geometria y la otra como WKT legible."""
    seen = {}

    class Conn:
        async def fetch(self, sql, *args):
            if "FROM information_schema.tables" in sql:
                return [{"table_name": "parcelas"}]
            if "FROM geometry_columns" in sql:
                return [{"t": "parcelas", "c": "geom", "type": "POLYGON", "srid": 32718, "d": 2}]
            return [{"n": "id", "t": "integer"}, {"n": "geom", "t": "geometry(Polygon,32718)"}, {"n": "centroide", "t": "geometry(Point,32718)"}]

        async def fetchval(self, sql, *args):
            return 7

        def transaction(self, readonly=False):
            class Tx:
                async def __aenter__(s): return s
                async def __aexit__(s, *a): return False
            return Tx()

        async def cursor(self, sql):
            seen["sql"] = sql
            class Cur:
                async def fetch(s, n): return []
            return Cur()

    async def go():
        src = migrate._PgSource("c", "atlas_t2")
        src._conn = Conn()
        spec = (await src.tables(None))[0]
        _ = [r async for ch in src.rows(spec, 10, None) for r in ch]
        return spec

    spec = run(go())
    assert spec.wkt_cols == {"centroide"} and any("WKT" in w and "centroide" in w for w in spec.warnings)
    assert 'ST_AsEWKT("centroide") AS "centroide"' in seen["sql"] and "::text" not in seen["sql"]
    assert 'ST_AsEWKB("geom") AS "geom"' in seen["sql"]


def test_geopackage_destino_en_cualquier_carpeta_si_esta_registrado_o_lo_pide_el_usuario(tmp_path, monkeypatch):
    """Una base de datos no tiene que vivir en un workspace: registrada, o pedida por el usuario (WebUI/CLI), vale."""
    monkeypatch.setattr("atlasgeo_ai.gateway.pathguard.within_workspace", lambda p, allow_root=True: False)
    monkeypatch.setattr(migrate.spatial, "resolve_db_path", lambda name: str(name))
    monkeypatch.setattr(migrate.spatial, "registered_dbs", lambda: {})
    src = _gpkg_origen(tmp_path)
    libre = tmp_path / "libre" / "nuevo.gpkg"

    # 1) la herramienta del LLM (por defecto) NO escribe en una ruta suelta del disco
    with pytest.raises(migrate.MigrationError, match="registrada"):
        run(migrate.migrate(str(src), str(libre), dry_run=False))
    assert not libre.parent.exists()

    # 2) una base REGISTRADA por el usuario, aunque este fuera de todo workspace
    reg = tmp_path / "registrada.gpkg"
    monkeypatch.setattr(migrate.spatial, "registered_dbs", lambda: {"mi_base": {"path": str(reg)}})
    rep = run(migrate.migrate(str(src), str(reg), dry_run=False))
    assert rep["ok"] is True and reg.exists()

    # 3) el usuario elige otra carpeta desde la WebUI o la CLI
    monkeypatch.setattr(migrate.spatial, "registered_dbs", lambda: {})
    rep = run(migrate.migrate(str(src), str(libre), dry_run=False, allow_any_path=True))
    assert rep["ok"] is True and libre.exists()


def test_exportar_no_escribe_encima_de_un_archivo_que_no_es_una_bd(tmp_path, monkeypatch):
    monkeypatch.setattr(migrate.spatial, "resolve_db_path", lambda name: str(name))
    falso = tmp_path / "falso.gpkg"
    falso.write_text("esto no es sqlite")
    with pytest.raises(migrate.MigrationError, match="no es un GeoPackage valido"):
        run(migrate.migrate(str(_gpkg_origen(tmp_path)), str(falso), dry_run=False, allow_any_path=True))
    assert falso.read_text() == "esto no es sqlite"                       # intacto


def test_la_herramienta_del_llm_no_activa_allow_any_path(monkeypatch):
    from atlasgeo_ai.gateway import local_tools

    seen = {}

    async def fake(source, target, **kw):
        seen.update(kw)
        return {"dry_run": True, "tablas": []}

    monkeypatch.setattr(migrate, "migrate", fake)
    run(local_tools._handle_db_migrate({"source": "campo", "target": "C:/cualquier/ruta.gpkg"}))
    assert not seen.get("allow_any_path")


def test_llm_no_escribe_en_gpkg_global_existente_sin_confirmar(tmp_path, monkeypatch):
    import sqlite3

    from atlasgeo_ai.gateway import migrate, pathguard

    destino = tmp_path / "global.gpkg"
    sqlite3.connect(destino).close()
    monkeypatch.setattr(pathguard, "within_workspace", lambda p: False)
    monkeypatch.setattr(migrate, "_is_registered_db", lambda p: True)
    with pytest.raises(migrate.MigrationError, match="GLOBAL"):
        asyncio.run(migrate._export_gpkg(
            "src", str(destino), tables=None, where=None, columns=None, source_schema="public", if_exists="append",
            dry_run=False, confirm_replace=False, batch_rows=100, limit_rows=None))


def test_connect_kwargs_resuelve_password_env_y_ssl_de_supabase(monkeypatch):
    """El gateway, la migracion y Colab usan los mismos parametros: password_env y SSL de Supabase incluidos."""
    from atlasgeo_ai.gateway import postgis

    monkeypatch.setenv("CLAVE_PG", "s3cr3t")
    supa = {"host": "aws-0-us-east-1.pooler.supabase.com", "port": 5432, "user": "postgres.abc",
            "password_env": "CLAVE_PG", "dbname": "postgres"}
    kw = postgis.connect_kwargs(supa)
    assert kw["password"] == "s3cr3t" and kw["ssl"] == "require"
    local = {"host": "localhost", "port": 5432, "user": "postgres", "password": "x", "dbname": "gis"}
    assert "ssl" not in postgis.connect_kwargs(local)
    assert postgis.connect_kwargs({**local, "sslmode": "verify-full"})["ssl"] == "verify-full"
    assert postgis.is_supabase_host("db.abc.supabase.co") and not postgis.is_supabase_host("supabase.co.evil.io")
