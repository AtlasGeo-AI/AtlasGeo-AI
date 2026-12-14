"""Colecciones de cualquier id de Earth Engine a partir de su ficha del catalogo (gee_catalog): filtro, mascara de
nubes, reflectancia y bandas por rol espectral. Es la base comun de gee_search y de los helpers `gee.*` de
gee_run_code. Los indices y analisis no estan aqui: se escriben en el script."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.tools import gee_catalog

ORBIT_PROPERTY = "orbitProperties_pass"
IMAGE_TYPES = ("image", "image_collection")


def geometry(ee: Any, geojson: dict[str, Any]) -> Any:
    """ee.Geometry del AOI (WGS84) con aristas planas, como el rectangulo clasico."""
    return ee.Geometry(geojson, None, False)


def resolve_card(ee: Any, collection_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """Ficha de `collection_id`: catalogo publico o, si no esta, asset propio del usuario (requiere `ee`)."""
    cid = str(collection_id or "").strip()
    if not cid:
        return None, "Indica `collection`: el id de la coleccion de GEE (buscalo con gee_catalog)."
    card = gee_catalog.get_card(cid)
    if card is None and ee is not None:
        try:
            card = gee_catalog.asset_card(cid, ee.data.getAsset(cid))
        except Exception:  # noqa: BLE001 - no existe o no hay permiso: se informa abajo
            card = None
    if card is None:
        return None, f"No encuentro la coleccion '{cid}' en el catalogo de GEE ni entre tus assets. Buscala con gee_catalog."
    if card.get("type") not in IMAGE_TYPES:
        return None, f"'{cid}' es de tipo {card.get('type')}: estas herramientas trabajan con imagenes."
    return card, None


def check_orbit(card: dict[str, Any], orbit_pass: str) -> str | None:
    if orbit_pass and ORBIT_PROPERTY not in card.get("properties", []):
        return f"orbit_pass no aplica a {card['id']}: la coleccion no tiene la propiedad {ORBIT_PROPERTY}."
    return None


def cloud_bad(ee: Any, img: Any, rule: dict[str, Any]) -> Any:
    """Imagen 1/0: pixel con nube, sombra o cirro segun la regla de la ficha."""
    qa = img.select(rule["band"])
    bad = ee.Image.constant(0)
    if rule["kind"] == "classes":
        for c in rule["classes"]:
            bad = bad.Or(qa.eq(c["value"]))
        return bad
    for part in rule["parts"]:
        field = qa.rightShift(part["first_bit"]).bitwiseAnd((1 << part["bit_count"]) - 1)
        for v in part["bad"]:
            bad = bad.Or(field.eq(v))
    return bad


def collection(
    ee: Any,
    card: dict[str, Any],
    geom: Any,
    date_start: str = "",
    date_end: str = "",
    max_cloud: float | None = None,
    orbit_pass: str = "",
    scene_ids: list[str] | None = None,
    best_scene: bool = False,
    require_bands: list[str] | None = None,
) -> Any:
    """Coleccion filtrada por area, fechas, nubes de la escena, orbita y escenas. Una imagen suelta se envuelve."""
    if card.get("type") == "image":
        return ee.ImageCollection([ee.Image(card["id"])])
    col = ee.ImageCollection(card["id"])
    if geom is not None:
        col = col.filterBounds(geom)
    if date_start and date_end:
        col = col.filterDate(date_start, date_end)
    cloud_prop = card.get("cloud_property")
    # Con `scene_ids` las escenas ya las eligio el usuario: el limite de nubes de la escena no debe descartarlas.
    if max_cloud is not None and cloud_prop and not scene_ids:
        col = col.filter(ee.Filter.lt(cloud_prop, max_cloud))
    if orbit_pass:
        col = col.filter(ee.Filter.eq(ORBIT_PROPERTY, orbit_pass))
    for band in require_bands or []:  # colecciones mixtas (p. ej. radar mono y dual): solo las que traen la banda
        col = col.filter(ee.Filter.listContains("system:band_names", band))
    if scene_ids:
        col = col.filter(ee.Filter.inList("system:index", list(scene_ids)))
    if best_scene:
        col = col.sort(cloud_prop).limit(1) if cloud_prop else col.sort("system:time_start", False).limit(1)
    return col


def with_aoi_cloud(ee: Any, card: dict[str, Any], col: Any, geom: Any, max_cloud: float | None) -> Any:
    """Anota `aoi_cloud` (% de pixeles del AOI con nube/sombra/cirro, misma regla que la mascara) y descarta las que
    superan `max_cloud`; las escenas que no tocan el AOI (-1) se descartan."""
    rule = card["cloud_mask"]

    def one(im: Any) -> Any:
        im = ee.Image(im)
        frac = cloud_bad(ee, im, rule).rename("bad").reduceRegion(
            reducer=ee.Reducer.mean(), geometry=geom, scale=60, maxPixels=1e9, bestEffort=True
        )
        pct = ee.Number(ee.Algorithms.If(frac.get("bad"), ee.Number(frac.get("bad")).multiply(100), -1))
        return im.set("aoi_cloud", pct)

    out = col.map(one).filter(ee.Filter.gte("aoi_cloud", 0))
    if max_cloud is not None:
        out = out.filter(ee.Filter.lt("aoi_cloud", max_cloud))
    return out
