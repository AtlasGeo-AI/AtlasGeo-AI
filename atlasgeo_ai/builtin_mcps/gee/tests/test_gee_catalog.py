# ==============================================================================
# SCRIPT_ID: gee_catalog_tests
# DESCRIPTION: Tests offline del catalogo de GEE: roles espectrales y mascara de nubes derivados de la
#   ficha STAC (sin tablas por sensor), cache del indice, busqueda, gee_catalog, helpers `gee` de
#   gee_run_code y fichas para el JavaScript.
# INPUTS: {}
# OUTPUTS: {"asserts": "roles, mascara, propiedad de nubes, cache, busqueda, helpers"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session, op_catalog  # noqa: E402
from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures as sf  # noqa: E402
from atlasgeo_ai.tools import gee_catalog, gee_runner  # noqa: E402


def _card(cid):
    return gee_catalog.card_from_stac(sf.STACS[cid])


def test_roles_por_longitud_de_onda_en_cualquier_sensor():
    assert _card(sf.S2_ID)["roles"] == {"blue": "B2", "green": "B3", "red": "B4", "rededge": "B5", "nir": "B8",
                                        "swir": "B11", "swir2": "B12"}      # B8 (10 m) gana a B8A (20 m)
    l9 = _card(sf.L9_ID)
    assert l9["roles"]["nir"] == "SR_B5" and "ST_B10" not in l9["roles"].values()   # la termica no es un rol
    assert l9["role_scale"]["SR_B4"] == [2.75e-05, -0.2] and l9["optical"]
    assert not _card(sf.S1_ID)["optical"] and _card(sf.S1_ID)["roles"] == {}


def test_roles_por_nombre_corto_si_falta_la_longitud_de_onda():
    hls = [{"name": n, "description": d, "gsd": [30]} for n, d in (
        ("B1", "Coastal Aerosol"), ("B2", "Blue"), ("B4", "Red"), ("B5", "NIR"), ("B6", "SWIR1"), ("B7", "SWIR2"),
        ("X", "Green vegetation fraction"))]
    assert gee_catalog.spectral_roles(hls) == {"blue": "B2", "red": "B4", "nir": "B5", "swir": "B6", "swir2": "B7"}


def test_mascara_de_nubes_igual_a_la_verificada():
    s2 = _card(sf.S2_ID)["cloud_mask"]
    from atlasgeo_ai.tools.gee_recipes import SCL_MASK_CLASSES       # la misma que apply_cloud_mask en local
    assert s2["band"] == "SCL" and [c["value"] for c in s2["classes"]] == list(SCL_MASK_CLASSES)  # sin nieve
    l9 = _card(sf.L9_ID)["cloud_mask"]
    assert l9["band"] == "QA_PIXEL" and [p["first_bit"] for p in l9["parts"]] == [1, 2, 3, 4]  # bits 1-4
    assert _card(sf.S1_ID)["cloud_mask"] is None


def test_metodo_de_mascara_por_coleccion():
    assert (_card(sf.S2_ID)["cloud_methods"], _card(sf.S2_ID)["cloud_method_default"]) == (["qa", "cloudscore"], "qa")
    l1c = _card(sf.S2_L1C_ID)                       # QA60 vacia en 2022-2024 (lo dice el catalogo): Cloud Score+
    assert l1c["cloud_mask"]["unreliable"] and l1c["cloud_method_default"] == "cloudscore"
    assert (_card(sf.L9_ID)["cloud_methods"], _card(sf.L9_ID)["cloud_method_default"]) == (["qa"], "qa")
    naip = _card(sf.NAIP_ID)
    assert naip["optical"] and naip["cloud_methods"] == [] and "SIN" not in naip["cloud_mask_summary"]
    assert "Sin mascara" in naip["cloud_mask_summary"]
    assert "bit 3 Cloud" in _card(sf.L9_ID)["cloud_mask_summary"] and "Cloud Score+" in l1c["cloud_mask_summary"]


def test_mask_clouds_elige_metodo_y_valida():
    ee, img = MagicMock(), MagicMock()
    dataset.mask_clouds(ee, img, _card(sf.S2_L1C_ID))                       # auto -> Cloud Score+
    img.linkCollection.assert_called_once_with(ee.ImageCollection.return_value, ["cs_cdf"])
    ee.ImageCollection.assert_called_with(gee_catalog.CLOUD_SCORE_PLUS["collection"])
    img2 = MagicMock()
    dataset.mask_clouds(ee, img2, _card(sf.S2_L1C_ID), "qa")
    img2.linkCollection.assert_not_called()
    with pytest.raises(ValueError, match="no esta disponible"):
        dataset.mask_clouds(ee, img, _card(sf.L9_ID), "cloudscore")
    with pytest.raises(ValueError, match="method"):
        dataset.mask_clouds(ee, img, _card(sf.L9_ID), "magia")
    plain = MagicMock()
    assert dataset.mask_clouds(ee, plain, _card(sf.NAIP_ID)) is plain           # sin mascara: tal cual


