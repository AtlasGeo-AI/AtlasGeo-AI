# ==============================================================================
# SCRIPT_ID: tools_gee_catalog
# DESCRIPTION: Catalogo publico de Earth Engine (STAC) sin sesion de Google: busqueda de colecciones
#   por texto y "ficha" de cada una (bandas, longitud de onda, escala/offset, banda de calidad,
#   propiedad de nubes). De la ficha se derivan, sin tablas por sensor, los roles espectrales
#   (blue, green, red, rededge, nir, swir, swir2) que usan los indices y la regla de mascara de
#   nubes. El indice y las fichas se guardan en ~/.atlasgeo/cache/gee_catalog/.
# INPUTS: {"query": "str (texto en ingles)", "collection_id": "str (id de GEE)"}
# OUTPUTS: {"search": "lista de colecciones", "card": "dict con bandas, roles, mascara y escalas"}
# DEPENDENCIES: [urllib (stdlib)]
# EPSG_TARGET: n/a
# ==============================================================================
"""Catalogo STAC publico de Earth Engine y derivacion de roles espectrales y mascara de nubes."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.paths import gee_catalog_cards_path, gee_catalog_dir, gee_catalog_index_path
from atlasgeo_ai.tools.config_store import atomic_write_text

STAC_BASE = "https://storage.googleapis.com/earthengine-stac/catalog"
STAC_ROOT = f"{STAC_BASE}/catalog.json"
CACHE_TTL_S = 30 * 86_400          # el catalogo publico cambia poco: se reconstruye una vez al mes
CACHE_FORMAT = 2                   # subirlo cuando cambien los campos de la ficha: la cache vieja se rehace
HTTP_TIMEOUT_S = 30.0
FETCH_WORKERS = 16
DESCRIPTION_CHARS = 240
BAND_DESCRIPTION_CHARS = 80
SEARCH_LIMIT_MAX = 50

# Rol espectral -> (minimo, maximo, centro buscado) en micrometros. Entre varias bandas del rango gana la de menor
# tamano de pixel y, a igualdad, la mas cercana al centro (S2: B8 de 10 m sobre B8A de 20 m).
ROLE_WINDOWS: dict[str, tuple[float, float, float]] = {
    "blue": (0.45, 0.52, 0.48),
    "green": (0.52, 0.60, 0.56),
    "red": (0.62, 0.70, 0.66),
    "rededge": (0.69, 0.75, 0.705),
    "nir": (0.76, 0.90, 0.842),
    "swir": (1.55, 1.75, 1.61),
    "swir2": (2.08, 2.35, 2.2),
}
OPTICAL_ROLES = ("red", "nir")     # con estas dos la coleccion se trata como optica (admite indices)
# Respaldo para colecciones sin longitud de onda en el catalogo (p. ej. HLS: "Red", "NIR", "SWIR1"): el rol se lee de
# una descripcion CORTA de la banda, para no confundirlo con frases como "green vegetation fraction".
ROLE_NAMES: dict[str, re.Pattern[str]] = {
    "blue": re.compile(r"^(band \d+ )?\(?blue\)?$", re.IGNORECASE),
    "green": re.compile(r"^(band \d+ )?\(?green\)?$", re.IGNORECASE),
    "red": re.compile(r"^(band \d+ )?\(?red\)?$", re.IGNORECASE),
    "rededge": re.compile(r"^red[ -]?edge ?1?$", re.IGNORECASE),
    "nir": re.compile(r"^(nir|near[ -]infrared)( narrow)?$", re.IGNORECASE),
    "swir": re.compile(r"^swir[ -]?1?$|^shortwave infrared 1$", re.IGNORECASE),
    "swir2": re.compile(r"^swir[ -]?2$|^shortwave infrared 2$", re.IGNORECASE),
}

# Mascara de nubes: partes de bits o clases cuya descripcion habla de nube, sombra o cirro. Se omiten los niveles
# de confianza de varios bits (duplican las banderas de 1 bit) y las banderas internas; la nieve NO se enmascara.
_CLOUD_WORDS = re.compile(r"cloud|shadow|cirrus", re.IGNORECASE)
_SKIP_PART = re.compile(r"probability|internal", re.IGNORECASE)
_LEVEL_PART = re.compile(r"confidence", re.IGNORECASE)
_CLEAR_VALUE = re.compile(r"clear|^none\b|^no\b|not set", re.IGNORECASE)
_WEAK_CLASS = re.compile(r"\blow\b|unclassified|clear|no cloud", re.IGNORECASE)

# Cloud Score+ (Google): puntaje de pixel limpio para cualquier escena de Sentinel-2 (L1C o L2A), enlazado por
# system:index. Umbral 0.6 sobre cs_cdf = el recomendado en la ficha del dataset.
CLOUD_SCORE_PLUS: dict[str, Any] = {
    "collection": "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED",
    "band": "cs_cdf",
    "clear_threshold": 0.6,
}
_CLOUD_SCORE_SOURCES = re.compile(r"^COPERNICUS/S2(_SR)?(_HARMONIZED)?$")
# Bandas de calidad que el propio catalogo declara vacias en un periodo (QA60: 2022-01-25 a 2024-02-28): con otra
# opcion disponible no se eligen por defecto.
_UNRELIABLE_QA = re.compile(r"masked out between", re.IGNORECASE)
CLOUD_METHODS = ("auto", "qa", "cloudscore")

# Propiedad de cada escena con el % de nubes: primero las conocidas, luego cualquier CLOUD*COVER/PERCENTAGE.
_CLOUD_PROPS = ("CLOUDY_PIXEL_PERCENTAGE", "CLOUD_COVER")
_CLOUD_PROP_RE = re.compile(r"^CLOUD\w*(COVER|PERCENTAGE)$")
_CLOUD_PROP_SKIP = re.compile(r"LAND|SHADOW|PROBA")

Fetcher = Callable[[str], dict[str, Any]]
_LOCK = threading.Lock()
_MEMORY: dict[str, Any] = {"index": None, "cards": None}


# ------------------------------------------------------------------------------ red y cache


def cache_dir() -> Path:
    return gee_catalog_dir()


def _index_path() -> Path:
    return gee_catalog_index_path()


def _cards_path() -> Path:
    return gee_catalog_cards_path()


def _fetch_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_S) as resp:  # noqa: S310 - URL fija del catalogo publico
        return json.loads(resp.read().decode("utf-8"))


def dataset_url(collection_id: str) -> str:
    """URL de la ficha STAC: <proveedor>/<id con '/' cambiadas por '_'>.json (convencion del catalogo)."""
    cid = collection_id.strip().strip("/")
    return f"{STAC_BASE}/{cid.split('/')[0]}/{cid.replace('/', '_')}.json"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False))


# ------------------------------------------------------------------------------ derivacion (pura)


def _gsd(band: dict[str, Any]) -> float | None:
    g = band.get("gsd")
    if isinstance(g, list):
        g = g[0] if g else None
    try:
        return float(g) if g is not None else None
    except (TypeError, ValueError):
        return None


def _finest(bands: list[dict[str, Any]], target: float | None = None) -> dict[str, Any]:
    def key(b: dict[str, Any]) -> tuple[float, float]:
        gsd = _gsd(b)
        dist = abs(float(b["center_wavelength"]) - target) if target is not None else 0.0
        return (gsd if gsd is not None else float("inf"), dist)

    return min(bands, key=key)


def spectral_roles(bands: list[dict[str, Any]]) -> dict[str, str]:
    """Rol espectral -> nombre de banda, por longitud de onda central o, si el catalogo no la trae, por el nombre
    corto de la banda."""
    roles: dict[str, str] = {}
    for role, (lo, hi, target) in ROLE_WINDOWS.items():
        cands = [
            b for b in bands
            if isinstance(b.get("center_wavelength"), (int, float)) and lo <= float(b["center_wavelength"]) <= hi
        ]
        if cands:
            roles[role] = str(_finest(cands, target)["name"])
            continue
        named = [b for b in bands if ROLE_NAMES[role].match(str(b.get("description") or "").strip())]
        if named:
            roles[role] = str(_finest(named)["name"])
    return roles


def _bad_values(part: dict[str, Any]) -> list[int]:
    values = part.get("values")
    if not values:
        return [1] if int(part.get("bit_count", 1)) == 1 else []
    return [int(v["value"]) for v in values if not _CLEAR_VALUE.search(str(v.get("description", "")))]


def _bits_rule(band: dict[str, Any]) -> dict[str, Any] | None:
    parts = []
    for part in (band.get("gee:bitmask") or {}).get("bitmask_parts", []):
        desc = str(part.get("description", ""))
        level = _LEVEL_PART.search(desc) and int(part.get("bit_count", 1)) > 1
        if not _CLOUD_WORDS.search(desc) or _SKIP_PART.search(desc) or level:
            continue
        bad = _bad_values(part)
        if bad:
            parts.append({"first_bit": int(part["first_bit"]), "bit_count": int(part.get("bit_count", 1)),
                          "bad": bad, "description": desc})
    if not parts:
        return None
    return {"band": band["name"], "kind": "bits", "parts": parts, "_detail": len(band["gee:bitmask"]["bitmask_parts"]),
            "unreliable": bool(_UNRELIABLE_QA.search(str(band.get("description", ""))))}


def _classes_rule(band: dict[str, Any]) -> dict[str, Any] | None:
    bad = [
        {"value": int(c["value"]), "description": str(c.get("description", ""))}
        for c in band.get("gee:classes") or []
        if _CLOUD_WORDS.search(str(c.get("description", ""))) and not _WEAK_CLASS.search(str(c.get("description", "")))
    ]
    if not bad:
        return None
    return {"band": band["name"], "kind": "classes", "classes": bad, "_detail": len(band["gee:classes"]),
            "unreliable": bool(_UNRELIABLE_QA.search(str(band.get("description", ""))))}


def cloud_mask_rule(bands: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Regla de mascara de la banda de calidad con mas banderas de nube/sombra/cirro; a igualdad, la banda de
    calidad mas detallada (Landsat 7: QA_PIXEL de CFMASK sobre SR_CLOUD_QA). None si no hay ninguna."""
    rules = [r for b in bands for r in (_bits_rule(b), _classes_rule(b)) if r]
    if not rules:
        return None
    best = max(rules, key=lambda r: (len(r.get("parts") or r.get("classes") or []), r["_detail"]))
    return {k: v for k, v in best.items() if k != "_detail"}


