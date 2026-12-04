"""Catalogo buscable de la API de Metashape instalada (clases, metodos con argumentos, propiedades y enums).

Se genera por introspeccion dentro de Metashape (op `introspect`, ~10 s headless) y se guarda en
~/.atlasgeo/cache/metashape/catalog.json; se regenera solo si cambia el ejecutable (actualizacion de Metashape)."""

from __future__ import annotations

import json
import re
import threading
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.jsonio import write_json
from atlasgeo_ai.builtin_mcps.metashape.core import install
from atlasgeo_ai.builtin_mcps.metashape.session import manager
from atlasgeo_ai.paths import metashape_catalog_path

_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {}
_BUILD_TIMEOUT_S = 180.0
_KIND_WEIGHT = {"method": 3, "class": 2, "function": 2, "property": 1, "constant": 0}


def catalog_path():
    return metashape_catalog_path()


def _exe_stamp() -> str | None:
    exe = install.find_exe()
    try:
        return f"{exe}:{exe.stat().st_mtime_ns}" if exe else None
    except OSError:
        return None


def load(refresh: bool = False) -> dict[str, Any]:
    """Catalogo {"version", "entries"} (lo genera si falta, si se pide o si Metashape cambio) o {"error"}."""
    with _LOCK:
        stamp = _exe_stamp()
        if not refresh and _CACHE.get("stamp") == stamp and _CACHE.get("entries"):
            return _CACHE
        if not refresh:
            try:
                data = json.loads(catalog_path().read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("entries") and data.get("stamp") == stamp:
                    _CACHE.clear()
                    _CACHE.update(data)
                    return _CACHE
            except (OSError, ValueError):
                pass
        res = manager.call("introspect", target="headless", timeout=_BUILD_TIMEOUT_S)
        if "error" in res:
            return {"error": f"No se pudo generar el catalogo de la API: {res['error']}"}
        data = {"version": res.get("version"), "stamp": stamp, "entries": res.get("entries") or []}
        write_json(catalog_path(), data)
        _CACHE.clear()
        _CACHE.update(data)
        return _CACHE


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def search(query: str, limit: int = 15, kind: str | None = None) -> dict[str, Any]:
    cat = load()
    if "error" in cat:
        return cat
    words = _tokens(query)
    if not words:
        return {"error": "query vacia (ej. 'orthomosaic', 'reflectance', 'export point cloud')."}
    scored = []
    for e in cat["entries"]:
        if kind and e.get("kind") != kind:
            continue
        name = e["name"].lower()
        text = " ".join([name, e.get("summary", "").lower(), " ".join(a["name"] for a in e.get("args", []))])
        hits = sum(1 for w in words if w in text)
        if not hits:
            continue
        score = hits * 10 + sum(5 for w in words if w in name) + _KIND_WEIGHT.get(e.get("kind"), 0)
        scored.append((score, e))
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    return {"version": cat.get("version"), "count": len(scored),
            "results": [{"name": e["name"], "kind": e.get("kind"), "summary": e.get("summary", "")[:160],
                         **({"signature": e["signature"]} if e.get("signature") else {})}
                        for _, e in scored[:limit]],
            "next_step": "get_metashape_api_details(name) para ver argumentos; call_metashape_method para usarlo."}


def details(name: str) -> dict[str, Any]:
    cat = load()
    if "error" in cat:
        return cat
    key = name.removeprefix("Metashape.").strip()
    entries = cat["entries"]
    hit = next((e for e in entries if e["name"] == key), None) or \
        next((e for e in entries if e["name"].lower() == key.lower()), None)
    if hit is None:
        close = [e["name"] for e in entries if key.lower() in e["name"].lower()][:10]
        return {"error": f"'{name}' no esta en la API de Metashape {cat.get('version')}.", "similar": close}
    out = dict(hit)
    if hit.get("kind") == "class":
        out["members"] = [e["name"].rsplit(".", 1)[-1] for e in entries
                          if e["name"].startswith(hit["name"] + ".") and e["name"].count(".") == hit["name"].count(".") + 1]
    return {"version": cat.get("version"), **out}
