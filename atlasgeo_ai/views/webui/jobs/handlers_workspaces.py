"""Jobs de workspaces y de la Biblioteca global, y sus catalogos para la WebUI."""

from __future__ import annotations

import asyncio
from typing import Any

from atlasgeo_ai.core.config_store import AtlasConfig
from atlasgeo_ai.tools import resources
from atlasgeo_ai.views.webui.jobs.job import Job


async def h_add_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(
        resources.add_workspace, p["name"], p["path"], create=bool(p.get("create", False)),
        utm_zone=str(p.get("utm_zone") or ""), require_utm=True,
    )
    if rep.get("estado") == "no_encontrado":
        raise SystemExit(f"carpeta no encontrada: {rep.get('ruta')}")
    if rep.get("estado") in ("sin_nombre", "utm_requerida", "ruta_no_valida"):
        raise SystemExit(rep.get("detalle") or "datos de workspace no validos")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items()) if v) or "-"
    job.emit("ok", f"Workspace '{rep['workspace']}' escaneado en {rep['path']}")
    job.emit("out", f"Catálogo: {counts}")
    if rep.get("utm_zone"):
        job.emit("out", f"Zona UTM de trabajo: {rep['utm_zone']} (EPSG:{rep.get('epsg')})")


async def h_rescan_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.rescan_workspace, p["name"])
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"workspace '{p['name']}': no registrado")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items()) if v) or "-"
    job.emit("ok", f"Workspace '{p['name']}' re-escaneado")
    job.emit("out", f"Catálogo: {counts}")


async def h_remove_workspace(job: "Job", p: dict[str, Any]) -> None:
    rep = await asyncio.to_thread(resources.remove_workspace, p["name"])
    if rep.get("estado") == "no_registrado":
        raise SystemExit(f"workspace '{p['name']}': no registrado")
    job.emit("ok", f"Workspace '{p['name']}': {rep['estado']}")


async def h_add_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import biblioteca

    nombre = str(p.get("name") or "").strip()
    job.emit("sys", f"Registrando '{nombre}' y escaneando sus archivos (CRS, extension, resolucion)...")
    rep = await asyncio.to_thread(biblioteca.add, nombre, str(p.get("path") or ""), str(p.get("crs") or ""))
    if rep.get("error"):
        raise SystemExit(rep["error"])
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items())) or "-"
    job.emit("ok", f"Carpeta '{nombre}' en la Biblioteca global: {rep['path']}")
    job.emit("out", f"Contenido: {counts} · con datos geograficos: {rep.get('con_geo', 0)}")


async def h_rescan_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import biblioteca

    rep = await asyncio.to_thread(biblioteca.rescan, p["name"])
    if rep.get("error"):
        raise SystemExit(rep["error"])
    counts = ", ".join(f"{k}={v}" for k, v in sorted(rep.get("counts", {}).items())) or "-"
    job.emit("ok", f"'{p['name']}' re-escaneada")
    job.emit("out", f"Contenido: {counts}")


async def h_remove_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    from atlasgeo_ai.tools import biblioteca

    rep = await asyncio.to_thread(biblioteca.remove, p["name"])
    if rep.get("error"):
        raise SystemExit(rep["error"])
    job.emit("ok", f"'{p['name']}' quitada de la Biblioteca (tus archivos siguen intactos)")


async def h_scripts_biblioteca(job: "Job", p: dict[str, Any]) -> None:
    """Marca (o desmarca, con off=1) una carpeta de la Biblioteca como carpeta de scripts."""
    from atlasgeo_ai.tools import biblioteca

    name = None if p.get("off") else p["name"]
    rep = await asyncio.to_thread(biblioteca.set_scripts_folder, name)
    if rep.get("error"):
        raise SystemExit(rep["error"])
    job.emit("ok", f"Carpeta de scripts: '{name}'" if name else "Ya no hay carpeta de scripts")


def _biblioteca_listing() -> list[dict[str, Any]]:
    from atlasgeo_ai.core.config_store import ConfigCorruptError
    from atlasgeo_ai.tools import biblioteca

    try:
        return biblioteca.listing()
    except (OSError, ConfigCorruptError):   # un registro roto no debe tumbar toda la WebUI
        return []


def biblioteca_catalog(name: str) -> dict[str, Any]:
    """Catalogo de una carpeta de la Biblioteca con el mismo formato que el de un workspace (+ metadatos geo)."""
    from atlasgeo_ai.tools import biblioteca

    try:
        data = biblioteca.catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return {"workspace": name, "error": str(exc)}
    catalog = {}
    for cat in biblioteca.CATEGORIES:
        files = data.get("catalog", {}).get(cat, [])
        catalog[cat] = {"total": len(files), "files": files[:25]}
    return {"workspace": f"Biblioteca · {name}", "path": data.get("path"), "catalog": catalog}


async def h_edit_workspace(job: "Job", p: dict[str, Any]) -> None:
    """Renombra un workspace (mantiene ruta y catálogo)."""
    name = p["name"]
    new_name = (p.get("new_name") or "").strip() or name
    utm = str(p.get("utm_zone") or "").strip()
    if new_name != name or not utm:
        rep = await asyncio.to_thread(resources.rename_workspace, name, new_name)
        if rep.get("estado") == "no_registrado":
            raise SystemExit(f"workspace '{name}': no registrado")
        if new_name != name:
            job.emit("ok", f"Workspace '{name}' renombrado a '{rep['nuevo']}'")
    if utm:
        rep = await asyncio.to_thread(resources.set_workspace_utm, new_name, utm)
        if rep.get("estado") == "no_registrado":
            raise SystemExit(f"workspace '{new_name}': no registrado")
        if rep.get("estado") == "utm_invalida":
            raise SystemExit(rep["detalle"])
        job.emit("ok", f"Zona UTM de '{new_name}': {rep['utm_zone']} (EPSG:{rep['epsg']})")


async def h_set_active_workspace(job: "Job", p: dict[str, Any]) -> None:
    """Activa/desactiva un workspace en la lista de ACTIVOS (varios a la vez).
    active='0' lo quita; cualquier otro valor (o ausencia) lo agrega."""
    name = (p.get("workspace") or "").strip()
    config = AtlasConfig()
    if name and name not in config.list_workspaces():
        raise SystemExit(f"workspace '{name}': no registrado")
    actives = config.get_active_workspaces()
    if not name:
        job.emit("ok", f"Workspaces activos: {', '.join(actives) or 'ninguno'}")
        return
    add = str(p.get("active", "1")) != "0"
    if add and name not in actives:
        actives.append(name)
    elif not add:
        actives = [a for a in actives if a != name]
    config.set_active_workspaces(actives)
    job.emit("ok", f"Workspace '{name}' " + ("ACTIVADO" if add else "desactivado"))


def workspace_catalog(name: str) -> dict[str, Any]:
    from atlasgeo_ai.workspaces import workspace

    try:
        data = workspace.get_catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return {"workspace": name, "error": str(exc)}
    catalog = {}
    for cat in workspace.CATEGORY_ORDER:
        files = data["catalog"].get(cat, [])
        catalog[cat] = {"total": len(files), "files": files[:25]}
    return {"workspace": name, "path": data["path"], "catalog": catalog}
