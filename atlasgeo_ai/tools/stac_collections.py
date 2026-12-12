# ==============================================================================
# SCRIPT_ID: stac_collections
# DESCRIPTION: Colecciones de los catalogos STAC publicos (earth-search de AWS y Planetary Computer) para el
#   buscador del editor de workflows: se leen una vez y se guardan en ~/.atlasgeo/cache/stac_collections.json
#   (una semana). Cada coleccion dice en que catalogo esta, asi la caja se configura sola con su `stac_url`.
# INPUTS: {"query": "str texto a buscar"}
# OUTPUTS: {"items": "list[{id, title, description, group, set}]"}
# DEPENDENCIES: [pystac-client]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.remote_sensing.catalog import DEFAULT_STAC_URL, PLANETARY_STAC_URL
from atlasgeo_ai.paths import stac_assets_cache_path, stac_collections_cache_path

# Alias que entiende el servidor remote_sensing (`stac_url`) y nombre para mostrar de cada catalogo.
CATALOGS = (("earth-search", "earth-search (AWS)", DEFAULT_STAC_URL),
            ("planetary-computer", "Planetary Computer", PLANETARY_STAC_URL))
# En earth-search estas colecciones estan en buckets de AWS de pago por descarga: sin cuenta de AWS fallan. En el
# buscador va primero la copia gratuita de Planetary Computer y la de AWS lo avisa.
AWS_REQUESTER_PAYS = frozenset({"landsat-c2-l2", "sentinel-1-grd", "sentinel-2-l1c"})
AWS_PAYS_NOTE = "Descarga de pago en AWS: usa la de Planetary Computer"
CACHE_TTL_S = 7 * 24 * 3600
STAC_TIMEOUT_S = 30
LOOKUP_LIMIT = 30
DESCRIPTION_CHARS = 120


def _cache_path() -> Path:
    return stac_collections_cache_path()


def _fetch() -> list[dict[str, Any]]:
    import pystac_client

    rows: list[dict[str, Any]] = []
    for alias, label, url in CATALOGS:
        try:
            client = pystac_client.Client.open(url, timeout=STAC_TIMEOUT_S)
            for col in client.get_collections():
                rows.append({"id": col.id, "title": col.title or col.id, "catalog": alias, "catalog_label": label,
                             "description": " ".join((col.description or "").split())[:DESCRIPTION_CHARS]})
        except Exception:  # noqa: BLE001 - un catalogo caido no impide listar el otro
            continue
    return rows


def collections() -> tuple[list[dict[str, Any]], str]:
    """(colecciones, aviso). Usa la cache si tiene menos de una semana; si no hay red, la cache vieja."""
    path = _cache_path()
    cached: list[dict[str, Any]] = []
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            cached = data.get("collections") or []
            if time.time() - float(data.get("saved_at") or 0) < CACHE_TTL_S and cached:
                return cached, ""
        except (OSError, ValueError):
            cached = []
    try:
        fresh = _fetch()
    except ImportError:
        return cached, "Falta el extra de teledeteccion (atlasgeo install extras remote_sensing)."
    if not fresh:
        return cached, "No pude leer los catalogos STAC: revisa internet." if not cached else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"saved_at": time.time(), "collections": fresh}, ensure_ascii=False), encoding="utf-8")
    return fresh, ""


def _score(words: list[str], col: dict[str, Any]) -> int:
    """Palabras completas en el id o el titulo primero ('sentinel 2' antes que Sentinel-5P)."""
    text = f"{col['id']} {col['title']}".lower()
    return sum(1 for w in words if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text))


def _pays(col: dict[str, Any]) -> bool:
    return col["catalog"] == CATALOGS[0][0] and col["id"] in AWS_REQUESTER_PAYS


def lookup(query: str) -> dict[str, Any]:
    words = str(query or "").lower().split()
    if not words:
        return {"items": [], "message": "Escribe parte del nombre: sentinel, landsat, hls, modis, dem..."}
    cols, note = collections()
    found = [c for c in cols if all(w in f"{c['id']} {c['title']} {c['description']}".lower() for w in words)]
    found.sort(key=lambda c: (-_score(words, c), _pays(c)))
    items = [{"id": c["id"], "title": c["title"], "group": c["catalog_label"], "set": {"stac_url": c["catalog"]},
              "description": AWS_PAYS_NOTE if _pays(c) else c["description"]} for c in found[:LOOKUP_LIMIT]]
    return {"items": items, **({"message": note} if note and not items else {})}


# ----------------------------------------------------------------- bandas (assets) de una coleccion
ASSET_CACHE = "stac_assets.json"
# Lo que no es una banda para trabajar: vistas previas, metadatos y las copias en otro formato (-jp2 de earth-search).
_NOT_DATA_ROLES = {"thumbnail", "overview", "metadata", "visual"}
_DUPLICATE_SUFFIX = "-jp2"


def _is_band(name: str, meta: dict[str, Any]) -> bool:
    roles = set(meta.get("roles") or [])
    return not name.endswith(_DUPLICATE_SUFFIX) and not (roles and roles <= _NOT_DATA_ROLES)


def _assets_cache() -> Path:
    return stac_assets_cache_path()


def _fetch_assets(collection: str) -> list[dict[str, str]] | None:
    """Bandas que publica la coleccion (`item_assets`) en el primer catalogo que la tenga; None si no las publica."""
    import pystac_client

    cols, _ = collections()
    urls = [url for alias, _, url in CATALOGS if any(c["id"] == collection and c["catalog"] == alias for c in cols)]
    for url in urls:
        try:
            col = pystac_client.Client.open(url, timeout=STAC_TIMEOUT_S).get_collection(collection)
        except Exception:  # noqa: BLE001 - se prueba el otro catalogo
            continue
        item_assets = (col.extra_fields or {}).get("item_assets") or {}
        if item_assets:
            return [{"name": name, "title": str((meta or {}).get("title") or "")}
                    for name, meta in item_assets.items() if _is_band(name, meta or {})]
    return None


def assets(collection: str) -> list[dict[str, str]] | None:
    path = _assets_cache()
    try:
        cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        cache = {}
    entry = cache.get(collection) or {}
    if entry and time.time() - float(entry.get("saved_at") or 0) < CACHE_TTL_S:
        return entry.get("assets")
    try:
        found = _fetch_assets(collection)
    except ImportError:
        return entry.get("assets")
    cache[collection] = {"saved_at": time.time(), "assets": found}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return found


def asset_lookup(collection: str, query: str = "") -> dict[str, Any]:
    collection = str(collection or "").strip()
    if not collection:
        return {"items": [], "message": "Elige primero la colección."}
    found = assets(collection)
    if not found:
        return {"items": [], "message": "Esta colección no publica sus bandas: escribe el nombre (p. ej. red, nir)."}
    words = str(query or "").lower().split()
    rows = [a for a in found if all(w in f"{a['name']} {a['title']}".lower() for w in words)]
    return {"items": [{"id": a["name"], "title": a["name"], "description": a["title"], "group": ""}
                      for a in rows[:LOOKUP_LIMIT]]}