def test_helpers_avisan_cuando_no_hay_mascara():
    ee = MagicMock()
    gee = dataset.helpers(ee, "AOI")
    gee.collection(sf.NAIP_ID, "2020-01-01", "2021-01-01")
    gee.mask_clouds(MagicMock(), sf.NAIP_ID)
    assert len(gee.warnings) == 1 and "SIN enmascarar" in gee.warnings[0]
    gee.collection(sf.S1_ID, "2020-01-01", "2021-01-01")                    # radar: las nubes no aplican
    gee.collection(sf.L9_ID, "2020-01-01", "2021-01-01")
    assert len(gee.warnings) == 1
    with pytest.raises(ValueError, match="no esta disponible"):
        gee.collection(sf.L9_ID, "2020-01-01", "2021-01-01", cloud_method="cloudscore")


def test_propiedad_de_nubes_y_resolucion():
    assert _card(sf.S2_ID)["cloud_property"] == "CLOUDY_PIXEL_PERCENTAGE"
    assert _card(sf.L9_ID)["cloud_property"] == "CLOUD_COVER"          # no CLOUD_COVER_LAND
    assert _card(sf.S2_ID)["res_m"] == 10 and _card(sf.CHIRPS_ID)["res_m"] == 5566


def test_bitmask_de_varios_bits_marca_solo_valores_con_nube():
    band = {"name": "state", "gee:bitmask": {"bitmask_parts": [
        {"first_bit": 0, "bit_count": 2, "description": "Cloud state", "values": [
            {"value": 0, "description": "Clear"}, {"value": 1, "description": "Cloudy"},
            {"value": 2, "description": "Mixed"}, {"value": 3, "description": "Not set, assumed clear"}]},
        {"first_bit": 10, "bit_count": 1, "description": "Internal cloud algorithm flag"},
    ]}}
    rule = gee_catalog.cloud_mask_rule([band])
    assert [(p["first_bit"], p["bad"]) for p in rule["parts"]] == [(0, [1, 2])]


def test_indice_se_construye_una_vez_y_luego_sale_de_la_cache(catalog_calls):
    found = gee_catalog.search("landsat sr")
    assert [c["id"] for c in found] == [sf.L9_ID]
    pedidas = len(catalog_calls)
    assert gee_catalog.search("precipitation")[0]["id"] == sf.CHIRPS_ID and len(catalog_calls) == pedidas
    gee_catalog._MEMORY["index"] = None                                 # otro proceso: lee el archivo, no la red
    assert gee_catalog.search("sar", kind="image_collection")[0]["id"] == sf.S1_ID and len(catalog_calls) == pedidas
    assert gee_catalog.search("sar", kind="table") == []


def test_ficha_sin_indice_se_baja_y_se_guarda(catalog_calls):
    assert gee_catalog.get_card(sf.S1_ID)["id"] == sf.S1_ID
    gee_catalog._MEMORY["cards"] = None
    assert gee_catalog.get_card(sf.S1_ID)["id"] == sf.S1_ID and len(catalog_calls) == 1
    assert gee_catalog.get_card("NO/EXISTE") is None


def test_gee_catalog_tool(monkeypatch):
    assert "query" in op_catalog._catalog_impl("", "", "", 10)["error"]
    assert "kind" in op_catalog._catalog_impl("x", "", "raster", 10)["error"]
    assert op_catalog._catalog_impl("", sf.L9_ID, "", 10)["card"]["roles"]["red"] == "SR_B4"
    assert op_catalog._catalog_impl("chirps", "", "", 10)["collections"][0]["id"] == sf.CHIRPS_ID
    monkeypatch.setattr(ee_session, "_get_ee", lambda: (None, "sin sesion"))
    assert "gee_catalog" in op_catalog._catalog_impl("", "users/a/no_existe", "", 10)["error"]


def test_asset_propio_tiene_ficha_minima():
    ee = MagicMock()
    ee.data.getAsset.return_value = {"type": "IMAGE", "bands": [{"id": "b1"}, {"id": "b2"}]}
    card, err = dataset.resolve_card(ee, "users/ana/mi_imagen")
    assert err is None and card["type"] == "image" and dataset.band_names(card) == ["b1", "b2"] and not card["roles"]


