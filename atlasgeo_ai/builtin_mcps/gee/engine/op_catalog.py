"""Logica de gee_catalog."""

from __future__ import annotations

import urllib.error
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import dataset, ee_session
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.tools import gee_catalog

KINDS = ("image", "image_collection", "table")


def _catalog_impl(query: str, collection: str, kind: str, limit: int) -> dict[str, Any]:
    kind = (kind or "").strip().lower()
    if kind and kind not in KINDS:
        return {"error": f"kind debe ser {', '.join(KINDS)} o vacio."}
    collection = (collection or "").strip()
    if collection:
        card = gee_catalog.get_card(collection)
        if card is None:  # puede ser un asset propio: eso si requiere la sesion de Google
            ee, _ = ee_session._get_ee()
            card, err = dataset.resolve_card(ee, collection)
            if err:
                return {"error": err}
        return {"card": card}
    if not (query or "").strip():
        return {"error": "Indica `query` (palabras en ingles) para buscar o `collection` (un id) para ver su ficha."}
    try:
        found = gee_catalog.search(query, kind=kind, limit=limit)
    except (OSError, ValueError, urllib.error.URLError) as exc:
        log.error(f"[gee] gee_catalog fallo: {exc}")
        return {"error": f"No pude leer el catalogo publico de Earth Engine ({exc}). Revisa la conexion a internet."}
    return {
        "query": query,
        "count": len(found),
        "collections": found,
        "next_step": "Pide la ficha de la elegida con gee_catalog(collection=<id>) antes de usarla.",
    }
