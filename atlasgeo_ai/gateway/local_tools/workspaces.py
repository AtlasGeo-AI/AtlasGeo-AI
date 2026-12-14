"""Workspaces, Biblioteca global, ajustes del workspace en foco y resolucion de recursos."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.gateway import workspace_gate
from atlasgeo_ai.gateway.local_tools.common import _error, _json
from atlasgeo_ai.workspaces import workspace


async def _handle_workspace_list(args: dict[str, Any]) -> dict[str, Any]:
    workspaces = workspace.list_workspaces()
    actives = workspace.active_workspaces()
    focus = workspace.focus_workspace()
    # Aislamiento por cliente: si este proceso define ATLASGEO_WORKSPACE, el LLM
    # SOLO ve ese workspace (no puede tocar los demás ni gastar tokens).
    isolated = workspace.focus_is_isolated()
    shown = {k: v for k, v in workspaces.items() if (k == focus if isolated else True)}
    payload: dict[str, Any] = {
        "workspaces_activos": actives,
        "foco": focus,
        "aislamiento": isolated,
        "workspaces": {},
    }
    for name, ws in sorted(shown.items()):
        counts = {k: v for k, v in ws.get("counts", {}).items() if v}
        payload["workspaces"][name] = {
            "path": ws["path"],
            "scanned_at": ws.get("scanned_at", ""),
            "catalogo": counts,
            "activo": bool(ws.get("active", False)) or name in actives,
        }
        if ws.get("epsg"):                       # CRS metrico de trabajo elegido por el usuario
            payload["workspaces"][name]["utm_zone"] = ws.get("utm_zone", "")
            payload["workspaces"][name]["epsg"] = ws["epsg"]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_select(args: dict[str, Any]) -> dict[str, Any]:
    res = workspace_gate.select(args.get("name", ""))
    if res.get("estado") != "seleccionado":
        return _error(f"[gateway] workspace_select: {json.dumps(res, ensure_ascii=False)}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_create(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.paths import workspace_dir
    from atlasgeo_ai.tools import resources

    name = str(args.get("name") or "").strip()
    path = str(args.get("path") or "").strip() or str(workspace_dir() / name)
    rep = await asyncio.to_thread(
        resources.add_workspace, name, path, create=not Path(path).exists(),
        utm_zone=str(args.get("utm_zone") or ""), require_utm=True,
    )
    if rep.get("estado") in ("no_encontrado", "sin_nombre", "utm_requerida"):
        return _error(f"[gateway] workspace_create: {rep.get('detalle') or rep.get('ruta') or rep.get('estado')}")
    sel = workspace_gate.select(rep.get("workspace", name))          # queda elegido para esta sesion
    out = {"estado": "creado", "workspace": rep.get("workspace", name), "path": rep.get("path", path),
           "seleccionado": sel.get("estado") == "seleccionado"}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_catalog(args: dict[str, Any]) -> dict[str, Any]:
    # Sin 'workspace' explícito se usa el FOCO de este proceso (ATLASGEO_WORKSPACE
    # o el primer workspace activo): el LLM no gasta tokens en otros proyectos.
    name = (args.get("workspace") or "").strip() or workspace.focus_workspace()
    if not name:
        actives = workspace.active_workspaces()
        hint = ", ".join(actives) if actives else "(activa uno en la UI Workspaces o define ATLASGEO_WORKSPACE)"
        return _error(f"[gateway] sin workspace: indica 'workspace' o usa un activo: {hint}")
    from atlasgeo_ai.tools import resources

    with contextlib.suppress(Exception):        # que el catalogo vea lo que dejaron las tareas; si falla, el guardado
        await asyncio.to_thread(resources.rescan_workspace, name)
    try:
        data = workspace.get_catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return _error(f"[gateway] {exc}")
    category = args.get("category")
    try:                                        # del LLM: "abc"/None/negativo rompian el slice o devolvian el final
        max_files = max(0, min(int(args.get("max_files", 200)), 5000))
    except (TypeError, ValueError):
        max_files = 200
    root = Path(str(data.get("path") or ""))
    raw_catalog = data.get("catalog")
    raw_catalog = raw_catalog if isinstance(raw_catalog, dict) else {}   # catalog.json corrupto pero JSON valido
    catalog: dict[str, Any] = {}
    for cat in workspace.CATEGORY_ORDER:
        files = raw_catalog.get(cat, [])
        files = [f for f in files if isinstance(f, dict) and isinstance(f.get("path"), str)] if isinstance(files, list) else []
        if category and cat != category:
            continue
        total = len(files)
        shown = [
            {"ruta": str(root / f["path"]), "rel": f["path"], "size": f.get("size", 0)}
            for f in files[:max_files]
        ]
        catalog[cat] = {"total": total, "archivos": shown}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps({"workspace": name, "path": str(root), "catalogo": catalog}, indent=2, ensure_ascii=False)}]}


async def _handle_biblioteca_list(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import biblioteca

    return _json({"carpetas": await asyncio.to_thread(biblioteca.listing),
                  "nota": "Biblioteca global (solo lectura). Busca archivos con biblioteca_find."})


async def _handle_biblioteca_find(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import biblioteca

    try:
        limit = max(1, min(int(args.get("limit", 50)), 200))
    except (TypeError, ValueError):
        limit = 50
    res = await asyncio.to_thread(biblioteca.find, args.get("texto") or "", args.get("tipo") or None,
                                  args.get("bbox"), args.get("carpeta") or None, limit)
    return _error(f"[gateway] {res['error']}") if "error" in res else _json(res)


def _focus_settings() -> dict[str, Any] | None:
    from atlasgeo_ai.tools import automatizacion

    name = workspace.focus_workspace()
    try:
        return automatizacion.get(name) if name else None
    except KeyError:
        return None


async def _handle_workspace_settings(args: dict[str, Any]) -> dict[str, Any]:
    cfg = await asyncio.to_thread(_focus_settings)
    if cfg is None:
        return _error("[gateway] sin workspace en foco (workspace_select).")
    cfg["significado"] = ("errores=resolver: corrige y retoma solo (max. 3 intentos); errores=confirmar: propone el "
                          "arreglo y espera al usuario. vigilante=true: tras lanzar un proceso largo usa job_watch. "
                          "fotogrametria: lo eligio el usuario y Metashape lo usa por defecto (geoide '' = solo UTM, "
                          "alturas como vienen; EGM2008 = fotos con altura elipsoidal pasadas a sobre el nivel "
                          "del mar; calibracion_fija = fixed_calibration de workflow_run); solo cambialo si el "
                          "usuario lo pide en el chat.")
    return _json(cfg)


async def _handle_resolve_resource(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import biblioteca

    res = await asyncio.to_thread(biblioteca.resolve, args.get("nombre") or "", workspace.focus_workspace() or None)
    return _error(f"[gateway] {res['error']}") if "error" in res else _json(res)


async def _handle_workspace_refresh(args: dict[str, Any]) -> dict[str, Any]:
    try:
        rep = workspace.refresh_workspace(args["workspace"])
    except KeyError as exc:
        return _error(f"[gateway] {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(rep, indent=2, ensure_ascii=False)}]}
