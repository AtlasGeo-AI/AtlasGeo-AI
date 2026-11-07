# ==============================================================================
# SCRIPT_ID: gateway_spatial_tests
# DESCRIPTION: Tests de gateway/spatial.py: limite de filas aplicado en SQL
#   (nunca fetchall de la tabla entera), creacion de indices B-Tree y R-Tree,
#   extent de una capa, JOIN entre BDs via ATTACH, y que mod_spatialite se
#   verifique de verdad (no solo que el archivo exista). Los tests que
#   requieren mod_spatialite se saltan si no esta disponible en la maquina.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de gateway/spatial.py"}
# DEPENDENCIES: [pytest, aiosqlite]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import spatial  # noqa: E402

_HAS_SPATIALITE = spatial.spatialite_enabled()
requires_spatialite = pytest.mark.skipif(not _HAS_SPATIALITE, reason="mod_spatialite no disponible en esta maquina")


async def _make_plain_db(path: Path, rows: int = 50) -> None:
    conn = await spatial.connect(str(path), readonly=False)
    await conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, nombre TEXT)")
    await conn.executemany(
        "INSERT INTO items (id, nombre) VALUES (?, ?)", [(i, f"item{i}") for i in range(rows)]
    )
    await conn.commit()
    await conn.close()


async def _make_spatial_db(path: Path, rows: int = 100) -> None:
    conn = await spatial.connect(str(path), readonly=False)
    await conn.execute("SELECT InitSpatialMetaData(1)")
    await conn.execute("CREATE TABLE puntos (id INTEGER PRIMARY KEY, nombre TEXT)")
    await conn.execute("SELECT AddGeometryColumn('puntos', 'geom', 4326, 'POINT', 'XY')")
    for i in range(rows):
        await conn.execute(
            "INSERT INTO puntos (id, nombre, geom) VALUES (?, ?, MakePoint(?, ?, 4326))",
            (i, f"p{i}", float(i) * 0.01, float(i) * 0.02),
        )
    await conn.commit()
    await conn.close()


# --------------------------------------------------------- LIMIT server-side


def test_query_limit_applied_in_sql_not_fetchall(tmp_path: Path) -> None:
    """El limite se empuja al SQL (subquery LIMIT), no se trae la tabla
    entera a Python antes de truncar -- critico para tablas grandes."""
    db = tmp_path / "plain.sqlite"

    async def _run() -> None:
        await _make_plain_db(db, rows=50)
        for sql in [
            "SELECT id, nombre FROM items",
            "SELECT id, nombre FROM items;",
            "  SELECT id, nombre FROM items   ;  ",
            "WITH x AS (SELECT id, nombre FROM items) SELECT * FROM x",
        ]:
            res = await spatial.query(str(db), sql, is_select=True, limit=5)
            assert len(res["rows"]) == 5, (sql, res)
            assert res["truncated"] is True, (sql, res)

        res = await spatial.query(str(db), "SELECT id FROM items", is_select=True, limit=1000)
        assert len(res["rows"]) == 50
        assert res["truncated"] is False

    asyncio.run(_run())


def test_query_limit_hard_capped(tmp_path: Path) -> None:
    """Aunque el llamador pida un limite absurdo, MAX_ROW_LIMIT manda."""
    db = tmp_path / "plain.sqlite"

    async def _run() -> None:
        await _make_plain_db(db, rows=50)
        res = await spatial.query(str(db), "SELECT id FROM items", is_select=True, limit=999_999)
        assert len(res["rows"]) <= spatial.MAX_ROW_LIMIT

    asyncio.run(_run())


