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
    monkeypatch.setattr(spatial, "is_global_db", lambda p: False)       # estas pruebas simulan una BD de un workspace
    return path


def test_bd_global_no_se_escribe_sin_confirm_global_write(db, monkeypatch):
    monkeypatch.setattr(spatial, "is_global_db", lambda p: True)
    before = rows(db)
    res = write(db, "INSERT INTO parcelas VALUES (7,'P7','nuevo')")
    assert res["isError"] and "GLOBAL" in text(res) and "confirm_global_write=true" in text(res)
    assert rows(db) == before


def test_bd_global_se_escribe_con_confirm_global_write(db, monkeypatch):
    monkeypatch.setattr(spatial, "is_global_db", lambda p: True)
    res = write(db, "INSERT INTO parcelas VALUES (7,'P7','nuevo')", confirm_global_write=True)
    assert not res["isError"] and (7, "P7", "nuevo") in rows(db)


def test_bd_global_destructiva_pide_ambas_confirmaciones(db, monkeypatch):
    monkeypatch.setattr(spatial, "is_global_db", lambda p: True)
    res = write(db, "DELETE FROM parcelas WHERE id = 1", confirm_global_write=True)
    assert res["isError"] and "confirm_destructive=true" in text(res)
    res = write(db, "DELETE FROM parcelas WHERE id = 1", confirm_global_write=True, confirm_destructive=True)
    assert not res["isError"] and [r[0] for r in rows(db)] == [2, 3]


def test_is_global_db_distingue_workspace_de_global(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(spatial, "_active_workspace_roots", lambda: [ws.resolve()])
    assert spatial.is_global_db(ws / "datos" / "a.gpkg") is False
    assert spatial.is_global_db(tmp_path / "otra" / "b.gpkg") is True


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
    monkeypatch.setattr(spatial, "is_global_db", lambda p: False)
    res = write(gpkg, "UPDATE p SET x = ST_Area(ST_Transform(geom, 32718)) WHERE n = 'a'")
    assert not res["isError"], text(res)
    assert rows(gpkg, "SELECT x FROM p")[0][0] == pytest.approx(1_218_000, rel=0.02)


# ---- Defensa en profundidad de BDs globales: respaldo, auditoria, indices ----------------------------------------

@pytest.fixture()
def aislado(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(spatial, "is_global_db", lambda p: True)
    return tmp_path / "perfil"


def test_escritura_global_confirmada_hace_respaldo_y_auditoria(db, aislado):
    res = write(db, "INSERT INTO parcelas VALUES (8,'P8','x')", confirm_global_write=True)
    assert not res["isError"]
    respaldo = json.loads(text(res))["respaldo"]
    assert Path(respaldo["ruta"]).is_file()
    con = sqlite3.connect(respaldo["ruta"])
    assert con.execute("SELECT COUNT(*) FROM parcelas").fetchone()[0] == 3        # estado ANTES de escribir
    con.close()
    log = (aislado / "logs" / "global_db_audit.log").read_text(encoding="utf-8")
    assert "spatial_db_write" in log and "INSERT INTO parcelas" in log


def test_bd_de_workspace_no_hace_respaldo(db, monkeypatch):
    res = write(db, "INSERT INTO parcelas VALUES (9,'P9','x')")
    assert not res["isError"] and "respaldo" not in json.loads(text(res))


def test_crear_indice_en_bd_global_pide_confirmacion(db, aislado):
    args = {"db": str(db), "table": "parcelas", "column": "uso"}
    res = asyncio.run(local_tools._handle_spatial_db_create_index(args))
    assert res["isError"] and "confirm_global_write=true" in text(res)
    con = sqlite3.connect(db)
    assert not con.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name LIKE 'idx_parcelas%'").fetchall()
    con.close()
    res = asyncio.run(local_tools._handle_spatial_db_create_index({**args, "confirm_global_write": True}))
    assert not res["isError"] and "respaldo" in json.loads(text(res))


def test_respaldo_se_rota(db, aislado, monkeypatch):
    from atlasgeo_ai.gateway import global_guard
    from atlasgeo_ai.paths import db_backups_dir

    monkeypatch.setattr(global_guard, "KEEP_BACKUPS", 2)
    monkeypatch.setattr(global_guard.time, "strftime", lambda fmt: str(len(list(db_backups_dir().rglob("*.sqlite")))))
    for _ in range(4):
        asyncio.run(global_guard.backup(db))
    assert len(list(db_backups_dir().glob("crud-*.sqlite"))) == 2


def test_respaldos_de_bases_homonimas_no_se_pisan(db, aislado, tmp_path):
    """Dos bases `crud.sqlite` en carpetas distintas tienen su propio cupo de respaldos; uno fallido no queda."""
    import shutil
    import sqlite3

    from atlasgeo_ai.gateway import global_guard
    from atlasgeo_ai.paths import db_backups_dir

    otra = tmp_path / "otra" / db.name
    otra.parent.mkdir()
    shutil.copy(db, otra)
    asyncio.run(global_guard.backup(db))
    asyncio.run(global_guard.backup(otra))
    prefijos = {p.name.rsplit("-", 2)[0] for p in db_backups_dir().glob("*.sqlite")}
    assert len(prefijos) == 2

    class Roto:
        def backup(self, dst):
            raise sqlite3.OperationalError("disco lleno")

        def close(self):
            pass

    real = global_guard.sqlite3.connect
    global_guard.sqlite3.connect = lambda target, **kw: Roto() if "mode=ro" in str(target) else real(target, **kw)
    try:
        assert asyncio.run(global_guard.backup(db))["omitido"] is True
    finally:
        global_guard.sqlite3.connect = real
    assert not list(db_backups_dir().glob("*.part"))
