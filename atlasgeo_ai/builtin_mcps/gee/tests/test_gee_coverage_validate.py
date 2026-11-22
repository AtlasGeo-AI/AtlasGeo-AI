# ==============================================================================
# SCRIPT_ID: gee_coverage_validate_tests
# DESCRIPTION: Cobertura del AOI con tiles de la misma fecha, nubes sobre el AOI, CRS/8 bits de salida, validacion
#   del GeoTIFF y descarga de exportaciones desde Drive (con `ee` y Drive simulados, sin red).
# INPUTS: {}
# OUTPUTS: {"asserts": "se completa la cobertura, el exterior del AOI es nodata y la descarga de Drive funciona"}
# DEPENDENCIES: [pytest, shapely, rasterio, numpy]
# EPSG_TARGET: EPSG:4326
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

pytest.importorskip("geopandas")

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session, imagery, inputs, op_composite, op_exports, op_search, op_validate, regions, settings, transfer  # noqa: E402
from atlasgeo_ai.tools import gee_exports  # noqa: E402
from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402
import os  # noqa: E402

T0 = 1_787_000_000_000  # una hora UTC cualquiera (ms)


def _box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _fp(sid, geom, cloud=5.0):
    return {"geometry": geom, "properties": {"id": sid, "t": T0, "cloud": cloud}}


REGION = _box(0, 0, 10, 10)
S2 = {"id": "COPERNICUS/S2_SR_HARMONIZED", "kind": "optical", "cloud_prop": "CLOUDY_PIXEL_PERCENTAGE", "mask": "s2"}


# ----------------------------- cobertura -----------------------------

def test_uncovered_pct():
    assert imagery._uncovered_pct(REGION, [{"geometry": _box(-1, -1, 11, 11)}]) == 0.0
    assert imagery._uncovered_pct(REGION, [{"geometry": _box(0, 0, 6, 10)}]) == 40.0
    assert imagery._uncovered_pct(REGION, [{"geometry": _box(0, 0, 6, 10)}, {"geometry": _box(5, 0, 10, 10)}]) == 0.0
    assert imagery._uncovered_pct(REGION, []) == 100.0


def _patch_footprints(monkeypatch, by_call):
    """_footprints devuelve, en orden: escena base, mismo dia con filtro de nubes, mismo dia sin filtro."""
    calls = iter(by_call)
    monkeypatch.setattr(imagery, "_collection", lambda *a, **k: MagicMock())
    monkeypatch.setattr(imagery, "_footprints", lambda ee, col, prop: next(calls))


def test_completa_con_el_tile_de_la_misma_fecha(monkeypatch):
    base = [_fp("A", _box(0, 0, 6, 10), 6.8)]
    neighbor = _fp("B", _box(5, 0, 11, 10), 16.9)
    _patch_footprints(monkeypatch, [base, [base[0], neighbor], [base[0], neighbor]])
    info: dict = {}
    ids = imagery._complete_coverage(MagicMock(), S2, MagicMock(), REGION, "2026-08-01", "2026-09-01", 22, "", ["A"], info)
    assert ids == ["A", "B"]
    assert info["added_same_day"] == [{"id": "B", "cloud": 16.9}]
    assert info["covered_pct"] == 100.0 and "warning" not in info


def test_tile_de_la_misma_fecha_sobre_el_limite_de_nubes_se_informa(monkeypatch):
    base = [_fp("A", _box(0, 0, 6, 10), 6.8)]
    cloudy = _fp("B", _box(5, 0, 11, 10), 40.0)
    _patch_footprints(monkeypatch, [base, [base[0]], [base[0], cloudy]])  # con filtro de nubes B no entra
    info: dict = {}
    ids = imagery._complete_coverage(MagicMock(), S2, MagicMock(), REGION, "2026-08-01", "2026-09-01", 22, "", ["A"], info)
    assert ids == ["A"]
    assert info["uncovered_pct"] == 40.0 and info["skipped_cloud"] == [{"id": "B", "cloud": 40.0}]
    assert "max_cloud_cover" in info["warning"]


def test_sin_otro_tile_avisa_que_falta_area(monkeypatch):
    base = [_fp("A", _box(0, 0, 6, 10))]
    _patch_footprints(monkeypatch, [base, [base[0]], [base[0]]])
    info: dict = {}
    imagery._complete_coverage(MagicMock(), S2, MagicMock(), REGION, "2026-08-01", "2026-09-01", 22, "", ["A"], info)
    assert info["uncovered_pct"] == 40.0 and "no hay otro tile" in info["warning"]


