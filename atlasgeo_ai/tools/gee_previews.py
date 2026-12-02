# ==============================================================================
# SCRIPT_ID: gee_previews
# DESCRIPTION: Vistas previas de Earth Engine (gee_preview) de un workspace, para que el visor de la WebUI las
#   muestre solas como capas. Solo se guarda la direccion de las teselas (viven en Google y caducan en horas) y su
#   leyenda: nada se descarga. Archivo `<workspace>/.atlasgeo/gee_previews.json`, con las ultimas MAX_PREVIEWS.
# INPUTS: {"workspace": "str", "preview": "dict {name, tile_url, vis, bounds, stats, region}"}
# OUTPUTS: {"previews": "list[dict] vigentes (mas nuevas primero)"}
# DEPENDENCIES: [tools.gee_recipes]
# EPSG_TARGET: 4326 (bounds)
# ==============================================================================

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

PREVIEWS_FILE = "gee_previews.json"
MAX_PREVIEWS = 12                   # las mas recientes; las anteriores se olvidan
TTL_S = 6 * 3600                    # Google caduca las teselas en horas: pasado esto ya no se pintan
STORED_KEYS = ("name", "tile_url", "vis", "bounds", "stats", "region", "source", "native_scale_m")


def _path(workspace: str) -> Path | None:
    from atlasgeo_ai.tools.gee_recipes import _workspace_root

    root = _workspace_root(workspace)
    return root / ".atlasgeo" / PREVIEWS_FILE if root else None


def _read(p: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _write(p: Path, items: list[dict[str, Any]]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")                  # atomico: el visor nunca lee un archivo a medias
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _fresh(items: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    return [d for d in items if now - float(d.get("created") or 0) < TTL_S]


def add(workspace: str, preview: dict[str, Any]) -> str | None:
    """Registra una vista previa en el workspace; devuelve su id (None si no hay workspace registrado)."""
    p = _path(workspace)
    if p is None or not preview.get("tile_url"):
        return None
    now = time.time()
    entry = {"id": uuid.uuid4().hex[:12], "created": now, **{k: preview[k] for k in STORED_KEYS if k in preview}}
    _write(p, [entry, *_fresh(_read(p), now)][:MAX_PREVIEWS])
    return entry["id"]


def list_previews(workspace: str) -> list[dict[str, Any]]:
    """Vistas previas vigentes del workspace (la mas nueva primero)."""
    p = _path(workspace)
    return _fresh(_read(p), time.time()) if p else []


def remove(workspace: str, preview_id: str) -> bool:
    p = _path(workspace)
    if p is None:
        return False
    items = _read(p)
    kept = [d for d in items if d.get("id") != preview_id]
    if len(kept) == len(items):
        return False
    _write(p, kept)
    return True
