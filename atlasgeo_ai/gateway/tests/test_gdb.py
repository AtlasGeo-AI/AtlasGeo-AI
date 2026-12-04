# ==============================================================================
# SCRIPT_ID: gateway_gdb_tests
# DESCRIPTION: Geodatabase (.gdb de ESRI) como base espacial LOCAL de solo lectura, con una .gdb REAL creada con
#   pyogrio: validacion, lectura DIRECTA con GDAL (capas, filas, CRS, tabla sin geometria, SQL con funciones ST_*)
#   sin dejar copias en el perfil, bloqueo de escritura y de ATTACH, registro/baja (la .gdb del usuario nunca se
#   toca) y migracion desde ella.
# INPUTS: {}
# OUTPUTS: {"asserts": "validacion, lectura directa, solo lectura, registro, migracion"}
# DEPENDENCIES: [pytest, pyogrio, geopandas, shapely]
# EPSG_TARGET: 32718 / 4326
# ==============================================================================
from __future__ import annotations

import asyncio
import shutil
import sys
import warnings
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

pyogrio = pytest.importorskip("pyogrio")
gpd = pytest.importorskip("geopandas")
shapely = pytest.importorskip("shapely")
import pandas as pd  # noqa: E402

from atlasgeo_ai.gateway import gdb, migrate, spatial  # noqa: E402
from atlasgeo_ai.paths import ENV_ATLASGEO_HOME  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _poly(*b):
    return shapely.MultiPolygon([shapely.box(*b)])


def _make_gdb(path: Path) -> Path:
    """File Geodatabase real: poligonos UTM, puntos WGS84 y una tabla sin geometria."""
    shutil.rmtree(path, ignore_errors=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            predios = gpd.GeoDataFrame({"nombre": ["a", "b", "c"], "area": [1.0, 4.0, 9.0]},
                                       geometry=[_poly(0, 0, 1, 1), _poly(2, 2, 4, 4), _poly(5, 5, 8, 8)], crs=32718)
            pyogrio.write_dataframe(predios, str(path), layer="predios", driver="OpenFileGDB")
            puntos = gpd.GeoDataFrame({"id": [1.0, 2.0]}, geometry=[shapely.Point(-75.3, -10.6), shapely.Point(-75.4, -10.5)], crs=4326)
            pyogrio.write_dataframe(puntos, str(path), layer="puntos", driver="OpenFileGDB")
            pyogrio.write_dataframe(pd.DataFrame({"codigo": [10.0, 20.0, 30.0, 40.0]}), str(path), layer="catalogo", driver="OpenFileGDB")
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"este GDAL no puede escribir OpenFileGDB: {exc}")
    return path


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    g = _make_gdb(tmp_path / "campo.gdb")
    monkeypatch.setattr(spatial, "registered_dbs", lambda: {"campo": {"path": str(g)}})
    return g


def test_valida_una_gdb_real_y_rechaza_lo_que_no_lo_es(entorno, tmp_path):
    assert gdb.is_gdb(entorno) and gdb.validate_gdb(entorno) == str(entorno)
    vacia = tmp_path / "vacia.gdb"
    vacia.mkdir()
    with pytest.raises(ValueError, match="no parece una File Geodatabase"):
        gdb.validate_gdb(vacia)
    with pytest.raises(ValueError, match="CARPETA"):
        gdb.validate_gdb(tmp_path / "no_existe.gdb")
    (tmp_path / "x.txt").write_text("hola")
    assert not gdb.is_gdb(tmp_path / "x.txt")
    assert spatial.validate_db_file(entorno) == str(entorno)               # el registro de BDs la acepta


