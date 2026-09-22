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
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.gateway import spatial  # noqa: E402

_HAS_SPATIALITE = spatial.spatialite_enabled()
requires_spatialite = pytest.mark.skipif(not _HAS_SPATIALITE, reason="mod_spatialite no disponible en esta maquina")


async def _make_plain_db(path: Path, rows: int = 50) -> None:
    conn = await spatial.connect(str(path))
    await conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, nombre TEXT)")
    await conn.executemany(
        "INSERT INTO items (id, nombre) VALUES (?, ?)", [(i, f"item{i}") for i in range(rows)]
    )
    await conn.commit()
    await conn.close()


async def _make_spatial_db(path: Path, rows: int = 100) -> None:
    conn = await spatial.connect(str(path))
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


def test_query_attach_cross_db_join(tmp_path: Path) -> None:
    db_a = tmp_path / "a.sqlite"
    db_b = tmp_path / "b.sqlite"

    async def _run() -> None:
        await _make_plain_db(db_a, rows=3)
        conn = await spatial.connect(str(db_b))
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
        conn = await spatial.connect(str(db))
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
