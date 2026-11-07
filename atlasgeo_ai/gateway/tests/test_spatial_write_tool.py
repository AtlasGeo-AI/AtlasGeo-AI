# ==============================================================================
# SCRIPT_ID: spatial_write_tool_tests
# DESCRIPTION: CRUD de SpatiaLite/GeoPackage con confirmacion: insertar/crear/actualizar pasan; borrar o sobrescribir
#   se rechaza (sin ejecutar nada) hasta confirmar; ST_Transform funciona al escribir en un GeoPackage.
# INPUTS: {}
# OUTPUTS: {"asserts": "guardian, atomicidad de la validacion, errores claros"}
# DEPENDENCIES: [pytest, aiosqlite]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

from atlasgeo_ai.gateway import local_tools, spatial

requires_spatialite = pytest.mark.skipif(not spatial.spatialite_enabled(), reason="mod_spatialite no disponible en esta maquina")


@pytest.fixture()
def db(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "crud.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE parcelas (id INTEGER PRIMARY KEY, nombre TEXT, uso TEXT)")
    con.executemany("INSERT INTO parcelas VALUES (?,?,?)", [(1, "P1", "bosque"), (2, "P2", "agricola"), (3, "P3", "urbano")])
    con.commit()
    con.close()
    monkeypatch.setattr(spatial, "resolve_db_path", lambda name: str(name))
    return path


def write(db, sql, **extra):
    return asyncio.run(local_tools._handle_spatial_db_write({"db": str(db), "sql": sql, **extra}))


def rows(db, sql="SELECT id, nombre, uso FROM parcelas ORDER BY id"):
    con = sqlite3.connect(db)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def text(res):
    return res["content"][0]["text"]


def test_crear_insertar_y_actualizar_con_where_pasan_sin_confirmar(db):
    res = write(db, "CREATE TABLE nota (a TEXT); INSERT INTO parcelas VALUES (4,'P4','mixto'); UPDATE parcelas SET uso='x' WHERE id=1")
    assert not res["isError"] and json.loads(text(res))["sentencias"] == 3
    assert (4, "P4", "mixto") in rows(db) and (1, "P1", "x") in rows(db)


@pytest.mark.parametrize("sql", [
    "DELETE FROM parcelas WHERE id = 1",
    "DELETE FROM parcelas",
    "DROP TABLE parcelas",
    "UPDATE parcelas SET uso = 'x'",
    "REPLACE INTO parcelas VALUES (1,'zz','zz')",
    "ALTER TABLE parcelas DROP COLUMN uso",
])
def test_borrar_o_sobrescribir_se_rechaza_sin_tocar_nada(db, sql):
    before = rows(db)
    res = write(db, sql)
    assert res["isError"] and "confirm_destructive=true" in text(res) and "NO se ejecuto" in text(res)
    assert rows(db) == before


def test_un_script_con_una_sentencia_destructiva_no_ejecuta_ni_las_inofensivas(db):
    res = write(db, "INSERT INTO parcelas VALUES (9,'P9','nuevo'); DELETE FROM parcelas WHERE id = 2")
    assert res["isError"]
    assert all(r[0] != 9 for r in rows(db))                      # la validacion es previa y de todo el bloque


def test_con_confirmacion_borra(db):
    res = write(db, "DELETE FROM parcelas WHERE id = 2", confirm_destructive=True)
    assert not res["isError"] and json.loads(text(res))["filas_afectadas"] == [1]
    assert [r[0] for r in rows(db)] == [1, 3]


def test_lo_prohibido_no_se_desbloquea_con_confirmacion(db):
    res = write(db, "ATTACH DATABASE 'otra.db' AS x", confirm_destructive=True)
    assert res["isError"] and "rechazada" in text(res)


def test_limites_y_errores_claros(db):
    assert write(db, "")["isError"]
    assert "maximo 20" in text(write(db, "; ".join(f"INSERT INTO parcelas VALUES ({i},'a','b')" for i in range(100, 125))))
    res = write(db, "INSERT INTO parcelas VALUES (50,'ok','ok'); INSERT INTO no_existe VALUES (1)")
    assert res["isError"] and "sentencia 2 de 2" in text(res) and "Ya aplicadas: 1" in text(res)


def test_db_fuera_de_lo_registrado_se_rechaza(tmp_path, monkeypatch):
    def deny(name):
        raise ValueError("esta fuera de las BDs registradas y de los workspaces activos")
    monkeypatch.setattr(spatial, "resolve_db_path", deny)
    res = asyncio.run(local_tools._handle_spatial_db_write({"db": "C:/otra/cosa.gpkg", "sql": "INSERT INTO t VALUES (1)"}))
    assert res["isError"] and "fuera de las BDs" in text(res)


@requires_spatialite
def test_st_transform_funciona_al_escribir_en_un_geopackage(tmp_path, monkeypatch):
    import geopandas as gpd
    from shapely.geometry import box

    if spatial._proj_db_for(spatial.ext_path() or "") is None:
        pytest.skip("mod_spatialite sin su proj.db al lado")
    gpkg = tmp_path / "w.gpkg"
    gpd.GeoDataFrame({"n": ["a"], "x": [0.0]}, geometry=[box(-75.0, -10.0, -74.99, -9.99)], crs=4326).to_file(gpkg, driver="GPKG", layer="p")
    monkeypatch.setattr(spatial, "resolve_db_path", lambda name: str(name))
    res = write(gpkg, "UPDATE p SET x = ST_Area(ST_Transform(geom, 32718)) WHERE n = 'a'")
    assert not res["isError"], text(res)
    assert rows(gpkg, "SELECT x FROM p")[0][0] == pytest.approx(1_218_000, rel=0.02)
