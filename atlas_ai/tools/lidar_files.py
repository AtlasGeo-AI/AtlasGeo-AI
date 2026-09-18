# ==============================================================================
# SCRIPT_ID: tools_lidar_files
# DESCRIPTION: Inventario de nubes de puntos LiDAR (.las/.laz) de los workspaces
#   registrados (F7), leido de sus catalogos (.atlas/catalog.json) sin volver a
#   escanear el disco. Alimenta el panel LiDAR de la WebUI y la CLI. Tolera
#   catalogos antiguos (anteriores a la categoria `nubes_puntos`, donde estos
#   archivos caian en `otros`).
# INPUTS: {"workspace": "str opcional"}
# OUTPUTS: {"list[dict]": "workspace, nombre, ruta absoluta, tamano"}
# DEPENDENCIES: [tools.config_store, gateway.workspace]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path
from typing import Any

LIDAR_EXTS = (".las", ".laz")


def list_lidar_files(workspace: str | None = None) -> list[dict[str, Any]]:
    from atlas_ai.gateway.workspace import get_catalog
    from atlas_ai.tools.config_store import AtlasConfig

    names = [workspace] if workspace else sorted(AtlasConfig().list_workspaces())
    out: list[dict[str, Any]] = []
    for name in names:
        try:
            data = get_catalog(name)
        except (KeyError, FileNotFoundError, OSError):
            continue
        root = Path(data["path"])
        catalog = data.get("catalog", {})
        files = list(catalog.get("nubes_puntos", []))
        files += [f for f in catalog.get("otros", []) if f["path"].lower().endswith(LIDAR_EXTS)]
        for f in files:
            if not f["path"].lower().endswith(LIDAR_EXTS):
                continue
            out.append({
                "workspace": name,
                "name": Path(f["path"]).name,
                "rel": f["path"],
                "path": str(root / f["path"]),
                "size": f["size"],
            })
    out.sort(key=lambda e: (e["workspace"], e["rel"]))
    return out
