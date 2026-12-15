"""Subir/borrar assets de GEE: lectura de vectores y reglas (sin red; ee simulado)."""
from __future__ import annotations

import json

import pytest

from atlasgeo_ai.tools import gee_asset_upload as up

POLY = {"type": "Polygon", "coordinates": [[[-73.8, -12.5], [-73.7, -12.5], [-73.7, -12.4], [-73.8, -12.5]]]}


class _Task:
    id = "T123"

    def start(self):
        self.started = True


class _FakeEE:
    """Solo lo que usa upload_asset/delete_asset."""
    def __init__(self, existing=None, kind="TABLE"):
        self.existing, self.kind, self.deleted, self.exported = existing or set(), kind, [], []
        ee = self

        class Data:
            @staticmethod
            def getAsset(aid):
                if aid not in ee.existing:
                    raise Exception(f"Asset '{aid}' not found.")
                return {"type": ee.kind}

            @staticmethod
            def deleteAsset(aid):
                ee.deleted.append(aid)

        class Geometry:
            def __init__(self, g, *a):
                self.g = g

        class Feature:
            def __init__(self, g, p):
                self.g, self.p = g, p

        class Export:
            class table:
                @staticmethod
                def toAsset(collection, description, assetId):
                    ee.exported.append((len(collection), description, assetId))
                    return _Task()

        class Batch:
            pass

        Batch.Export = Export
        self.data, self.Geometry, self.Feature, self.batch = Data, Geometry, Feature, Batch
        self.FeatureCollection = list


def _geojson(tmp_path, name="a.geojson"):
    p = tmp_path / name
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"n": 1}, "geometry": POLY}]}), encoding="utf-8")
    return p


def test_geojson_sube_tal_cual_a_la_ruta_del_proyecto(tmp_path):
    ee = _FakeEE()
    r = up.upload_asset(ee, "proy", str(_geojson(tmp_path)), "aoi_x")
    assert r["status"] == "ok" and r["asset_id"] == "projects/proy/assets/aoi_x" and r["task_id"] == "T123"
    assert ee.exported == [(1, "a", "projects/proy/assets/aoi_x")]


def test_shapefile_se_lee_y_se_pasa_a_wgs84(tmp_path):
    import geopandas as gpd
    from shapely.geometry import box

    shp = tmp_path / "z.shp"
    gpd.GeoDataFrame({"n": [1]}, geometry=[box(400000, 8600000, 401000, 8601000)], crs=32718).to_file(shp)
    f = up.vector_features(shp)
    x, y = f[0]["geometry"]["coordinates"][0][0]
    assert -80 < x < -70 and -15 < y < -5          # ya en grados WGS84


def test_no_sobrescribe_un_asset_existente(tmp_path):
    ee = _FakeEE(existing={"projects/proy/assets/aoi_x"})
    r = up.upload_asset(ee, "proy", str(_geojson(tmp_path)), "aoi_x")
    assert "ya existe" in r["error"] and not ee.exported


def test_geotiff_sin_bucket_da_error_claro(tmp_path):
    tif = tmp_path / "r.tif"
    tif.write_bytes(b"II*\x00")
    assert "bucket" in up.upload_asset(_FakeEE(), "proy", str(tif))["error"]


def test_formato_no_soportado_y_archivo_inexistente(tmp_path):
    t = tmp_path / "x.txt"
    t.write_text("x")
    assert "no soportado" in up.upload_asset(_FakeEE(), "proy", str(t))["error"]
    assert "no existe" in up.upload_asset(_FakeEE(), "proy", str(tmp_path / "n.geojson"))["error"]


@pytest.mark.parametrize("name", ["../x", "a b", "", "x;rm"])
def test_nombres_invalidos(name):
    with pytest.raises(ValueError):
        up.asset_id_for("proy", name)


def test_borrar_solo_en_el_proyecto_y_no_carpetas():
    aid = "projects/proy/assets/t"
    ee = _FakeEE(existing={aid})
    assert up.delete_asset(ee, "proy", aid)["deleted"] == aid and ee.deleted == [aid]
    assert "tu proyecto" in up.delete_asset(ee, "proy", "projects/otro/assets/t")["error"]
    folder = _FakeEE(existing={aid}, kind="FOLDER")
    assert "carpetas" in up.delete_asset(folder, "proy", aid)["error"] and not folder.deleted


def test_subida_de_asset_queda_en_el_registro_de_tareas(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import gee_exports

    monkeypatch.setattr(gee_exports, "store_path", lambda: tmp_path / "exports.json")
    up.upload_asset(_FakeEE(), "proy", str(_geojson(tmp_path)), "aoi_x")
    row = gee_exports.list_exports()[0]
    assert row["kind"] == "asset" and row["task_id"] == "T123" and row["active"]
    assert row["kind_label"] == "Subida de asset" and row["target"].endswith("/aoi_x")


def test_scripts_y_assets_no_se_pierden_al_sincronizar_con_drive(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import gee_exports

    monkeypatch.setattr(gee_exports, "store_path", lambda: tmp_path / "exports.json")
    gee_exports.note("script", "atlasgeo/x.js", "users/u/r")
    gee_exports.note("script", "atlasgeo/y.js", "users/u/r", error="sin permisos")
    monkeypatch.setattr(gee_exports, "_drive_export_names", lambda ee: set())
    assert gee_exports.sync_drive(None, grace_s=0) == 0
    rows = {e["description"]: e["state"] for e in gee_exports.list_exports()}
    assert rows == {"atlasgeo/x.js": "COMPLETED", "atlasgeo/y.js": "FAILED"}


def test_el_blob_intermedio_del_bucket_se_borra_al_terminar_la_ingestion(tmp_path, monkeypatch):
    """Subir un GeoTIFF deja una copia en gs://<bucket>/atlasgeo_uploads/: al terminar la tarea se borra (costo)."""
    from atlasgeo_ai.tools import gee_exports

    monkeypatch.setattr(gee_exports, "store_path", lambda: tmp_path / "exports.json")
    borrados = []
    monkeypatch.setattr(up, "delete_staged", lambda ee, project, uri: borrados.append((project, uri)) or True)
    gee_exports.record("T9", "dem", "", kind="asset", gcs="gs://mi-bucket/atlasgeo_uploads/ab_dem.tif", project="proy")
    gee_exports.record("T10", "otro", "", kind="export")

    class EE:
        class batch:
            class Task:
                @staticmethod
                def list():
                    class T:
                        id = "T9"

                        @staticmethod
                        def status():
                            return {"state": "COMPLETED"}
                    return [T()]

    gee_exports.refresh(EE())
    assert borrados == [("proy", "gs://mi-bucket/atlasgeo_uploads/ab_dem.tif")]
    gee_exports.refresh(EE())                       # ya borrado: no se repite
    assert len(borrados) == 1


def test_delete_staged_solo_toca_blobs_de_atlasgeo():
    assert up.delete_staged(None, "p", "gs://bucket/otra_carpeta/dato.tif") is False
