# ==============================================================================
# SCRIPT_ID: remote_sensing_hardening_tests
# DESCRIPTION: Auditoria de robustez de sensores remotos: rasters sin CRS / sin NoData / vacios / corruptos,
#   division por cero, salida == entrada (no se pisan originales), parametros NaN y escritura atomica.
# INPUTS: {}
# OUTPUTS: {"asserts": "ninguna entrada rara revienta ni pisa un original"}
# DEPENDENCIES: [pytest, numpy, rasterio]
# EPSG_TARGET: 32718 (sintetico)
# ==============================================================================

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
rasterio = pytest.importorskip("rasterio")

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from rasterio.transform import from_origin  # noqa: E402

from atlasgeo_ai.builtin_mcps.remote_sensing import catalog, raster  # noqa: E402


def _tif(path: Path, arr, epsg: int | None = 32718, nodata=None, res=10.0) -> str:
    arr = np.asarray(arr, dtype="float32")
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype="float32",
        crs=f"EPSG:{epsg}" if epsg else None, transform=from_origin(500000.0, 8600000.0, res, res), nodata=nodata,
    ) as dst:
        dst.write(arr, 1)
    return str(path)


@pytest.fixture()
def bandas(tmp_path):
    red = _tif(tmp_path / "red.tif", np.full((4, 4), 0.1))
    nir = _tif(tmp_path / "nir.tif", np.full((4, 4), 0.5))
    return red, nir


@pytest.mark.skipif(os.name != "nt", reason="insensible a mayusculas solo en Windows")
def test_misma_ruta_con_otra_capitalizacion(bandas):
    red, nir = bandas
    rep = raster._clip_raster_impl(red, red.upper().replace(".TIF", ".tif"), [-80, -10, -70, 0])
    assert "error" in rep and "entrada" in rep["error"]


def test_raster_sin_crs_se_procesa(tmp_path):
    a = _tif(tmp_path / "a.tif", np.full((4, 4), 0.2), epsg=None)
    b = _tif(tmp_path / "b.tif", np.full((4, 4), 0.6), epsg=None)
    scl = _tif(tmp_path / "scl.tif", np.full((4, 4), 4.0), epsg=None)
    assert "error" not in raster._apply_cloud_mask_impl(a, scl, str(tmp_path / "m.tif"))
    assert "error" not in raster._merge_rasters_impl([a, b], str(tmp_path / "mosaico.tif"))


def test_clip_raster_sin_crs_con_bbox_no_revienta(tmp_path):
    a = _tif(tmp_path / "a.tif", np.full((4, 4), 0.2), epsg=None)
    rep = raster._clip_raster_impl(a, str(tmp_path / "c.tif"), [-80, -10, -70, 0])
    assert isinstance(rep, dict)          # sin CRS el bbox no solapa: error claro, no excepcion


def test_clip_bbox_degenerado_o_nan(bandas, tmp_path):
    red, _ = bandas
    out = str(tmp_path / "c.tif")
    for bb in ([1, 1, 1, 1], [5, 5, 1, 1], [0, 0, float("nan"), 1], [0, 0, float("inf"), 1], [0, 0, 1]):
        assert "error" in raster._clip_raster_impl(red, out, bb)
    assert not os.path.exists(out)


def test_apply_cloud_mask_no_pisa_scl_ni_banda(bandas, tmp_path):
    red, nir = bandas
    assert "error" in raster._apply_cloud_mask_impl(red, nir, red)
    assert "error" in raster._apply_cloud_mask_impl(red, nir, nir)


def test_rasters_corruptos_o_vacios_dan_error_limpio(tmp_path):
    malo = tmp_path / "malo.tif"
    malo.write_bytes(b"II*\x00" + b"\x00" * 40)
    vacio = tmp_path / "vacio.tif"
    vacio.write_bytes(b"")
    ok = _tif(tmp_path / "ok.tif", np.ones((4, 4)))
    for src in (str(malo), str(vacio)):
        assert "error" in raster._clip_raster_impl(src, str(tmp_path / "k.tif"), [-80, -10, -70, 0])
        assert "error" in raster._apply_cloud_mask_impl(src, ok, str(tmp_path / "m.tif"))
    assert not (tmp_path / "m.tif").exists()


def test_escritura_atomica_no_deja_part_ni_pisa_previo(bandas, tmp_path, monkeypatch):
    red, nir = bandas
    out = tmp_path / "ndvi.tif"
    out.write_bytes(b"PREVIO")
    real_open = rasterio.open

    def _open(path, mode="r", *a, **k):
        if mode == "w":
            raise OSError("disco lleno")
        return real_open(path, mode, *a, **k)

    monkeypatch.setattr(raster.rasterio, "open", _open)
    rep = raster._apply_cloud_mask_impl(red, nir, str(out))
    assert "error" in rep
    assert out.read_bytes() == b"PREVIO"
    assert not list(tmp_path.glob("*.part"))


def test_firma_pc_solo_para_hosts_de_azure():
    assert catalog._needs_pc_signing("https://sentinel2l2a01.blob.core.windows.net/s2-l2a/x.tif")
    assert not catalog._needs_pc_signing("https://evil.example.com/x.blob.core.windows.net/a.tif")
    assert not catalog._needs_pc_signing("https://evil.example.com/?u=.blob.core.windows.net")
    assert not catalog._needs_pc_signing("http://a.blob.core.windows.net/x.tif")
    assert not catalog._needs_pc_signing("https://a.blob.core.windows.net/x.tif?sig=abc")
    assert not catalog._needs_pc_signing(None)


def test_gdal_timeouts_por_defecto():
    for k in ("GDAL_HTTP_TIMEOUT", "GDAL_HTTP_CONNECTTIMEOUT"):
        assert float(os.environ[k]) > 0


def test_stac_open_con_timeout_y_fallback(monkeypatch):
    llamadas = []

    class _Cli:
        @staticmethod
        def open(url, timeout=None):
            llamadas.append(timeout)
            return "cliente"

    class _CliViejo:
        @staticmethod
        def open(url):
            return "viejo"

    monkeypatch.setattr(catalog, "_StacClient", _Cli)
    assert catalog._open_stac("https://x") == "cliente" and llamadas == [catalog.STAC_TIMEOUT_S]
    monkeypatch.setattr(catalog, "_StacClient", _CliViejo)
    assert catalog._open_stac("https://x") == "viejo"