def cloud_methods(collection_id: str, rule: dict[str, Any] | None) -> tuple[list[str], str | None]:
    """(metodos disponibles, metodo por defecto). 'qa' = banda de calidad de la coleccion; 'cloudscore' =
    Cloud Score+ (solo Sentinel-2). Por defecto la banda de calidad, salvo que el catalogo la declare incompleta."""
    methods = (["qa"] if rule else []) + (["cloudscore"] if _CLOUD_SCORE_SOURCES.match(collection_id or "") else [])
    if not methods:
        return [], None
    if "cloudscore" in methods and (not rule or rule.get("unreliable")):
        return methods, "cloudscore"
    return methods, methods[0]


def cloud_mask_summary(rule: dict[str, Any] | None, methods: list[str], default: str | None) -> str:
    """Que se enmascara, en una frase, para revisarlo antes de procesar."""
    if not methods:
        return "Sin mascara de nubes: la coleccion no tiene banda de calidad; mask_clouds devuelve la imagen tal cual."
    parts = []
    if rule:
        if rule["kind"] == "classes":
            what = ", ".join(f"{c['value']} {c['description']}" for c in rule["classes"])
            parts.append(f"qa: banda {rule['band']}, clases {what}")
        else:
            what = ", ".join(f"bits {p['first_bit']}-{p['first_bit'] + p['bit_count'] - 1} {p['description']} "
                             f"= {p['bad']}" if p["bit_count"] > 1 else f"bit {p['first_bit']} {p['description']}"
                             for p in rule["parts"])
            parts.append(f"qa: banda {rule['band']}, {what}" + (" (incompleta en un periodo)" if rule.get("unreliable") else ""))
    if "cloudscore" in methods:
        cs = CLOUD_SCORE_PLUS
        parts.append(f"cloudscore: Cloud Score+ ({cs['band']} < {cs['clear_threshold']} se enmascara)")
    return f"Por defecto '{default}'. " + "; ".join(parts) + ". La nieve no se enmascara."


