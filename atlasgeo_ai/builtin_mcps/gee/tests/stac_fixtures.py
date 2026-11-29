"""Fichas STAC reducidas (mismos campos que el catalogo publico de Earth Engine) para los tests offline."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.tools import gee_catalog

S2_ID = "COPERNICUS/S2_SR_HARMONIZED"
L9_ID = "LANDSAT/LC09/C02/T1_L2"
S1_ID = "COPERNICUS/S1_GRD"
CHIRPS_ID = "UCSB-CHG/CHIRPS/DAILY"
S2_L1C_ID = "COPERNICUS/S2_HARMONIZED"
NAIP_ID = "USDA/NAIP/DOQQ"
SRTM_ID = "USGS/SRTMGL1_003"


def _band(name: str, wl: float | None = None, scale: float | None = None, offset: float | None = None,
          gsd: float = 10, **extra: Any) -> dict[str, Any]:
    b: dict[str, Any] = {"name": name, "gsd": gsd, **extra}
    if wl is not None:
        b["center_wavelength"] = wl
    if scale is not None:
        b["gee:scale"] = scale
    if offset is not None:
        b["gee:offset"] = offset
    return b


def _stac(cid: str, title: str, bands: list[dict[str, Any]], schema: list[str], kind: str = "image_collection",
          keywords: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": cid,
        "title": title,
        "gee:type": kind,
        "description": f"{title} description",
        "keywords": keywords or [],
        "extent": {"temporal": {"interval": [["2017-03-28T00:00:00Z", None]]}},
        "summaries": {"eo:bands": bands, "gee:schema": [{"name": n, "type": "DOUBLE"} for n in schema]},
    }


_SCL = [{"value": v, "description": d} for v, d in (
    (3, "Cloud Shadows"), (4, "Vegetation"), (7, "Clouds Low Probability / Unclassified"),
    (8, "Clouds Medium Probability"), (9, "Clouds High Probability"), (10, "Cirrus"), (11, "Snow / Ice"))]
_QA_PIXEL = {"bitmask_parts": [
    {"first_bit": 0, "bit_count": 1, "description": "Fill"},
    {"first_bit": 1, "bit_count": 1, "description": "Dilated Cloud"},
    {"first_bit": 2, "bit_count": 1, "description": "Cirrus (high confidence)"},
    {"first_bit": 3, "bit_count": 1, "description": "Cloud"},
    {"first_bit": 4, "bit_count": 1, "description": "Cloud Shadow"},
    {"first_bit": 5, "bit_count": 1, "description": "Snow"},
    {"first_bit": 8, "bit_count": 2, "description": "Cloud Confidence",
     "values": [{"value": 0, "description": "None"}, {"value": 3, "description": "High"}]},
]}

STACS: dict[str, dict[str, Any]] = {
    S2_ID: _stac(S2_ID, "Harmonized Sentinel-2 MSI: Level-2A", [
        _band("B2", 0.4966, 0.0001), _band("B3", 0.56, 0.0001), _band("B4", 0.6645, 0.0001),
        _band("B5", 0.7039, 0.0001, gsd=20), _band("B8", 0.833, 0.0001), _band("B8A", 0.8648, 0.0001, gsd=20),
        _band("B11", 1.6137, 0.0001, gsd=20), _band("B12", 2.2024, 0.0001, gsd=20),
        _band("SCL", gsd=20, **{"gee:classes": _SCL}),
    ], ["CLOUDY_PIXEL_PERCENTAGE", "CLOUD_COVERAGE_ASSESSMENT"], keywords=["sentinel", "msi", "sr"]),
    L9_ID: _stac(L9_ID, "USGS Landsat 9 Level 2, Collection 2, Tier 1", [
        _band("SR_B2", 0.482, 2.75e-05, -0.2, 30), _band("SR_B3", 0.562, 2.75e-05, -0.2, 30),
        _band("SR_B4", 0.655, 2.75e-05, -0.2, 30), _band("SR_B5", 0.865, 2.75e-05, -0.2, 30),
        _band("SR_B6", 1.609, 2.75e-05, -0.2, 30), _band("SR_B7", 2.201, 2.75e-05, -0.2, 30),
        _band("ST_B10", 10.895, 0.00341802, 149, 30),
        _band("QA_PIXEL", gsd=30, **{"gee:bitmask": _QA_PIXEL}),
    ], ["CLOUD_COVER", "CLOUD_COVER_LAND"], keywords=["landsat", "usgs", "sr"]),
    S1_ID: _stac(S1_ID, "Sentinel-1 SAR GRD", [_band("VV"), _band("VH"), _band("angle")],
                 ["instrumentMode", "orbitProperties_pass"], keywords=["radar", "sar"]),
    S2_L1C_ID: _stac(S2_L1C_ID, "Harmonized Sentinel-2 MSI: Level-1C", [
        _band("B2", 0.4966, 0.0001), _band("B3", 0.56, 0.0001), _band("B4", 0.6645, 0.0001),
        _band("B8", 0.833, 0.0001),
        _band("QA60", gsd=60, description="Cloud mask. Masked out between 2022-01-25 to 2024-02-28 inclusive.",
              **{"gee:bitmask": {"bitmask_parts": [
                  {"first_bit": 10, "bit_count": 1, "description": "Opaque clouds", "values": [
                      {"value": 0, "description": "No opaque clouds"}, {"value": 1, "description": "Opaque clouds present"}]},
                  {"first_bit": 11, "bit_count": 1, "description": "Cirrus clouds", "values": [
                      {"value": 0, "description": "No cirrus clouds"}, {"value": 1, "description": "Cirrus clouds present"}]},
              ]}}),
    ], ["CLOUDY_PIXEL_PERCENTAGE"]),
    NAIP_ID: _stac(NAIP_ID, "NAIP: National Agriculture Imagery Program", [
        _band("R", gsd=1, description="Red"), _band("G", gsd=1, description="Green"),
        _band("B", gsd=1, description="Blue"), _band("N", gsd=1, description="Near infrared")], []),
    SRTM_ID: _stac(SRTM_ID, "NASA SRTM Digital Elevation 30m", [_band("elevation", gsd=30)], [], kind="image"),
    CHIRPS_ID: _stac(CHIRPS_ID, "CHIRPS Daily: Climate Hazards Center InfraRed Precipitation", [
        _band("precipitation", gsd=5566, **{"gee:units": "mm/d"})], [], keywords=["precipitation", "rainfall"]),
}


def fake_fetch(url: str) -> dict[str, Any]:
    """Sirve el catalogo: raiz -> un proveedor por id -> fichas."""
    if url == gee_catalog.STAC_ROOT:
        return {"links": [{"rel": "child", "href": f"{gee_catalog.STAC_BASE}/{cid.split('/')[0]}/catalog.json"}
                          for cid in STACS]}
    for cid, stac in STACS.items():
        provider = f"{gee_catalog.STAC_BASE}/{cid.split('/')[0]}/catalog.json"
        if url == provider:
            return {"links": [{"rel": "child", "href": gee_catalog.dataset_url(c)}
                              for c in STACS if c.split("/")[0] == cid.split("/")[0]]}
        if url == gee_catalog.dataset_url(cid):
            return stac
    raise OSError(f"404 {url}")


def install(monkeypatch: Any) -> list[str]:
    """Catalogo simulado y cache vacia; devuelve la lista de URLs pedidas."""
    calls: list[str] = []

    def fetch(url: str) -> dict[str, Any]:
        calls.append(url)
        return fake_fetch(url)

    monkeypatch.setattr(gee_catalog, "_fetch_json", fetch)
    monkeypatch.setitem(gee_catalog._MEMORY, "index", None)
    monkeypatch.setitem(gee_catalog._MEMORY, "cards", None)
    return calls
