"""Resolucion del area de trabajo (archivo local, asset de GEE o bbox) y del workspace de salida."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import ee_session
from atlasgeo_ai.builtin_mcps.gee.engine.inputs import _check_bbox
from atlasgeo_ai.builtin_mcps.gee.engine.logger import log
from atlasgeo_ai.builtin_mcps.gee.engine.settings import MAX_ASSET_REGION_FEATURES, _EE_ASSET_RE
from atlasgeo_ai.tools import gee_auth, gee_recipes


def _is_ee_asset_id(region: Any) -> bool:
    """`region` es el ID de una tabla de GEE (no un archivo local ni un GeoJSON en texto)."""
    txt = str(region or "").strip()
    return bool(_EE_ASSET_RE.match(txt)) and not Path(txt).expanduser().exists()


def _region_from_asset(asset_id: str, region_filter: str = "") -> dict[str, Any]:
    """AOI desde un FeatureCollection de tu cuenta de GEE: se leen sus poligonos (con `region_filter` como en
    un archivo local) y pasan por el mismo load_region (WGS84, union, simplificado)."""
    ee, err = ee_session._get_ee()
    if err:
        raise ValueError(err)
    try:
        fc = ee.FeatureCollection(asset_id)
        data = fc.limit(MAX_ASSET_REGION_FEATURES).getInfo() or {}
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"no pude leer el asset '{asset_id}': {gee_auth._explain(str(exc))}") from exc
    feats = [f for f in (data.get("features") or []) if f.get("geometry")]
    needle = (region_filter or "").strip().lower()
    if needle:
        feats = [f for f in feats if any(needle in str(v).lower() for v in (f.get("properties") or {}).values())]
        if not feats:
            raise ValueError(f"ningun poligono del asset contiene '{region_filter}'")
    if not feats:
        raise ValueError(f"el asset '{asset_id}' no tiene geometrias (¿es una tabla de poligonos?)")
    info = gee_recipes.load_region(json.dumps({"type": "FeatureCollection", "features": feats}))
    info["name"] = asset_id.rsplit("/", 1)[-1]
    info["source"] = asset_id
    return info


def _resolve_region(
    bbox: Any, region: str, region_filter: str
) -> tuple[dict[str, Any] | None, str | None]:
    """Region de trabajo: poligono de un archivo local, un asset de GEE (`projects/.../assets/...`,
    `users/...`) o un rectangulo (`bbox`)."""
    if region and str(region).strip():
        try:
            if _is_ee_asset_id(region):
                return _region_from_asset(str(region).strip(), region_filter), None
            r = gee_recipes.load_region(str(region), region_filter)
        except Exception as exc:  # noqa: BLE001
            return None, f"Region no valida: {exc}"
        return r, None
    err = _check_bbox(bbox)
    if err:
        return None, err
    box = [float(v) for v in bbox]
    return {
        "geometry": gee_recipes.bbox_geometry(box),
        "bbox": box,
        "name": "",
        "features": 1,
        "vertices": 5,
        "simplified": False,
        "area_km2": None,
        "columns": [],
    }, None


def _workspace_target(region: str, workspace: str = "") -> tuple[str, Path] | None:
    """(nombre, raiz) del workspace donde guardar el resultado: el de la sesion (`workspace`, que el gateway
    pasa solo) o, si no, el que contiene el AOI (`region`). Nunca el de otra sesion/WebUI. None si no hay."""
    try:
        from atlasgeo_ai.gateway.pathguard import workspace_containing
        from atlasgeo_ai.tools.config_store import AtlasConfig

        name = (workspace or "").strip()
        if not name and region and not str(region).lstrip().startswith("{"):
            name = workspace_containing(str(region)) or ""
        entry = AtlasConfig().list_workspaces().get(name) if name else None
        raw = str((entry or {}).get("path") or "").strip()
        return (name, Path(raw)) if raw else None
    except Exception as exc:  # noqa: BLE001 - sin workspace se usa la carpeta del perfil
        log.warning(f"[gee] no se pudo resolver el workspace de salida: {exc}")
        return None