def cloud_property(schema: list[dict[str, Any]]) -> str | None:
    names = [str(s.get("name", "")) for s in schema or []]
    for known in _CLOUD_PROPS:
        if known in names:
            return known
    return next((n for n in names if _CLOUD_PROP_RE.match(n) and not _CLOUD_PROP_SKIP.search(n)), None)


def _band_view(band: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"name": band.get("name")}
    if isinstance(band.get("center_wavelength"), (int, float)):
        out["wavelength_um"] = band["center_wavelength"]
    for key, field in (("gee:scale", "scale"), ("gee:offset", "offset")):
        if band.get(key) is not None:
            out[field] = band[key]
    if _gsd(band) is not None:
        out["gsd_m"] = _gsd(band)
    if band.get("gee:units"):
        out["units"] = band["gee:units"]
    if band.get("description"):
        out["description"] = str(band["description"]).strip()[:BAND_DESCRIPTION_CHARS]
    return out


def card_from_stac(stac: dict[str, Any]) -> dict[str, Any]:
    """Ficha de una coleccion a partir de su JSON STAC."""
    summaries = stac.get("summaries") or {}
    bands = list(summaries.get("eo:bands") or [])
    roles = spectral_roles(bands)
    by_name = {b.get("name"): b for b in bands}
    scale = {
        band: [float(by_name[band].get("gee:scale", 1.0)), float(by_name[band].get("gee:offset", 0.0))]
        for band in roles.values()
    }
    interval = ((stac.get("extent") or {}).get("temporal") or {}).get("interval") or [[None, None]]
    gsds = [g for g in (_gsd(by_name[b]) for b in roles.values()) if g] or [g for g in map(_gsd, bands) if g]
    rule = cloud_mask_rule(bands)
    methods, default = cloud_methods(str(stac.get("id") or ""), rule)
    return {
        "id": stac.get("id"),
        "title": stac.get("title"),
        "type": stac.get("gee:type"),
        "start": (interval[0][0] or "")[:10] or None,
        "end": (interval[0][1] or "")[:10] or None,
        "deprecated": bool(stac.get("deprecated")),
        "description": str(stac.get("description") or "").strip()[:DESCRIPTION_CHARS],
        "keywords": list(stac.get("keywords") or []),
        "bands": [_band_view(b) for b in bands],
        "roles": roles,
        "role_scale": scale,
        "optical": all(r in roles for r in OPTICAL_ROLES),
        "cloud_mask": rule,
        "cloud_methods": methods,
        "cloud_method_default": default,
        "cloud_mask_summary": cloud_mask_summary(rule, methods, default),
        "cloud_property": cloud_property(summaries.get("gee:schema") or []),
        "properties": [str(s.get("name")) for s in summaries.get("gee:schema") or []],
        "res_m": min(gsds) if gsds else None,
        "source": "catalog",
    }


