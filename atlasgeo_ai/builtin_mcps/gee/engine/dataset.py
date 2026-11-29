"""Colecciones de cualquier id de Earth Engine a partir de su ficha del catalogo (gee_catalog): filtro, mascara de
nubes, reflectancia, bandas por rol espectral e indices. Es la base comun de gee_search, gee_timeseries y de los
helpers `gee.*` de gee_run_code."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

from atlasgeo_ai.tools import gee_catalog, gee_recipes
from atlasgeo_ai.tools.gee_recipes import INDICES

ORBIT_PROPERTY = "orbitProperties_pass"
IMAGE_TYPES = ("image", "image_collection")
_ID_LITERAL = re.compile(r"['\"]([A-Za-z0-9_\-]+(?:/[A-Za-z0-9_.\-]+)+)['\"]")  # 'COPERNICUS/S2_SR_HARMONIZED'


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


def index_image(ee: Any, img: Any, name: str) -> Any:
    """Indice `name` sobre una imagen con bandas de rol (blue, green, red, nir, swir, swir2) en reflectancia."""
    b = img.select
    if name == "savi":
        return (
            b("nir").subtract(b("red")).divide(b("nir").add(b("red")).add(gee_recipes.SAVI_L))
            .multiply(1 + gee_recipes.SAVI_L).rename("savi")
        )
    if name == "evi":
        num = b("nir").subtract(b("red")).multiply(gee_recipes.EVI_G)
        den = (
            b("nir").add(b("red").multiply(gee_recipes.EVI_C1))
            .subtract(b("blue").multiply(gee_recipes.EVI_C2)).add(gee_recipes.EVI_L)
        )
        return num.divide(den).rename("evi")
    if name in INDICES:
        a, c = INDICES[name]
        return img.normalizedDifference([a, c]).rename(name)
    raise ValueError(f"Indice '{name}' no soportado. Disponibles: {', '.join(sorted(INDICES))}.")


def index_error(card: dict[str, Any], name: str) -> str | None:
    if name not in INDICES:
        return f"Indice '{name}' no soportado. Disponibles: {', '.join(sorted(INDICES))}."
    missing = [r for r in INDICES[name] if r not in card.get("roles", {})]
    if missing:
        return f"{card['id']} no tiene bandas para {missing} (las necesita {name}); bandas: {band_names(card)}."
    return None


def band_names(card: dict[str, Any]) -> list[str]:
    return [str(b["name"]) for b in card.get("bands", []) if b.get("name")]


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


def cloud_method(card: dict[str, Any], method: str = "auto") -> tuple[str | None, str | None]:
    """(metodo a usar o None si la coleccion no tiene mascara, error). 'auto' = el por defecto de la ficha."""
    m = str(method or "auto").strip().lower()
    if m not in gee_catalog.CLOUD_METHODS:
        return None, f"method debe ser uno de {', '.join(gee_catalog.CLOUD_METHODS)}."
    if m == "auto":
        return card.get("cloud_method_default"), None
    available = card.get("cloud_methods") or []
    if m not in available:
        return None, f"El metodo '{m}' no esta disponible para {card['id']}; disponibles: {available or 'ninguno'}."
    return m, None


def no_mask_warning(card: dict[str, Any]) -> str:
    return (f"{card['id']} no tiene banda de calidad de nubes: la imagen se uso SIN enmascarar. Revisa las nubes "
            "o elige otra coleccion (gee_catalog muestra `cloud_mask_summary`).")


def mask_clouds(
    ee: Any, img: Any, card: dict[str, Any], method: str = "auto", threshold: float | None = None
) -> Any:
    """Enmascara nube, sombra y cirro con la banda de calidad ('qa') o con Cloud Score+ ('cloudscore', Sentinel-2).
    Sin mascara disponible devuelve la imagen tal cual (quien llama avisa con `no_mask_warning`)."""
    chosen, err = cloud_method(card, method)
    if err:
        raise ValueError(err)
    if chosen == "qa":
        return img.updateMask(cloud_bad(ee, img, card["cloud_mask"]).Not())
    if chosen == "cloudscore":
        cs = gee_catalog.CLOUD_SCORE_PLUS
        limit = cs["clear_threshold"] if threshold is None else float(threshold)
        linked = img.linkCollection(ee.ImageCollection(cs["collection"]), [cs["band"]])
        return img.updateMask(linked.select(cs["band"]).gte(limit))
    return img


def add_roles(ee: Any, img: Any, card: dict[str, Any]) -> Any:
    """Agrega las bandas de rol (red, nir...) en reflectancia; las bandas originales quedan intactas."""
    roles = card.get("roles") or {}
    if not roles:
        return img
    names, real = list(roles), list(roles.values())
    gains = [card["role_scale"][b][0] for b in real]
    offsets = [card["role_scale"][b][1] for b in real]
    scaled = img.select(real).multiply(ee.Image.constant(gains)).add(ee.Image.constant(offsets)).rename(names)
    return img.addBands(scaled, None, True)


def to_reflectance(ee: Any, img: Any, card: dict[str, Any]) -> Any:
    """Aplica escala y offset del catalogo a las bandas que los declaran (mismos nombres)."""
    bands = [b for b in card.get("bands", []) if b.get("scale") is not None or b.get("offset") is not None]
    if not bands:
        return img
    names = [b["name"] for b in bands]
    gains = [float(b.get("scale", 1.0)) for b in bands]
    offsets = [float(b.get("offset", 0.0)) for b in bands]
    scaled = img.select(names).multiply(ee.Image.constant(gains)).add(ee.Image.constant(offsets)).rename(names)
    return img.addBands(scaled, None, True)


def cloud_method_ok(card: dict[str, Any], method: str) -> None:
    """Valida el metodo en el cliente (dentro de un .map() el error de Python no llegaria claro)."""
    err = cloud_method(card, method)[1]
    if err:
        raise ValueError(err)


def prepare(
    ee: Any, img: Any, card: dict[str, Any], masked: bool = True, method: str = "auto",
    threshold: float | None = None,
) -> Any:
    """Mascara de nubes (si se pide y la coleccion la tiene) + bandas de rol en reflectancia."""
    return add_roles(ee, mask_clouds(ee, img, card, method, threshold) if masked else img, card)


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


HELPER_NAMES = ("card", "collection", "mask_clouds", "add_roles", "to_reflectance", "index", "export", "warnings")


class GeeHelpers(SimpleNamespace):
    """Objeto `gee` de gee_run_code. Un nombre que no existe (p. ej. gee.Image, confusion con `ee`) explica cual usar."""

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(
            f"gee.{name} no existe: `gee` solo tiene {', '.join(HELPER_NAMES)}. Para la API de Earth Engine usa "
            f"ee.{name}."
        )


def helpers(ee: Any, aoi: Any, export: Any = None) -> GeeHelpers:
    """Objeto `gee` de gee_run_code (Python): las mismas operaciones que usan las tools, para cualquier id.
    `export` es la exportacion de la sesion (engine/exporter.py con el workspace y el AOI ya resueltos)."""
    cards: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    def warn_unmasked(c: dict[str, Any], method: str) -> None:
        if c.get("optical") and cloud_method(c, method)[0] is None and no_mask_warning(c) not in warnings:
            warnings.append(no_mask_warning(c))

    def masked(img: Any, collection_id: str, method: str = "auto", threshold: float | None = None) -> Any:
        c = card(collection_id)
        warn_unmasked(c, method)
        return mask_clouds(ee, img, c, method, threshold)

    def card(collection_id: str) -> dict[str, Any]:
        if collection_id not in cards:
            found, err = resolve_card(ee, collection_id)
            if err:
                raise ValueError(err)
            cards[collection_id] = found
        return cards[collection_id]

    def load(
        collection_id: str,
        date_start: str = "",
        date_end: str = "",
        region: Any = None,
        max_cloud: float | None = None,
        mask_clouds: bool = True,
        scene_ids: list[str] | None = None,
        cloud_method: str = "auto",
        clear_threshold: float | None = None,
    ) -> Any:
        c = card(collection_id)
        if mask_clouds:
            warn_unmasked(c, cloud_method)
            cloud_method_ok(c, cloud_method)
        col = collection(ee, c, region if region is not None else aoi, date_start, date_end, max_cloud,
                         scene_ids=scene_ids)
        return col.map(lambda im: prepare(ee, ee.Image(im), c, mask_clouds, cloud_method, clear_threshold))

    return GeeHelpers(
        card=card,
        collection=load,
        warnings=warnings,
        mask_clouds=masked,
        add_roles=lambda img, collection_id: add_roles(ee, img, card(collection_id)),
        to_reflectance=lambda img, collection_id: to_reflectance(ee, img, card(collection_id)),
        index=lambda img, name: index_image(ee, img, name),
        export=export,
    )


def _js_card(card: dict[str, Any]) -> dict[str, Any]:
    """Ficha reducida para Node (viaja por variable de entorno: solo lo que usan los helpers)."""
    rule = card.get("cloud_mask")
    if rule:
        rule = {k: v for k, v in rule.items() if k not in ("description", "unreliable")}
        rule["parts"] = [{k: v for k, v in p.items() if k != "description"} for p in rule.get("parts", [])]
        rule["classes"] = [{"value": c["value"]} for c in rule.get("classes", [])]
    return {
        "id": card["id"],
        "type": card.get("type"),
        "roles": card.get("roles", {}),
        "role_scale": card.get("role_scale", {}),
        "optical": bool(card.get("optical")),
        "cloud_mask": rule,
        "cloud_methods": card.get("cloud_methods", []),
        "cloud_method_default": card.get("cloud_method_default"),
        "cloud_score": gee_catalog.CLOUD_SCORE_PLUS if "cloudscore" in card.get("cloud_methods", []) else None,
        "cloud_property": card.get("cloud_property"),
        "bands": [
            {k: b[k] for k in ("name", "scale", "offset") if k in b} for b in card.get("bands", [])
            if "scale" in b or "offset" in b
        ],
    }


def run_code_cards(ee: Any, code: str, params: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Fichas reducidas de los ids de coleccion que aparecen como texto en el codigo o en `params`: el JavaScript
    corre en Node y no puede consultar el catalogo."""
    found = set(_ID_LITERAL.findall(code or ""))
    found |= {v for v in (params or {}).values() if isinstance(v, str) and "/" in v}
    cards = {}
    for cid in sorted(found):
        card, _ = resolve_card(ee, cid)
        if card:
            cards[cid] = _js_card(card)
    return cards


def index_expressions() -> dict[str, str]:
    """Expresion de cada indice (la misma sintaxis vale en JS y en Python) para los helpers de Node."""
    return {name: gee_recipes.index_expr(name) for name in INDICES}
