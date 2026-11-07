# ==============================================================================
# SCRIPT_ID: gateway_gdb_tests
# DESCRIPTION: Geodatabase (.gdb de ESRI) como base espacial LOCAL de solo lectura, con una .gdb REAL creada con
#   pyogrio: validacion, copia GeoPackage (capas, filas, CRS, tabla sin geometria), frescura (no se rehace si no
#   cambia; se rehace si cambia), consulta/esquema por las tools existentes, bloqueo de escritura, registro/baja
#   (la .gdb del usuario nunca se toca) y plan de migracion desde ella.
# INPUTS: {}
# OUTPUTS: {"asserts": "validacion, copia, frescura, consulta, solo lectura, registro, migracion"}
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


def test_la_copia_geopackage_trae_capas_filas_y_crs(entorno):
    rep = gdb.build_mirror(entorno)
    by = {r["layer"]: r for r in rep["layers"]}
    assert set(by) == {"predios", "puntos", "catalogo"} and not any("error" in r for r in rep["layers"])
    assert by["predios"]["rows"] == 3 and by["puntos"]["rows"] == 2 and by["catalogo"]["rows"] == 4
    assert gdb.is_mirror(rep["gpkg"]) and Path(rep["gpkg"]).parent == gdb.cache_dir()
    info = pyogrio.read_info(rep["gpkg"], layer="predios")
    assert info["features"] == 3 and info["crs"] == "EPSG:32718"
    assert pyogrio.read_info(rep["gpkg"], layer="puntos")["crs"] == "EPSG:4326"
    assert pyogrio.read_dataframe(rep["gpkg"], layer="predios")["area"].tolist() == [1.0, 4.0, 9.0]


def test_se_copia_por_lotes_sin_perder_filas(entorno, monkeypatch):
    monkeypatch.setattr(gdb, "CHUNK_ROWS", 2)                              # 3 filas -> 2 lotes
    rep = gdb.build_mirror(entorno)
    assert {r["layer"]: r["rows"] for r in rep["layers"]} == {"predios": 3, "puntos": 2, "catalogo": 4}
    assert len(pyogrio.read_dataframe(rep["gpkg"], layer="predios")) == 3


def test_frescura_no_rehace_si_no_cambia_y_rehace_si_cambia(entorno):
    p1 = gdb.ensure_mirror(entorno)
    t1 = Path(p1).stat().st_mtime_ns
    assert gdb.is_fresh(entorno) and gdb.ensure_mirror(entorno) == p1 and Path(p1).stat().st_mtime_ns == t1
    extra = gpd.GeoDataFrame({"k": [1.0]}, geometry=[shapely.Point(0, 0)], crs=4326)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pyogrio.write_dataframe(extra, str(entorno), layer="nueva", driver="OpenFileGDB")       # la .gdb cambia
    assert not gdb.is_fresh(entorno)
    gdb.ensure_mirror(entorno)
    assert "nueva" in {n for n, _ in pyogrio.list_layers(p1).tolist()}


def test_las_tools_existentes_consultan_la_gdb_por_su_nombre(entorno):
    path = spatial.resolve_db_path("campo")                                 # nombre registrado -> copia GeoPackage
    assert path.endswith(".gpkg") and gdb.is_mirror(path)
    assert set(run(spatial.list_tables(path))) >= {"predios", "puntos", "catalogo"}
    res = run(spatial.query(path, "SELECT count(*), sum(area) FROM predios", is_select=True))
    assert res["rows"] == [(3, 14.0)] or [tuple(r) for r in res["rows"]] == [(3, 14.0)]
    cols = {c["name"] for c in run(spatial.table_schema(path, "predios"))}
    assert {"nombre", "area"} <= cols
    layers = {l["table"]: l for l in run(spatial.list_layers(path))}
    assert layers["predios"]["srid"] == 32718 and layers["puntos"]["srid"] == 4326
    assert "catalogo" not in layers                                         # tabla sin geometria: no es capa


def test_es_de_solo_lectura(entorno):
    path = spatial.resolve_db_path("campo")
    with pytest.raises(ValueError, match="SOLO LECTURA"):
        run(spatial.connect(path, readonly=False))
    with pytest.raises(Exception):                                          # y la via de escritura del sql_guard tambien
        run(spatial.query(path, "DELETE FROM predios WHERE area > 0", is_select=False, confirm_destructive=True))
    assert len(pyogrio.read_dataframe(path, layer="predios")) == 3


def test_registrar_y_quitar_no_toca_la_gdb_del_usuario(entorno, tmp_path, monkeypatch):
    from atlasgeo_ai.tools import config_store, resources

    cfg = tmp_path / "atlasgeo_config.json"
    monkeypatch.setattr(config_store, "default_config_path", lambda: cfg, raising=False)
    rep = resources.add_spatial_db("campo_gdb", str(entorno))
    if rep["estado"] != "registrada":
        pytest.skip(f"el registro usa el perfil real en este entorno: {rep}")
    assert rep["tipo"] == "geodatabase" and set(rep["capas"]) == {"predios", "puntos", "catalogo"}
    mirror = gdb.mirror_path(entorno)
    assert mirror.is_file()
    assert resources.remove_spatial_db("campo_gdb")["estado"] == "eliminada"
    assert not mirror.exists() and entorno.is_dir() and (entorno / "gdb").exists()     # la copia se va; la .gdb se queda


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