def test_query_pragma_not_wrapped_in_subquery(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"

    async def _run() -> None:
        await _make_plain_db(db, rows=1)
        res = await spatial.query(str(db), "PRAGMA table_info(items)", is_select=True, limit=500)
        assert {"id", "nombre"} <= {r[1] for r in res["rows"]}

    asyncio.run(_run())


# ------------------------------------------------------------------- ATTACH


def test_query_attach_cross_db_join(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(spatial, "_active_workspace_roots", lambda: [tmp_path.resolve()])
    db_a = tmp_path / "a.sqlite"
    db_b = tmp_path / "b.sqlite"

    async def _run() -> None:
        await _make_plain_db(db_a, rows=3)
        conn = await spatial.connect(str(db_b), readonly=False)
        await conn.execute("CREATE TABLE ref (id INTEGER PRIMARY KEY, etiqueta TEXT)")
        await conn.execute("INSERT INTO ref (id, etiqueta) VALUES (0, 'cero'), (1, 'uno')")
        await conn.commit()
        await conn.close()

        res = await spatial.query(
            str(db_a),
            "SELECT a.id, a.nombre, r.etiqueta FROM items a JOIN otra.ref r ON a.id = r.id",
            is_select=True,
            limit=10,
            attach={"otra": str(db_b)},
        )
        assert res["rows"] == [(0, "item0", "cero"), (1, "item1", "uno")], res

    asyncio.run(_run())


def test_query_attach_rejects_unsafe_alias(tmp_path: Path) -> None:
    db_a = tmp_path / "a.sqlite"
    db_b = tmp_path / "b.sqlite"

    async def _run() -> None:
        await _make_plain_db(db_a, rows=1)
        await _make_plain_db(db_b, rows=1)
        with pytest.raises(ValueError):
            await spatial.query(
                str(db_a), "SELECT 1", is_select=True, attach={"bad; DROP TABLE items": str(db_b)}
            )

    asyncio.run(_run())


# -------------------------------------------------------------------- indices


def test_create_index_btree(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"

    async def _run() -> None:
        await _make_plain_db(db, rows=5)
        result = await spatial.create_index(str(db), "items", "nombre")
        assert result["index"] == "idx_items_nombre"
        res = await spatial.query(
            str(db),
            "SELECT name FROM sqlite_master WHERE type='index' AND name=?",
            (result["index"],),
            is_select=True,
            limit=5,
        )
        assert len(res["rows"]) == 1

        # idempotente: correrlo de nuevo no falla (IF NOT EXISTS).
        await spatial.create_index(str(db), "items", "nombre")

    asyncio.run(_run())


def test_create_index_rejects_unsafe_identifiers(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"

    async def _run() -> None:
        await _make_plain_db(db, rows=1)
        with pytest.raises(ValueError):
            await spatial.create_index(str(db), "items; DROP TABLE items", "nombre")

    asyncio.run(_run())


@requires_spatialite
def test_create_spatial_index_and_query_with_it(tmp_path: Path) -> None:
    db = tmp_path / "spatial.sqlite"

    async def _run() -> None:
        await _make_spatial_db(db, rows=100)
        result = await spatial.create_spatial_index(str(db), "puntos", "geom", is_geopackage=False)
        assert result["type"] == "rtree"
        res = await spatial.query(
            str(db),
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'idx_puntos_geom%'",
            is_select=True,
            limit=10,
        )
        assert len(res["rows"]) >= 1

        # sigue funcionando una consulta espacial normal despues de indexar.
        res = await spatial.query(
            str(db),
            "SELECT COUNT(*) FROM puntos WHERE ST_Intersects(geom, BuildMbr(0, 0, 1, 1, 4326))",
            is_select=True,
            limit=1,
        )
        assert res["rows"][0][0] > 0

    asyncio.run(_run())


# --------------------------------------------------------------------- extent


@requires_spatialite
def test_layer_extent(tmp_path: Path) -> None:
    db = tmp_path / "spatial.sqlite"

    async def _run() -> None:
        await _make_spatial_db(db, rows=100)
        ext = await spatial.layer_extent(str(db), "puntos", "geom")
        assert ext["bbox"][0] < ext["bbox"][2]
        assert ext["bbox"][1] < ext["bbox"][3]
        assert ext["wkt"].startswith("POLYGON")

    asyncio.run(_run())


def test_layer_extent_empty_table_raises(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"

    async def _run() -> None:
        conn = await spatial.connect(str(db), readonly=False)
        await conn.execute("CREATE TABLE vacia (id INTEGER PRIMARY KEY, geom BLOB)")
        await conn.commit()
        await conn.close()
        with pytest.raises(ValueError):
            await spatial.layer_extent(str(db), "vacia", "geom")

    asyncio.run(_run())


# ------------------------------------------------------------ spatialite_enabled


def test_spatialite_enabled_is_memoized_bool() -> None:
    first = spatial.spatialite_enabled()
    second = spatial.spatialite_enabled()
    assert isinstance(first, bool)
    assert first == second


# --------------------------------------------------------- tanda A: bugs funcionales


async def _make_min_gpkg(path: Path) -> None:
    """GeoPackage minimo escrito a mano (sin mod_spatialite): metadatos + una capa con su extent."""
    conn = await spatial.connect(str(path), readonly=False)
    await conn.execute(
        "CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT, identifier TEXT, "
        "min_x REAL, min_y REAL, max_x REAL, max_y REAL, srs_id INTEGER)"
    )
    await conn.execute(
        "CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, geometry_type_name TEXT, "
        "srs_id INTEGER, z TINYINT, m TINYINT)"
    )
    await conn.execute("CREATE TABLE parcelas (fid INTEGER PRIMARY KEY, geom BLOB)")
    await conn.execute("INSERT INTO gpkg_contents VALUES ('parcelas','features','parcelas',-77.1,-12.2,-76.9,-12.0,4326)")
    await conn.execute("INSERT INTO gpkg_geometry_columns VALUES ('parcelas','geom','POLYGON',4326,0,0)")
    await conn.commit()
    await conn.close()


def test_truncated_es_exacto(tmp_path: Path) -> None:
    db = tmp_path / "t.sqlite"
    asyncio.run(_make_plain_db(db, rows=50))
    justo = asyncio.run(spatial.query(str(db), "SELECT * FROM items", is_select=True, limit=50))
    assert len(justo["rows"]) == 50 and justo["truncated"] is False
    corto = asyncio.run(spatial.query(str(db), "SELECT * FROM items", is_select=True, limit=10))
    assert len(corto["rows"]) == 10 and corto["truncated"] is True


def test_list_tables_oculta_metadatos_e_incluye_vistas(tmp_path: Path) -> None:
    db = tmp_path / "v.sqlite"

    async def make() -> None:
        conn = await spatial.connect(str(db), readonly=False)
        for ddl in (
            "CREATE TABLE items (id INTEGER PRIMARY KEY)",
            "CREATE VIEW vista_items AS SELECT * FROM items",
            "CREATE TABLE geometry_columns (f_table_name TEXT)",
            "CREATE TABLE spatial_ref_sys (srid INTEGER)",
            "CREATE TABLE idx_items_geom (pkid INTEGER)",
            "CREATE TABLE views_geometry_columns (view_name TEXT)",
            "CREATE TABLE virts_geometry_columns (virt_name TEXT)",
            "CREATE TABLE KNN2 (x INTEGER)",
            "CREATE TABLE gpkg_contents (table_name TEXT)",
        ):
            await conn.execute(ddl)
        await conn.commit()
        await conn.close()

    asyncio.run(make())
    assert asyncio.run(spatial.list_tables(str(db))) == ["items", "vista_items"]


def test_list_layers_en_bd_sin_metadatos_no_falla(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"
    asyncio.run(_make_plain_db(db))
    assert asyncio.run(spatial.list_layers(str(db))) == []


def test_gpkg_minimo_list_layers_y_extent_sin_spatialite(tmp_path: Path) -> None:
    db = tmp_path / "mini.gpkg"
    asyncio.run(_make_min_gpkg(db))
    layers = asyncio.run(spatial.list_layers(str(db)))
    assert layers == [{"table": "parcelas", "geometry_column": "geom", "type": "POLYGON", "srid": 4326}]
    ext = asyncio.run(spatial.layer_extent(str(db), "parcelas", "geom"))
    assert ext["bbox"] == [-77.1, -12.2, -76.9, -12.0] and ext["wkt"].startswith("POLYGON")


def test_connect_cierra_la_conexion_si_falla(tmp_path: Path, monkeypatch) -> None:
    import aiosqlite

    cerradas: list[bool] = []
    real = aiosqlite.Connection.close

    async def spy_close(self) -> None:
        cerradas.append(True)
        await real(self)

    async def boom(self, enabled: bool = True) -> None:
        raise RuntimeError("sin soporte de extensiones")

    monkeypatch.setattr(aiosqlite.Connection, "close", spy_close)
    db = tmp_path / "x.sqlite"
    asyncio.run(_make_plain_db(db))
    monkeypatch.setattr(spatial, "ext_path", lambda: str(db))   # fuerza el camino de carga de extension
    monkeypatch.setattr(aiosqlite.Connection, "enable_load_extension", boom)
    cerradas.clear()
    with pytest.raises(RuntimeError):
        asyncio.run(spatial.connect(str(db)))
    assert cerradas


def test_create_spatial_index_falla_si_la_funcion_no_lo_crea(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"
    asyncio.run(_make_plain_db(db))
    # sin metadatos espaciales (o sin mod_spatialite) no puede crearse: debe ser un error, no un "ok"
    with pytest.raises(ValueError):
        asyncio.run(spatial.create_spatial_index(str(db), "items", "geom"))


@requires_spatialite
def test_spatialite_puro_list_layers_y_indice_existente(tmp_path: Path) -> None:
    db = tmp_path / "sp.sqlite"
    asyncio.run(_make_spatial_db(db, rows=5))
    layers = asyncio.run(spatial.list_layers(str(db)))
    assert layers and layers[0]["table"] == "puntos"
    first = asyncio.run(spatial.create_spatial_index(str(db), "puntos", "geom"))
    again = asyncio.run(spatial.create_spatial_index(str(db), "puntos", "geom"))
    assert not first.get("already_existed") and again["already_existed"] is True
    assert "puntos" in asyncio.run(spatial.list_tables(str(db)))
    assert "geometry_columns" not in asyncio.run(spatial.list_tables(str(db)))


# ---------------------------------------------------- tanda B: seguridad SQL

from atlasgeo_ai.executor.sql_guard import SQLConfirmationRequired, SQLGuardError  # noqa: E402


def test_query_aplica_sql_guard(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"
    asyncio.run(_make_plain_db(db))
    for sql in [
        "SELECT 1; DROP TABLE items",
        "DELETE FROM items",
        "SELECT load_extension('x')",
        "PRAGMA writable_schema = ON",
        "WITH d AS (DELETE FROM items RETURNING *) SELECT * FROM d",
    ]:
        with pytest.raises(SQLGuardError):
            asyncio.run(spatial.query(str(db), sql, is_select=True))
    # la tabla sigue intacta
    res = asyncio.run(spatial.query(str(db), "SELECT count(*) FROM items", is_select=True))
    assert res["rows"][0][0] == 50
    # literal con ; y palabra peligrosa no bloquea
    res = asyncio.run(spatial.query(str(db), "SELECT 'a;b drop table' AS v", is_select=True))
    assert res["rows"] == [("a;b drop table",)]


def test_conexion_de_lectura_es_solo_lectura(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"
    asyncio.run(_make_plain_db(db))

    async def _run() -> None:
        conn = await spatial.connect(str(db))
        try:
            with pytest.raises(sqlite3.OperationalError):
                await conn.execute("INSERT INTO items (id, nombre) VALUES (999, 'x')")
        finally:
            await conn.close()

    asyncio.run(_run())


def test_escritura_pasa_por_validate_write(tmp_path: Path) -> None:
    db = tmp_path / "plain.sqlite"
    asyncio.run(_make_plain_db(db, rows=5))
    with pytest.raises(SQLConfirmationRequired):
        asyncio.run(spatial.query(str(db), "DELETE FROM items"))
    with pytest.raises(SQLGuardError):
        asyncio.run(spatial.query(str(db), "ATTACH DATABASE 'x.db' AS x"))
    with pytest.raises(SQLConfirmationRequired):                       # borrar filas pide confirmacion aunque lleve WHERE
        asyncio.run(spatial.query(str(db), "DELETE FROM items WHERE id = 1"))
    res = asyncio.run(spatial.query(str(db), "DELETE FROM items WHERE id = 1", confirm_destructive=True))
    assert res["affected"] == 1


def test_attach_alias_reservado_y_tope(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(spatial, "_active_workspace_roots", lambda: [tmp_path.resolve()])
    db_a = tmp_path / "a.sqlite"
    db_b = tmp_path / "b.sqlite"
    asyncio.run(_make_plain_db(db_a))
    asyncio.run(_make_plain_db(db_b))
    for alias in ("main", "TEMP", "temp"):
        with pytest.raises(ValueError):
            asyncio.run(spatial.query(str(db_a), "SELECT 1", is_select=True, attach={alias: str(db_b)}))
    many = {f"x{i}": str(db_b) for i in range(spatial.MAX_ATTACH + 1)}
    with pytest.raises(ValueError, match="demasiadas"):
        asyncio.run(spatial.query(str(db_a), "SELECT 1", is_select=True, attach=many))


def test_attach_es_de_solo_lectura(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(spatial, "_active_workspace_roots", lambda: [tmp_path.resolve()])
    db_a = tmp_path / "a.sqlite"
    db_b = tmp_path / "b.sqlite"
    asyncio.run(_make_plain_db(db_a))
    asyncio.run(_make_plain_db(db_b))
    with pytest.raises(SQLGuardError):
        asyncio.run(spatial.query(
            str(db_a), "INSERT INTO otra.items (id, nombre) VALUES (1000, 'x')", is_select=True, attach={"otra": str(db_b)}
        ))
    res = asyncio.run(spatial.query(str(db_b), "SELECT count(*) FROM items", is_select=True))
    assert res["rows"][0][0] == 50


def test_resolve_db_path_confina_y_valida_cabecera(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    dentro_db = ws / "ok.sqlite"
    fuera_db = fuera / "otra.sqlite"
    falso = ws / "falso.sqlite"
    asyncio.run(_make_plain_db(dentro_db))
    asyncio.run(_make_plain_db(fuera_db))
    falso.write_bytes(b"esto no es sqlite, es un secreto del usuario" * 4)
    monkeypatch.setattr(spatial, "_active_workspace_roots", lambda: [ws.resolve()])
    monkeypatch.setattr(spatial, "registered_dbs", lambda: {})
    monkeypatch.setattr(spatial, "workspace_dbs", lambda: {})

    assert spatial.resolve_db_path(str(dentro_db)) == str(dentro_db.resolve())
    with pytest.raises(ValueError, match="fuera"):
        spatial.resolve_db_path(str(fuera_db))
    with pytest.raises(ValueError, match="cabecera"):
        spatial.resolve_db_path(str(falso))
    # registrada => permitida aunque este fuera del workspace
    monkeypatch.setattr(spatial, "registered_dbs", lambda: {"otra": {"path": str(fuera_db)}})
    assert spatial.resolve_db_path("otra") == str(fuera_db)
    assert spatial.resolve_db_path(str(fuera_db)) == str(fuera_db.resolve())


def test_identificadores_con_espacios_acentos_y_reservadas(tmp_path: Path) -> None:
    db = tmp_path / "raro.sqlite"

    async def _run() -> None:
        conn = await spatial.connect(str(db), readonly=False)
        await conn.execute('CREATE TABLE "Red Vial" (id INTEGER PRIMARY KEY, "order" TEXT, "añadido" TEXT)')
        await conn.execute("INSERT INTO \"Red Vial\" (id, \"order\") VALUES (1, 'a')")
        await conn.commit()
        await conn.close()
        assert [c["name"] for c in await spatial.table_schema(str(db), "Red Vial")] == ["id", "order", "añadido"]
        out = await spatial.create_index(str(db), "Red Vial", "order")
        assert out["table"] == "Red Vial" and out["column"] == "order"
        out = await spatial.create_index(str(db), "red vial", "AÑADIDO")   # case-insensitive, devuelve grafia real
        assert out["column"] == "añadido"
        for bad in ('Red Vial"; DROP TABLE "Red Vial', "no_existe", "", "x' OR '1'='1"):
            with pytest.raises(ValueError):
                await spatial.table_schema(str(db), bad)
        with pytest.raises(ValueError):
            await spatial.create_index(str(db), "Red Vial", 'id"); DROP TABLE x;--')

    asyncio.run(_run())


@requires_spatialite
def test_st_functions_funcionan_sobre_geometrias_de_geopackage(tmp_path: Path) -> None:
    """Sin EnableGpkgAmphibiousMode, ST_Area/ST_IsValid/ST_Centroid devolvian NULL/-1 en un GeoPackage."""
    import geopandas as gpd
    from shapely.geometry import box

    gpkg = tmp_path / "t.gpkg"
    gpd.GeoDataFrame({"n": ["a"]}, geometry=[box(0, 0, 2, 3)], crs=4326).to_file(gpkg, driver="GPKG", layer="p")

    async def go():
        conn = await spatial.connect(str(gpkg))
        try:
            cur = await conn.execute("SELECT ST_Area(geom), ST_IsValid(geom), ST_X(ST_Centroid(geom)) FROM p")
            return await cur.fetchall()
        finally:
            await conn.close()

    area, valido, cx = asyncio.run(go())[0]
    assert area == pytest.approx(6.0) and valido == 1 and cx == pytest.approx(1.0)


def test_srids_en_el_sql_se_extraen_como_candidatos_a_epsg():
    assert spatial.srids_in_sql("SELECT ST_Transform(geom, 32718), ST_SetSRID(g,4326) FROM t LIMIT 10000") == [4326, 10000, 32718]
    assert spatial.srids_in_sql("SELECT x12345y, 'a.32718', t.99999 FROM t") == []        # pegados a letras/puntos: no cuentan
    assert spatial.srids_in_sql("") == [] and spatial.srids_in_sql(None) == []


@requires_spatialite
def test_st_transform_a_utm_funciona_en_un_geopackage(tmp_path: Path) -> None:
    """Un GeoPackage no trae `spatial_ref_sys` y PROJ_LIB suele apuntar al proj.db de otro programa: sin el arreglo,
    ST_Transform fallaba ("unknown SRID") y no se podia medir en metros."""
    import geopandas as gpd
    from shapely.geometry import box

    if spatial._proj_db_for(spatial.ext_path() or "") is None:
        pytest.skip("mod_spatialite sin su proj.db al lado (<raiz>/share/proj)")
    gpkg = tmp_path / "t.gpkg"
    gpd.GeoDataFrame({"n": ["a"]}, geometry=[box(-75.0, -10.0, -74.99, -9.99)], crs=4326).to_file(gpkg, driver="GPKG", layer="p")

    async def go(sql):
        r = await spatial.query(str(gpkg), sql, is_select=True)
        return r["rows"][0][0]

    x = asyncio.run(go("SELECT MbrMinX(ST_Transform(geom, 32718)) FROM p"))
    area_m2 = asyncio.run(go("SELECT ST_Area(ST_Transform(geom, 32718)) FROM p"))
    assert x == pytest.approx(500000, abs=1.0)                        # lon -75 = meridiano central de la zona 18
    assert area_m2 == pytest.approx(1_218_000, rel=0.02)              # 0.01 x 0.01 grados cerca de -10 de latitud
    assert asyncio.run(go("SELECT ST_Area(geom) FROM p")) == pytest.approx(0.0001)   # y en grados sigue funcionando
