# ==============================================================================
# SCRIPT_ID: remote_sensing_catalogs_tests
# DESCRIPTION: Catalogos STAC (Earth Search y Planetary Computer): alias de URL, firma
#   SAS de URLs de Azure por contenedor, filtro de nubes solo en colecciones opticas y
#   listado de colecciones. Todo contra un cliente STAC y un servicio de firma simulados.
# INPUTS: {}
# OUTPUTS: {"asserts": "alias, firma, query de nubes, assets firmados"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.remote_sensing import server as rs  # noqa: E402
from atlasgeo_ai.builtin_mcps.remote_sensing import catalog, raster  # noqa: E402

AZ = "https://modiseuwest.blob.core.windows.net/modis-061-cogs/MOD13Q1/a.tif"


def _item(href):
    return SimpleNamespace(id="i1", collection_id="c", properties={"datetime": "2024-06-01", "platform": "terra"},
                           bbox=[0, 0, 1, 1], assets={"ndvi": SimpleNamespace(href=href),
                                                      "thumb": SimpleNamespace(href="https://x.test/t.jpg")})


class _Search:
    def __init__(self, items):
        self._items = items

    def items(self):
        return iter(self._items)


def _client(calls, items=()):
    class C:
        def search(self, **kw):
            calls.append(kw)
            return _Search(list(items))

        def get_collections(self):
            return [SimpleNamespace(id="modis-13Q1-061", title="MODIS Vegetation", description="d" * 300),
                    SimpleNamespace(id="landsat-c2-l2", title="Landsat", description="x")]

    return C()


def _patch(monkeypatch, calls, items=()):
    monkeypatch.setattr(catalog, "_PYSTAC_AVAILABLE", True)
    monkeypatch.setattr(catalog, "_StacClient", SimpleNamespace(open=lambda url: (calls.append({"open": url}), _client(calls, items))[1]))


def test_alias_de_catalogo():
    assert catalog._resolve_stac_url("planetary-computer") == catalog.PLANETARY_STAC_URL
    assert catalog._resolve_stac_url("PC") == catalog.PLANETARY_STAC_URL
    assert catalog._resolve_stac_url("earth-search") == catalog.DEFAULT_STAC_URL
    assert catalog._resolve_stac_url("https://otro.test/stac") == "https://otro.test/stac"
    assert catalog._resolve_stac_url("") == catalog.DEFAULT_STAC_URL


def test_firma_por_contenedor_con_cache(monkeypatch):
    catalog._pc_token_cache.clear()
    pedidos = []
    monkeypatch.setattr(catalog, "_http_get_json", lambda url, timeout=20.0: (pedidos.append(url), {"token": "sv=1&sig=abc"})[1])
    a = raster._sign_pc_href(AZ)
    b = raster._sign_pc_href(AZ.replace("a.tif", "b.tif"))
    assert a == AZ + "?sv=1&sig=abc" and b.endswith("b.tif?sv=1&sig=abc")
    assert pedidos == [f"{catalog._PC_API}/sas/v1/token/modiseuwest/modis-061-cogs"]          # un solo pedido por contenedor
    assert raster._sign_pc_href(a) == a                                                       # ya firmada: no se toca
    assert raster._sign_pc_href("https://x.test/t.tif") == "https://x.test/t.tif"             # no es de Azure


def test_firma_falla_sin_romper(monkeypatch):
    catalog._pc_token_cache.clear()

    def boom(url, timeout=20.0):
        raise OSError("sin red")

    monkeypatch.setattr(catalog, "_http_get_json", boom)
    assert raster._sign_pc_href(AZ) == AZ


def test_search_planetary_firma_assets_y_omite_nubes_en_modis(monkeypatch):
    catalog._pc_token_cache.clear()
    calls = []
    _patch(monkeypatch, calls, [_item(AZ)])
    monkeypatch.setattr(catalog, "_http_get_json", lambda url, timeout=20.0: {"token": "sig=zzz"})
    out = asyncio.run(rs.search_stac([-76.3, -10.8, -76.2, -10.7], "2024-06-01", "2024-06-30",
                                     collection="modis-13Q1-061", stac_url="planetary-computer"))
    assert calls[0]["open"] == catalog.PLANETARY_STAC_URL
    assert "query" not in calls[1]                                                       # MODIS no tiene eo:cloud_cover
    assert out[0]["assets"]["ndvi"].endswith("?sig=zzz") and out[0]["assets"]["thumb"] == "https://x.test/t.jpg"
    assert out[0]["platform"] == "terra"


def test_search_earth_search_mantiene_filtro_de_nubes_y_no_firma(monkeypatch):
    calls = []
    _patch(monkeypatch, calls, [_item(AZ)])
    out = asyncio.run(rs.search_stac([0, 0, 1, 1], "2024-01-01", "2024-01-31", max_cloud_cover=10))
    assert calls[1]["query"] == {"eo:cloud_cover": {"lt": 10}}
    assert out[0]["assets"]["ndvi"] == AZ                                                # Earth Search: sin firmar


def test_max_cloud_cover_none_no_filtra(monkeypatch):
    calls = []
    _patch(monkeypatch, calls, [])
    asyncio.run(rs.search_stac([0, 0, 1, 1], "2024-01-01", "2024-01-31", max_cloud_cover=None))
    assert "query" not in calls[1]


def test_list_stac_collections_filtra_y_acorta(monkeypatch):
    calls = []
    _patch(monkeypatch, calls)
    todo = asyncio.run(rs.list_stac_collections("planetary-computer"))
    assert [c["id"] for c in todo] == ["modis-13Q1-061", "landsat-c2-l2"] and len(todo[0]["description"]) == 160
    solo = asyncio.run(rs.list_stac_collections("planetary-computer", "landsat"))
    assert [c["id"] for c in solo] == ["landsat-c2-l2"]


def test_search_limita_escenas_y_no_devuelve_miniaturas_ni_metadatos(monkeypatch):
    calls = []
    items = []
    for i in range(5):
        it = _item(AZ)
        it.id = f"i{i}"
        it.assets["rendered_preview"] = SimpleNamespace(href="https://x.test/p.png")
        it.assets["granule_metadata"] = SimpleNamespace(href="https://x.test/m.xml", media_type="application/xml")
        it.assets["B04"] = SimpleNamespace(href="https://x.test/b04.tif", roles=["data"], media_type="image/tiff")
        items.append(it)
    _patch(monkeypatch, calls, items)
    out = asyncio.run(rs.search_stac([0, 0, 1, 1], "2024-01-01", "2024-01-31", limit=3))
    assert len(out) == 3 and calls[1]["max_items"] == 3
    assert "B04" in out[0]["assets"] and "rendered_preview" not in out[0]["assets"]
    assert "granule_metadata" not in out[0]["assets"]
    solo = asyncio.run(rs.search_stac([0, 0, 1, 1], "2024-01-01", "2024-01-31", assets=["b04"]))
    assert list(solo[0]["assets"]) == ["B04"]
    todos = asyncio.run(rs.search_stac([0, 0, 1, 1], "2024-01-01", "2024-01-31", assets=["*"]))
    assert "granule_metadata" in todos[0]["assets"]