def asset_card(collection_id: str, asset: dict[str, Any]) -> dict[str, Any]:
    """Ficha minima de un asset propio (ee.data.getAsset): solo nombres de bandas, sin roles ni mascara."""
    return {
        "id": collection_id,
        "title": asset.get("title") or collection_id,
        "type": str(asset.get("type", "")).lower() or None,
        "bands": [{"name": b.get("id")} for b in asset.get("bands") or [] if b.get("id")],
        "roles": {},
        "role_scale": {},
        "optical": False,
        "cloud_mask": None,
        "cloud_methods": [],
        "cloud_method_default": None,
        "cloud_mask_summary": cloud_mask_summary(None, [], None),
        "cloud_property": None,
        "properties": [],
        "res_m": None,
        "source": "asset",
    }


def _search_entry(card: dict[str, Any]) -> dict[str, Any]:
    return {k: card.get(k) for k in ("id", "title", "type", "start", "end", "deprecated", "keywords", "description")}


# ------------------------------------------------------------------------------ indice y fichas


def _fresh(data: dict[str, Any] | None) -> bool:
    return (
        bool(data) and data.get("format") == CACHE_FORMAT and time.time() - float(data.get("built", 0)) < CACHE_TTL_S
    )


def build_index(fetch: Fetcher | None = None) -> dict[str, Any]:
    """Recorre el catalogo (proveedores -> colecciones) y guarda el indice de busqueda y todas las fichas."""
    fetch = fetch or _fetch_json
    root = fetch(STAC_ROOT)
    providers = [link["href"] for link in root.get("links", []) if link.get("rel") == "child"]

    def safe(url: str) -> dict[str, Any] | None:
        try:
            return fetch(url)
        except (OSError, ValueError, urllib.error.URLError):
            return None

    with ThreadPoolExecutor(FETCH_WORKERS) as pool:
        catalogs = [c for c in pool.map(safe, providers) if c]
        urls = [link["href"] for c in catalogs for link in c.get("links", []) if link.get("rel") == "child"]
        stacs = [s for s in pool.map(safe, urls) if s and s.get("id")]
    cards = {s["id"]: card_from_stac(s) for s in stacs}
    now = time.time()
    index = {"format": CACHE_FORMAT, "built": now, "entries": [_search_entry(c) for c in cards.values()]}
    _write_json(_index_path(), index)
    store = {"format": CACHE_FORMAT, "built": now, "cards": cards}
    _write_json(_cards_path(), store)
    with _LOCK:
        _MEMORY["index"], _MEMORY["cards"] = index, store
    return index