def test_las_tools_existentes_leen_la_gdb_directamente(entorno, tmp_path):
    path = spatial.resolve_db_path("campo")                                 # nombre registrado -> la propia .gdb
    assert path == str(entorno)
    assert set(run(spatial.list_tables(path))) == {"predios", "puntos", "catalogo"}
    res = run(spatial.query(path, "SELECT count(*) AS n, sum(area) AS s FROM predios", is_select=True))
    assert res["columns"] == ["n", "s"] and res["rows"] == [[3, 14.0]]
    cols = {c["name"] for c in run(spatial.table_schema(path, "PREDIOS"))}
    assert {"nombre", "area"} <= cols
    layers = {lyr["table"]: lyr for lyr in run(spatial.list_layers(path))}
    assert layers["predios"]["srid"] == 32718 and layers["puntos"]["srid"] == 4326
    assert "catalogo" not in layers                                         # tabla sin geometria: no es capa
    assert run(spatial.layer_extent(path, "predios"))["bbox"] == [0.0, 0.0, 8.0, 8.0]
    assert not any((tmp_path / "perfil").rglob("*.gpkg"))                  # nada copiado al perfil


def test_sql_con_funciones_espaciales_y_geometria_en_wkt(entorno):
    path = spatial.resolve_db_path("campo")
    geom = {lyr["table"]: lyr for lyr in run(spatial.list_layers(path))}["predios"]["geometry_column"]
    res = run(spatial.query(path, f"SELECT nombre, ST_Area({geom}) AS a, {geom} FROM predios ORDER BY a",
                            is_select=True, limit=2))
    assert [r[:2] for r in res["rows"]] == [["a", 1.0], ["b", 4.0]] and res["truncated"] is True
    assert str(res["rows"][0][2]).startswith("MULTIPOLYGON")


def test_es_de_solo_lectura_y_no_se_adjunta(entorno):
    path = spatial.resolve_db_path("campo")
    with pytest.raises(ValueError, match="SOLO LECTURA"):
        run(spatial.connect(path, readonly=False))
    with pytest.raises(ValueError, match="SOLO LECTURA"):
        run(spatial.query(path, "DELETE FROM predios WHERE area > 0", is_select=False, confirm_destructive=True))
    with pytest.raises(ValueError, match="attach"):
        run(spatial.query(path, "SELECT 1", is_select=True, attach={"otra": "campo"}))
    assert len(pyogrio.read_dataframe(path, layer="predios")) == 3


def test_registrar_y_quitar_no_toca_la_gdb_del_usuario(entorno, tmp_path, monkeypatch):
    from atlasgeo_ai.tools import config_store, resources

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "atlasgeo_config.json")
    rep = resources.add_spatial_db("campo_gdb", str(entorno))
    assert rep["estado"] == "registrada"
    assert rep["tipo"] == "geodatabase" and set(rep["capas"]) == {"predios", "puntos", "catalogo"}
    assert resources.remove_spatial_db("campo_gdb")["estado"] == "eliminada"
    assert entorno.is_dir() and (entorno / "gdb").exists()                 # la .gdb del usuario sigue intacta


def test_registrar_una_carpeta_gdb_invalida_da_mensaje_claro(tmp_path):
    from atlasgeo_ai.tools import resources

    falsa = tmp_path / "falsa.gdb"
    falsa.mkdir()
    rep = resources.add_spatial_db("falsa", str(falsa))
    assert rep["estado"] == "invalida" and "File Geodatabase" in rep["detalle"]


def test_migrar_la_gdb_a_geopackage_plan_y_ejecucion(entorno, tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import pathguard

    monkeypatch.setattr(pathguard, "within_workspace", lambda p: True)       # el destino real va dentro de un workspace
    salida = tmp_path / "salida.gpkg"
    plan = run(migrate.migrate("campo", str(salida), dry_run=True))
    assert plan["dry_run"] is True and {t["origen"]: t["filas"] for t in plan["tablas"]} == {"predios": 3, "puntos": 2, "catalogo": 4}
    assert not salida.exists()                                               # el plan no escribe
    run(migrate.migrate("campo", str(salida), dry_run=False))
    capas = {n for n, _ in pyogrio.list_layers(str(salida)).tolist()}
    assert capas == {"predios", "puntos", "catalogo"}
    assert len(pyogrio.read_dataframe(str(salida), layer="predios")) == 3
    assert pyogrio.read_info(str(salida), layer="predios")["crs"] == "EPSG:32718"