def test_escena_que_ya_cubre_no_agrega_nada(monkeypatch):
    base = [_fp("A", _box(-1, -1, 11, 11))]
    _patch_footprints(monkeypatch, [base])
    info: dict = {}
    ids = imagery._complete_coverage(MagicMock(), S2, MagicMock(), REGION, "2026-08-01", "2026-09-01", 22, "", ["A"], info)
    assert ids == ["A"] and info["covered_pct"] == 100.0 and info["added_same_day"] == []


def test_varias_escenas_explicitas_solo_informan(monkeypatch):
    base = [_fp("A", _box(0, 0, 6, 10)), _fp("B", _box(0, 0, 6, 10))]
    _patch_footprints(monkeypatch, [base])
    info: dict = {}
    ids = imagery._complete_coverage(MagicMock(), S2, MagicMock(), REGION, "2026-08-01", "2026-09-01", 22, "", ["A", "B"], info)
    assert ids == ["A", "B"] and info["uncovered_pct"] == 40.0


def test_pin_best_scene_expande_la_mejor(monkeypatch):
    col = MagicMock()
    col.aggregate_array.return_value.getInfo.return_value = ["A"]
    monkeypatch.setattr(imagery, "_collection", lambda *a, **k: col)
    monkeypatch.setattr(imagery, "_complete_coverage", lambda *a, **k: ["A", "B"])
    ids, best = imagery._pin_best_scene(MagicMock(), S2, MagicMock(), "2026-08-01", "2026-09-01", 22, "", [], True, REGION, {})
    assert ids == ["A", "B"] and best is False


def test_periodo_completo_no_toca_la_cobertura(monkeypatch):
    monkeypatch.setattr(imagery, "_complete_coverage", lambda *a, **k: pytest.fail("no debe llamarse"))
    assert imagery._pin_best_scene(MagicMock(), S2, MagicMock(), "a", "b", 22, "", [], False, REGION, {}) == ([], False)


# ----------------------------- CRS, 8 bits y tamano -----------------------------

def test_resolve_crs(monkeypatch):
    bbox = [-73.9, -12.5, -73.8, -12.4]
    assert transfer._resolve_crs("", bbox) == ("EPSG:4326", 4326, None)
    assert transfer._resolve_crs("epsg:32718", bbox) == ("EPSG:32718", 32718, None)
    assert transfer._resolve_crs("utm", bbox)[1] == 32718  # sur, zona 18
    assert transfer._resolve_crs("utm", [10, 40, 11, 41])[1] == 32632  # norte, zona 32
    assert transfer._resolve_crs("lo que sea", bbox)[2]


def test_resolve_crs_del_workspace(monkeypatch):
    from atlasgeo_ai.tools import config_store

    cfg = MagicMock()
    cfg.list_workspaces.return_value = {"w": {"epsg": 32717}}
    monkeypatch.setattr(config_store, "AtlasConfig", lambda: cfg)
    assert transfer._resolve_crs("workspace", [-73.9, -12.5, -73.8, -12.4], "w")[1] == 32717


def test_finish_image_float32_rellena_fuera_del_aoi():
    comp = MagicMock()
    img, nodata = transfer._finish_image(comp, True, False)
    comp.toFloat.return_value.unmask.assert_called_once_with(settings.NODATA, False)
    assert nodata == settings.NODATA and img is comp.toFloat.return_value.unmask.return_value


def test_finish_image_8_bits():
    comp = MagicMock()
    _, nodata = transfer._finish_image(comp, True, True)
    assert nodata == 0.0
    comp.unitScale.assert_called_once_with(0, settings.BYTE_REFLECTANCE_MAX)


def test_finish_image_asset_propio_no_se_toca():
    comp = MagicMock()
    assert transfer._finish_image(comp, False, False) == (comp, None)


def test_as_uint8_rechaza_indices():
    res = op_composite._composite_impl([-73.9, -12.5, -73.8, -12.4], "2026-08-01", "2026-09-01", "sentinel2", "ndwi", None,
                             "median", 22, True, 0, "", True, "", as_uint8=True)
    assert "as_uint8" in res["error"]


def test_estimacion_en_8_bits_pesa_cuatro_veces_menos():
    bbox = [-75.6, -9.25, -75.4, -9.02]
    f32 = inputs.estimate_download(bbox, 10, 3)
    u8 = inputs.estimate_download(bbox, 10, 3, 1)
    assert u8["bytes"] * 4 == f32["bytes"]


