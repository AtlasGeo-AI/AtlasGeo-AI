# ==============================================================================
# SCRIPT_ID: gee_previews
# DESCRIPTION: Vistas previas de Earth Engine (gee_preview) de un workspace, para que el visor de la WebUI las
#   muestre solas como capas. Solo se guarda la direccion de las teselas (viven en Google y caducan en horas) y su
#   leyenda: nada se descarga. Archivo `<workspace>/.atlasgeo/gee_previews.json`, con las ultimas MAX_PREVIEWS.
#   Junto a cada una, en `gee_previews/<id>.json`, el grafo de su imagen (la receta de Earth Engine, no pixeles): con
#   el el inspector del visor pide a Google el valor de un pixel.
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

from atlasgeo_ai.paths import workspace_meta_dir

PREVIEWS_FILE = "gee_previews.json"
MAX_PREVIEWS = 12                   # las mas recientes; las anteriores se olvidan
TTL_S = 6 * 3600                    # Google caduca las teselas en horas: pasado esto ya no se pintan
GRAPHS_DIR = "gee_previews"         # grafo de cada vista previa, aparte: el visor sondea la lista cada pocos segundos
STORED_KEYS = ("name", "tile_url", "vis", "bounds", "stats", "region", "source", "native_scale_m")


def _path(workspace: str) -> Path | None:
    from atlasgeo_ai.tools.gee_recipes import _workspace_root

    root = _workspace_root(workspace)
    return workspace_meta_dir(root) / PREVIEWS_FILE if root else None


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
    kept = {d.get("id") for d in items}
    graphs = p.parent / GRAPHS_DIR
    if graphs.is_dir():                                 # el grafo se va con su vista previa
        for f in graphs.glob("*.json"):
            if f.stem not in kept:
                f.unlink(missing_ok=True)


def _fresh(items: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    return [d for d in items if now - float(d.get("created") or 0) < TTL_S]


def add(workspace: str, preview: dict[str, Any], graph: str = "") -> str | None:
    """Registra una vista previa en el workspace; devuelve su id (None si no hay workspace registrado). Una nueva con
    el mismo nombre (el mismo resultado corrido otra vez) reemplaza a la anterior. `graph`: la imagen serializada
    (ee.serializer.toJSON) para el inspector."""
    p = _path(workspace)
    if p is None or not preview.get("tile_url"):
        return None
    now = time.time()
    entry = {"id": uuid.uuid4().hex[:12], "created": now, **{k: preview[k] for k in STORED_KEYS if k in preview}}
    if graph:
        graphs = p.parent / GRAPHS_DIR
        graphs.mkdir(parents=True, exist_ok=True)
        (graphs / f"{entry['id']}.json").write_text(graph, encoding="utf-8")
        entry["inspectable"] = True
    kept = [d for d in _fresh(_read(p), now) if not entry.get("name") or d.get("name") != entry["name"]]
    _write(p, [entry, *kept][:MAX_PREVIEWS])
    return entry["id"]


def list_previews(workspace: str) -> list[dict[str, Any]]:
    """Vistas previas vigentes del workspace (la mas nueva primero), con `expires`: hasta cuando se pintan (epoch)."""
    p = _path(workspace)
    items = _fresh(_read(p), time.time()) if p else []
    return [{**d, "expires": float(d.get("created") or 0) + TTL_S} for d in items]


def find(workspace: str, preview_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """(vista previa vigente, su grafo) por id; (None, None) si no existe o caduco."""
    p = _path(workspace)
    entry = next((d for d in list_previews(workspace) if d.get("id") == preview_id), None) if p else None
    if entry is None:
        return None, None
    try:
        return entry, (p.parent / GRAPHS_DIR / f"{preview_id}.json").read_text(encoding="utf-8")
    except OSError:
        return entry, None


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