def test_tabla_se_rechaza_en_tools_de_imagen():
    sf.STACS["X/TABLA"] = sf._stac("X/TABLA", "Una tabla", [], [], kind="table")
    try:
        assert "imagenes" in dataset.resolve_card(None, "X/TABLA")[1]
    finally:
        del sf.STACS["X/TABLA"]


def test_indices_validan_bandas_de_la_coleccion():
    assert dataset.index_error(_card(sf.L9_ID), "evi") is None
    assert dataset.index_error(_card(sf.L9_ID), "ndvi") is None
    assert "nir" in dataset.index_error(_card(sf.S1_ID), "ndvi")
    assert "no soportado" in dataset.index_error(_card(sf.S2_ID), "foo")


def test_orbita_solo_en_colecciones_que_la_tienen():
    assert dataset.check_orbit(_card(sf.S1_ID), "ASCENDING") is None
    assert "orbit_pass" in dataset.check_orbit(_card(sf.S2_ID), "ASCENDING")


def test_mascara_por_bits_usa_desplazamiento_y_valor():
    ee = MagicMock()
    img = MagicMock()
    dataset.cloud_bad(ee, img, _card(sf.L9_ID)["cloud_mask"])
    qa = img.select.return_value
    assert [c.args[0] for c in qa.rightShift.call_args_list] == [1, 2, 3, 4]


def test_helpers_python_y_fichas_para_js():
    ee = MagicMock()
    ee.data.getAsset.side_effect = RuntimeError("Asset not found")
    gee = dataset.helpers(ee, "AOI")
    assert gee.card(sf.S2_ID)["roles"]["nir"] == "B8"
    with pytest.raises(ValueError, match="gee_catalog"):
        gee.card("NO/EXISTE")
    gee.collection(sf.S2_ID, "2024-01-01", "2024-02-01", max_cloud=20)
    ee.ImageCollection.return_value.filterBounds.assert_called_once_with("AOI")
    code = "var c = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2'); var x = PARAMS.col;"
    cards = dataset.run_code_cards(ee, code, {"col": sf.S2_ID, "n": 3})
    assert set(cards) == {sf.L9_ID, sf.S2_ID}
    assert "description" not in cards[sf.L9_ID]["cloud_mask"]["parts"][0]     # ficha reducida para el entorno
    assert dataset.index_expressions()["ndvi"].startswith("img.normalizedDifference")


def test_runner_js_expone_gee():
    assert "'PARAMS', 'gee', code" in gee_runner._JS_RUNNER and "GEE_CARDS_JSON" in gee_runner._JS_RUNNER


def test_nombre_desconocido_en_gee_orienta_hacia_ee():
    gee = dataset.helpers(MagicMock(), None)
    with pytest.raises(AttributeError, match="usa ee.Image"):
        gee.Image("x")


def test_formula_de_indices_es_unica_entre_python_y_js():
    """La expresion que usa el JavaScript (index_expr) y el calculo en Python (index_image) dan el mismo numero."""
    import numpy as np

    from atlasgeo_ai.tools import gee_recipes

    class Img:
        def __init__(self, bands, cur=None):
            self.bands, self.cur = bands, cur

        def select(self, n):
            return Img(self.bands, self.bands[n])

        def _o(self, o):
            return o.cur if isinstance(o, Img) else o

        def subtract(self, o): return Img(self.bands, self.cur - self._o(o))
        def add(self, o): return Img(self.bands, self.cur + self._o(o))
        def multiply(self, o): return Img(self.bands, self.cur * self._o(o))
        def divide(self, o): return Img(self.bands, self.cur / self._o(o))
        def rename(self, n): return self

        def normalizedDifference(self, pair):
            a, b = self.bands[pair[0]], self.bands[pair[1]]
            return Img(self.bands, (a - b) / (a + b))

    bands = {k: np.array([0.31, 0.12, 0.45]) + i / 20 for i, k in enumerate(("nir", "red", "green", "blue", "swir", "swir2"))}
    for name in gee_recipes.INDICES:
        js = eval(gee_recipes.index_expr(name), {"img": Img(bands)})          # noqa: S307 - expresion propia del modulo
        assert np.allclose(js.cur, dataset.index_image(None, Img(bands), name).cur), name
    with pytest.raises(ValueError):
        gee_recipes.index_expr("nada")