def _load_index(fetch: Fetcher | None = None) -> dict[str, Any]:
    with _LOCK:
        mem = _MEMORY["index"]
    if _fresh(mem):
        return mem
    disk = _read_json(_index_path())
    if _fresh(disk):
        with _LOCK:
            _MEMORY["index"] = disk
        return disk
    return build_index(fetch)


def _cards() -> dict[str, Any]:
    with _LOCK:
        mem = _MEMORY["cards"]
    if mem is None:
        mem = _read_json(_cards_path()) or {}
        if mem.get("format") != CACHE_FORMAT:
            mem = {"format": CACHE_FORMAT, "built": 0, "cards": {}}
        with _LOCK:
            _MEMORY["cards"] = mem
    return mem


def get_card(collection_id: str, fetch: Fetcher | None = None) -> dict[str, Any] | None:
    """Ficha de una coleccion del catalogo publico (cache; si no esta, se baja su JSON). None si no existe."""
    cid = str(collection_id or "").strip()
    if not cid:
        return None
    store = _cards()
    cached = store["cards"].get(cid)
    fetched_at = store.get("fetched", {}).get(cid, store.get("built", 0))
    if cached and time.time() - float(fetched_at) < CACHE_TTL_S:
        return cached
    try:
        stac = (fetch or _fetch_json)(dataset_url(cid))
    except (OSError, ValueError, urllib.error.URLError):
        return cached
    if stac.get("id") != cid:
        return cached
    card = card_from_stac(stac)
    with _LOCK:
        store["cards"][cid] = card
        store.setdefault("fetched", {})[cid] = time.time()
        _write_json(_cards_path(), store)
    return card


def search(query: str, *, kind: str = "", limit: int = 20, fetch: Fetcher | None = None) -> list[dict[str, Any]]:
    """Colecciones cuyo id, titulo, palabras clave o descripcion contienen TODAS las palabras de `query`."""
    words = [w for w in re.split(r"\s+", str(query or "").lower()) if w]
    kind = str(kind or "").strip().lower()
    limit = max(1, min(int(limit or 20), SEARCH_LIMIT_MAX))
    scored = []
    for e in _load_index(fetch)["entries"]:
        if kind and e.get("type") != kind:
            continue
        fields = (
            (3, str(e.get("id") or "").lower()),
            (2, str(e.get("title") or "").lower()),
            (2, " ".join(e.get("keywords") or []).lower()),
            (1, str(e.get("description") or "").lower()),
        )
        score = 0
        for w in words:
            hit = sum(weight for weight, text in fields if w in text)
            if not hit:
                break
            score += hit
        else:
            scored.append((bool(e.get("deprecated")), -score, str(e.get("id")), e))
    scored.sort(key=lambda t: t[:3])
    return [{k: v for k, v in e.items() if k != "keywords"} for *_, e in scored[:limit]]
