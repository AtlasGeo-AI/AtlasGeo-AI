# ==============================================================================
# SCRIPT_ID: tools_gee_assets
# DESCRIPTION: Lista los assets que el usuario tiene en su cuenta/proyecto de Google Earth Engine
#   (imagenes, colecciones, tablas, carpetas) para elegirlos como entrada: los usan el MCP de GEE
#   (`gee_list_assets`) y la WebUI (vista Earth Engine). Solo lee metadatos; no descarga ni modifica nada.
#   Los scripts del Code Editor NO se listan: Earth Engine no los expone en su API (viven en un
#   repositorio git de Google), asi que la WebUI muestra los scripts que AtlasGeo guarda en el perfil.
# INPUTS: {"parent": "str id de carpeta/coleccion (vacio = raices del usuario)", "limit": "int"}
# OUTPUTS: {"assets": "list[{id, type, name, updated}]", "roots": "list[str]", "truncated": "bool"}
# DEPENDENCIES: [earthengine-api]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

MAX_ASSETS = 500
MAX_DEPTH = 2          # raiz -> carpeta -> carpeta: suficiente para ver el contenido sin recorrer todo el arbol
PAGE = 200
ASSET_TYPES = {
    "IMAGE": "Imagen", "IMAGE_COLLECTION": "Coleccion de imagenes", "TABLE": "Tabla/vector",
    "FOLDER": "Carpeta", "FEATURE_VIEW": "Vista de vectores", "CLASSIFIER": "Clasificador",
}
LEAF_USABLE = {"IMAGE", "IMAGE_COLLECTION", "TABLE"}


def roots(ee: Any, project: str) -> list[str]:
    """Raices a explorar: el proyecto activo y, si existen, las del usuario (cuentas legacy `users/...`)."""
    out = [f"projects/{project}/assets"] if project else []
    try:
        for r in ee.data.getAssetRoots() or []:
            rid = str(r.get("id") or "")
            if rid and rid not in out:
                out.append(rid)
    except Exception:  # noqa: BLE001 - algunas cuentas no tienen raices legacy
        log.debug("algunas cuentas no tienen raices legacy", exc_info=True)
    return out


def _children(ee: Any, parent: str, budget: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    token = ""
    while len(rows) < budget:
        params: dict[str, Any] = {"parent": parent, "pageSize": min(PAGE, budget - len(rows))}
        if token:
            params["pageToken"] = token
        res = ee.data.listAssets(params) or {}
        rows += res.get("assets") or []
        token = res.get("nextPageToken") or ""
        if not token:
            break
    return rows


def _row(a: dict[str, Any]) -> dict[str, Any]:
    t = str(a.get("type") or "").upper()
    ident = str(a.get("id") or a.get("name") or "")
    return {
        "id": ident,
        "type": t,
        "kind": ASSET_TYPES.get(t, t.title()),
        "name": ident.rsplit("/", 1)[-1],
        "updated": str(a.get("updateTime") or "")[:19],
        "usable": t in LEAF_USABLE,       # imagen/coleccion/tabla: se puede pasar como sensor='asset:<id>'
    }


def list_assets(ee: Any, project: str, parent: str = "", limit: int = 200) -> dict[str, Any]:
    """Assets del usuario. Sin `parent` explora sus raices (2 niveles de carpetas); con `parent` solo ese nivel."""
    try:
        cap = max(1, min(int(limit), MAX_ASSETS))
    except (TypeError, ValueError):
        cap = 200
    parent = (parent or "").strip()
    start = [parent] if parent else roots(ee, project)
    if not start:
        return {"error": "No hay proyecto de Earth Engine: elige uno en la vista Earth Engine de la WebUI."}
    found: list[dict[str, Any]] = []
    errors: list[str] = []
    queue = [(r, 0) for r in start]
    while queue and len(found) < cap:
        node, depth = queue.pop(0)
        try:
            kids = _children(ee, node, cap - len(found))
        except Exception as exc:  # noqa: BLE001 - una raiz sin permisos no debe tapar las demas
            errors.append(f"{node}: {exc}")
            continue
        for a in kids:
            row = _row(a)
            found.append(row)
            if row["type"] == "FOLDER" and depth + 1 < MAX_DEPTH and not parent:
                queue.append((row["id"], depth + 1))
            if len(found) >= cap:
                break
    out: dict[str, Any] = {"assets": found, "roots": start, "count": len(found),
                           "truncated": bool(queue) or len(found) >= cap}
    if errors and not found:
        out["error"] = "No se pudieron leer los assets: " + errors[0]
    elif errors:
        out["warnings"] = errors[:3]
    return out
