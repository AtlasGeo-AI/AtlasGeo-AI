"""Estado del gateway, recarga de backends, expertos y rutas del perfil."""

from __future__ import annotations

import json
from typing import Any

from atlasgeo_ai.databases import spatial
from atlasgeo_ai.gateway.local_tools.common import _error
from atlasgeo_ai.tools import biblioteca


async def _handle_gateway_health(router, args: dict[str, Any]) -> dict[str, Any]:
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(router.health(), indent=2, ensure_ascii=False)}]}


async def _handle_atlasgeo_reload(reload, args: dict[str, Any] | None = None) -> dict[str, Any]:
    if reload is None:
        return _error("[gateway] atlasgeo_reload no disponible en este contexto")
    try:
        restart = (args or {}).get("restart")
        report = await (reload(restart=restart) if restart else reload())
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] atlasgeo_reload falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}


async def _handle_atlasgeo_experts(args: dict[str, Any]) -> dict[str, Any]:
    """Plantel de expertos con estado (libre/ocupado/degradado) y uso acumulado."""
    from atlasgeo_ai.tools import experts

    payload = {
        "expertos": experts.roster(),
        "uso": experts.usage(),
        "nota": ("Delega por área. Un experto 'ocupado' usa un recurso de sesión única (ENVI, QGIS, ArcGIS Pro, Metashape): "
                 "serializa sus tareas. Detalle de cada skill: leer_nota_cerebro con skill:<nombre>."),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_atlasgeo_paths(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.brain import base_root, learning_root
    from atlasgeo_ai.paths import (
        atlasgeo_config_path,
        brain_learning_dir,
        logs_dir,
        repo_root,
        user_home,
        user_skills_dir,
        workspace_dir,
    )
    from atlasgeo_ai.tools.knowledge import writable_brain

    profile = user_home()
    learning = brain_learning_dir()
    payload = {
        "cerebro_escritura": writable_brain(),
        "paths": {
            "repo": str(repo_root()),
            "perfil": str(profile),
            "config": str(atlasgeo_config_path()),
            "brain_graph_aprendizaje": str(learning_root()),
            "brain_graph_base": str(base_root()),
            "scripts_guardados": str(biblioteca.scripts_dir() or "(sin carpeta de scripts en la Biblioteca)"),
            "logs": str(logs_dir()),
            "workspace": str(workspace_dir()),
            "skills": str(user_skills_dir()),
            "brain_learning": str(learning),
            "binarios": str(spatial.binarios_dir()),
            "mod_spatialite": spatial.ext_path() or "",
        },
        "_nota": (
            "GUARDAR EN EL CEREBRO DE ATLASGEO (opciones recomendadas): "
            "(1) Para registrar una ejecucion/leccion usa la tool 'log_execution' "
            "(crea nodos en el grafo del cerebro: job, leccion, error). "
            "(2) Para persistir un script validado usa 'validate_script' con save=true "
            "(tools en su caja; scripts de otros servidores, solo si el usuario lo pide, en la carpeta de scripts de su Biblioteca; los enlaza en el cerebro). "
            "(3) NO escribas archivos en las rutas del cerebro: el grafo se alimenta solo por estas tools."
        ),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}
