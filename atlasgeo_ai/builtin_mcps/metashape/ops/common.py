"""Validaciones compartidas por las tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.session import jobs, manager

QUALITIES = ("low", "medium", "high", "ultra")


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


def job_root(project: str | None, dest: str | None = None) -> Path:
    """Carpeta donde va `_atlasgeo_jobs/<id>/`: junto al .psx del pedido o, en tu ventana, junto al .psx abierto.

    Solo si tu proyecto aun no esta guardado (o la ventana esta ocupada con otro job) se usa el perfil."""
    from atlasgeo_ai.paths import metashape_dir

    if project:
        return Path(project).resolve().parent
    if dest == "live" and not jobs.busy_live_job():
        opened = manager.call("project_info", target="live", timeout=60).get("project")
        if opened:
            return Path(opened).resolve().parent
    return metashape_dir()
