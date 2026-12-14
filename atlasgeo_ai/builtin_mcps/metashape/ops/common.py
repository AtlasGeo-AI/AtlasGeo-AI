"""Validaciones compartidas por las tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.session import jobs, manager
from atlasgeo_ai.core.config_store import AtlasConfig
from atlasgeo_ai.paths import metashape_runtime_dir
from atlasgeo_ai.tools import automatizacion
from atlasgeo_ai.workspaces.pathguard import workspace_containing

QUALITIES = ("low", "medium", "high", "ultra")

# Tiempos maximos (s) de las llamadas sincronas a Metashape; lo largo (etapas, exportaciones) va como job.
TIMEOUT_VENTANA_S = 60      # leer el proyecto abierto en tu ventana
TIMEOUT_CORTO_S = 120       # comprobar Metashape, crear un proyecto
TIMEOUT_INFO_S = 180        # resumen del proyecto (puede abrir un headless)
TIMEOUT_LARGO_S = 600       # abrir un proyecto, calcular la calidad


def where(target: str, project: str | None, needs_project: bool = True) -> tuple[str | None, dict[str, Any] | None]:
    """Destino real ('live' | 'headless') y error si el pedido no se puede atender ahi.

    En headless no hay ventana con un proyecto abierto: hace falta `project` (.psx existente)."""
    resolved, err = manager.resolve_target(target)
    if err:
        return None, {"error": err}
    if project and not Path(project).is_file():
        return None, {"error": f"No existe el proyecto {project}."}
    if needs_project and resolved == "headless" and not project:
        return None, {"error": "Indica project (ruta al .psx): sin tu ventana de Metashape conectada se trabaja "
                               "headless sobre un proyecto guardado."}
    return resolved, None


def workspace_epsg(*paths: str | None) -> int | None:
    """EPSG de trabajo (UTM) del workspace que contiene alguna de las rutas, o None.

    Las fotos de dron traen el GPS en WGS84 geografico y Metashape pasa el chunk a ese CRS al cargarlas: sin un
    CRS proyectado el DEM y el ortomosaico salen en grados."""
    for path in paths:
        name = workspace_containing(path) if path else None
        if not name:
            continue
        try:
            entry = AtlasConfig().list_workspaces().get(name) or {}
            epsg = int(entry.get("epsg") or 0)
        except (TypeError, ValueError):
            continue
        if epsg:
            return epsg
    return None


def workspace_fotogrametria(*paths: str | None) -> dict[str, Any]:
    """Configuracion de fotogrametria del workspace que contiene alguna de las rutas (altura de las fotos del dron,
    geoide, calibracion fija); los valores por defecto si no esta en un workspace. Lo pedido en el chat manda."""
    for path in paths:
        if not path:
            continue
        try:
            cfg = automatizacion.for_path(path)
        except (KeyError, OSError):
            cfg = None
        if cfg:
            return cfg["fotogrametria"]
    return dict(automatizacion.FOTO_DEFAULTS)


def job_root(project: str | None, dest: str | None = None) -> Path:
    """Carpeta donde va `_atlasgeo_jobs/<id>/`: junto al .psx del pedido o, en tu ventana, junto al .psx abierto.

    Solo si tu proyecto aun no esta guardado (o la ventana esta ocupada con otro job) se usa el perfil."""
    if project:
        return Path(project).resolve().parent
    if dest == "live" and not jobs.busy_live_job():
        opened = manager.call("project_info", target="live", timeout=TIMEOUT_VENTANA_S).get("project")
        if opened:
            return Path(opened).resolve().parent
    return metashape_runtime_dir()
