# ==============================================================================
# SCRIPT_ID: gee_workflow_fields_tests
# DESCRIPTION: Campos de GEE en el editor de workflows: listas fijas (cloud_scope, orbit_pass, index, destination,
#   format) y campos con buscador sobre el catalogo (collection, source, band, y el collection de las recetas).
# INPUTS: {}
# OUTPUTS: {"asserts": "esquema del catalogo del editor y opciones del buscador"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402
from atlasgeo_ai.gateway import workflow_catalog as wc  # noqa: E402
from atlasgeo_ai.tools import gee_recipes  # noqa: E402


def _schema(name, props):
    return SimpleNamespace(name=name, description=name, inputSchema={"type": "object", "properties": props})


def _catalog():
    props = {"collection": {"type": "string"}, "cloud_scope": {"type": "string"}, "orbit_pass": {"type": "string"},
             "index": {"type": "string"}, "band": {"type": "string"}, "source": {"type": "string"},
             "destination": {"type": "string"}, "format": {"type": "string"}}
    names = ("gee_search", "gee_timeseries", "gee_export", "gee_preview")
    router = SimpleNamespace(routes={n: "gee" for n in names}, _schemas={n: _schema(n, props) for n in names})
    return {t["name"]: t["schema"]["properties"] for s in wc.catalog(router)["servers"] for t in s["tools"]}


def test_campos_de_gee_con_lista_fija_o_buscador():
    cat = _catalog()
    assert cat["gee_search"]["collection"]["lookup"] == wc.LOOKUP_COLLECTION
    assert cat["gee_search"]["cloud_scope"]["enum"] == ["auto", "tile", "aoi"]
    assert cat["gee_search"]["orbit_pass"]["enum"] == ["ASCENDING", "DESCENDING"]
    assert cat["gee_timeseries"]["index"]["enum"] == sorted(gee_recipes.INDICES)
    assert cat["gee_timeseries"]["band"]["lookup"] == wc.LOOKUP_BAND
    assert cat["gee_export"]["source"]["lookup"] == wc.LOOKUP_SOURCE and "gpkg" in cat["gee_export"]["format"]["enum"]
    assert "drive" in cat["gee_export"]["destination"]["enum"]
    assert "lookup" not in cat["gee_preview"].get("destination", {})          # solo los campos que lo necesitan


def test_buscador_de_colecciones_imagenes_y_bandas():
    ids = [i["id"] for i in wc.lookup(wc.LOOKUP_COLLECTION, "sentin")["items"]]
    assert {sf.S2_ID, sf.S2_L1C_ID, sf.S1_ID} <= set(ids) and sf.SRTM_ID not in ids     # solo colecciones
    assert [i["id"] for i in wc.lookup(wc.LOOKUP_SOURCE, "srtm")["items"]] == [sf.SRTM_ID]  # imagenes, no colecciones
    bands = [i["id"] for i in wc.lookup(wc.LOOKUP_BAND, "", sf.L9_ID)["items"]]
    assert "SR_B4" in bands and "QA_PIXEL" in bands
    assert "coleccion" in wc.lookup(wc.LOOKUP_BAND, "", "")["message"]
    assert "Escribe" in wc.lookup(wc.LOOKUP_COLLECTION, "")["message"]


def test_palabras_completas_primero():
    entries = [{"id": "X/NO2", "title": "Sentinel-5P NO2"}, {"id": "X/S2", "title": "Sentinel-2 MSI"}]
    assert sorted(entries, key=lambda c: -wc._whole_words("sentinel 2", c))[0]["id"] == "X/S2"


def test_collection_de_una_receta_tambien_tiene_buscador():
    params = wc.normalize_details("gee_preview", gee_recipes.load_recipe("gee_index_composite"))
    assert next(p for p in params if p["name"] == "collection")["lookup"] == wc.LOOKUP_COLLECTION