# ----------------------------- nubes sobre el AOI -----------------------------

def test_cloud_scope_invalido():
    res = op_search._search_impl([-73.9, -12.5, -73.8, -12.4], "2026-08-01", "2026-09-01", sf.S2_ID, 22, 10,
                          cloud_scope="otro")
    assert "cloud_scope" in res["error"]


def test_cloud_scope_aoi_no_aplica_a_radar(monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    res = op_search._search_impl([-73.9, -12.5, -73.8, -12.4], "2026-08-01", "2026-09-01", sf.S1_ID, 22, 10,
                          cloud_scope="aoi")
    assert "calidad de nubes" in res["error"]


# ----------------------------- validacion del GeoTIFF -----------------------------

rasterio = pytest.importorskip("rasterio")
np = pytest.importorskip("numpy")


def _tif(path, data, nodata=-9999.0, epsg=4326):
    from rasterio.transform import from_origin

    data = np.asarray(data, dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
                       dtype="float32", crs=f"EPSG:{epsg}" if epsg else None,
                       transform=from_origin(0, 10, 1, 1), nodata=nodata) as ds:
        ds.write(data, 1)
    return str(path)


@pytest.fixture()
def en_workspace(monkeypatch):
    from atlasgeo_ai.gateway import pathguard

    monkeypatch.setattr(pathguard, "within_workspace", lambda *a, **k: True)


def test_validate_raster_recortado_ok(tmp_path, en_workspace):
    data = np.full((10, 10), -9999.0)
    data[:, :5] = 0.4  # AOI = mitad izquierda (x 0..5); el resto es nodata
    res = op_validate._validate_impl(_tif(tmp_path / "a.tif", data), bbox=[0, 0, 5, 10])
    assert res["ok"], res["issues"]
    assert res["valid_pct_inside_aoi"] == 100.0 and res["valid_pct_outside_aoi"] == 0.0
    assert res["crs"] == "EPSG:4326" and res["stats"][0]["mean"] == 0.4


def test_validate_detecta_que_no_esta_recortado(tmp_path, en_workspace):
    res = op_validate._validate_impl(_tif(tmp_path / "b.tif", np.full((10, 10), 0.4)), bbox=[0, 0, 5, 10])
    assert not res["ok"] and res["valid_pct_outside_aoi"] == 100.0
    assert any("recortado" in i for i in res["issues"])


def test_validate_detecta_ceros_falsos_y_huecos(tmp_path, en_workspace):
    data = np.full((10, 10), 0.4)
    data[:, 5:] = 0.0  # lo que GEE escribia fuera del AOI/nubes
    res = op_validate._validate_impl(_tif(tmp_path / "c.tif", data), bbox=[0, 0, 10, 10])
    assert res["exact_zero_pct"] == 50.0
    assert any("exactamente 0" in i for i in res["issues"])


def test_validate_sin_nodata_ni_epsg(tmp_path, en_workspace):
    res = op_validate._validate_impl(_tif(tmp_path / "d.tif", np.full((4, 4), 1.0), nodata=None, epsg=None))
    assert not res["ok"] and len(res["issues"]) == 2


def test_validate_rechaza_fuera_de_workspace(tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import pathguard

    monkeypatch.setattr(pathguard, "within_workspace", lambda *a, **k: False)
    assert "workspace" in op_validate._validate_impl(_tif(tmp_path / "e.tif", np.ones((2, 2))))["error"]
    assert "No existe" in op_validate._validate_impl(str(tmp_path / "nada.tif"))["error"]


def test_finalize_tif_escribe_crs_y_nodata(tmp_path):
    f = _tif(tmp_path / "f.tif", np.ones((4, 4)), nodata=None, epsg=None)
    assert transfer._finalize_tif(f, settings.NODATA, 32718)
    with rasterio.open(f) as ds:
        assert ds.nodata == settings.NODATA and ds.crs.to_epsg() == 32718


# ----------------------------- descarga de Drive -----------------------------

class _Files:
    def __init__(self, folders, files):
        self._folders, self._files, self.queries = folders, files, []

    def list(self, q="", **kw):
        self.queries.append(q)
        out = {"files": self._folders if "mimeType='application/vnd.google-apps.folder'" in q else self._files}
        return MagicMock(execute=lambda: out)


class _Svc:
    def __init__(self, folders, files):
        self.f = _Files(folders, files)

    def files(self):
        return self.f


def _ee_with_task(state="COMPLETED", desc="sentinel2_ndwi_2026-08-29_T18LXM"):
    ee = MagicMock()
    task = MagicMock(id="T1")
    task.status.return_value = {"state": state, "description": desc}
    ee.batch.Task.list.return_value = [task]
    return ee


@pytest.fixture()
def drive(tmp_path, monkeypatch, en_workspace):
    monkeypatch.setattr(regions, "_workspace_target", lambda region, ws="": ("w", tmp_path))
    monkeypatch.setattr(gee_exports, "update_state", lambda *a, **k: None)
    monkeypatch.setattr(gee_exports, "list_exports", lambda: [{"task_id": "T1", "folder": "AtlasGeo Prueba2"}])
    def fake_download(svc, fid, dest):
        dest.write_bytes(b"II*\x00" + fid.encode())
        return dest

    monkeypatch.setattr(transfer, "_drive_download", fake_download)
    return tmp_path


def test_descarga_la_exportacion_de_drive(drive, monkeypatch):
    svc = _Svc(
        [{"id": "FOLDER"}],
        [
            {"id": "old", "name": "sentinel2_ndwi_2026-08-29_T18LXM.tif", "size": "10", "createdTime": "1"},
            {"id": "other", "name": "sentinel2_ndwi_2026-08-29_T18LXM_extra.tif", "size": "10"},
        ],
    )
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (_ee_with_task(), None))
    monkeypatch.setattr(transfer, "_drive_service", lambda ee: svc)
    res = op_exports._download_export_impl(task_id="T1")
    assert res["status"] == "ok" and len(res["files"]) == 1
    out = Path(res["files"][0]["output_path"])
    assert out == drive / "outputs" / "gee" / "sentinel2_ndwi_2026-08-29_T18LXM.tif" and out.read_bytes().startswith(b"II*")
    assert "'FOLDER' in parents" in svc.f.queries[-1]


def test_exportacion_no_terminada(drive, monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (_ee_with_task("RUNNING"), None))
    res = op_exports._download_export_impl(task_id="T1")
    assert res["state"] == "RUNNING" and "COMPLETED" in res["error"]


def test_archivo_ausente_en_drive(drive, monkeypatch):
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (_ee_with_task(), None))
    monkeypatch.setattr(transfer, "_drive_service", lambda ee: _Svc([], []))
    assert "No hay" in op_exports._download_export_impl(task_id="T1")["error"]


def test_descarga_por_nombre_y_partes(drive, monkeypatch):
    files = [{"id": "p1", "name": "grande-0000000000-0000000000.tif", "size": "5"},
             {"id": "p2", "name": "grande-0000000000-0000008192.tif", "size": "5"}]
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (MagicMock(), None))
    monkeypatch.setattr(transfer, "_drive_service", lambda ee: _Svc([], files))
    res = op_exports._download_export_impl(name="grande.tif")
    assert [f["name"] for f in res["files"]] == [f["name"] for f in files] and "varias partes" in res["next_step"]


def test_drive_sin_permiso_explica_como_arreglarlo(drive, monkeypatch):
    def boom(ee):
        raise RuntimeError("HttpError 403 insufficientPermissions")

    monkeypatch.setattr(ee_session, "_get_ee", lambda: (_ee_with_task(), None))
    monkeypatch.setattr(transfer, "_drive_service", boom)
    assert "atlasgeo gee login" in op_exports._download_export_impl(task_id="T1")["error"]


def test_descarga_exige_task_o_nombre():
    assert "task_id" in op_exports._download_export_impl()["error"]


# ----------------------------- archivo abierto en otro programa -----------------------------

def test_archivo_en_uso_se_guarda_con_otro_nombre(tmp_path, monkeypatch):
    dest = tmp_path / "a.tif"
    dest.write_bytes(b"viejo")
    real = os.replace

    def locked(src, dst):
        if str(dst) == str(dest):
            raise PermissionError(5, "Acceso denegado")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", locked)
    used = transfer._write_atomic(str(dest), b"nuevo")
    assert used == str(tmp_path / "a_2.tif") and Path(used).read_bytes() == b"nuevo" and dest.read_bytes() == b"viejo"
    assert "abierto en otro programa" in transfer._saved(used, str(dest))["note"]
    assert "note" not in transfer._saved(str(dest), str(dest))
