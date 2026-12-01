# ==============================================================================
# SCRIPT_ID: gateway_workspace_gate
# DESCRIPTION: Compuerta de WORKSPACE por sesion: dentro del daemon compartido, cada
#   ventana de un cliente LLM debe elegir (workspace_select) o crear (workspace_create)
#   un workspace antes de usar el resto de herramientas (las de consulta del cerebro y de
#   lo existente quedan libres, no tocan archivos); si no, el gateway las rechaza
#   con un mensaje que el LLM traduce en una pregunta al usuario. Asi nada se escribe
#   en la raiz del cliente (p. ej. Codex guardando en C:\Users\<usuario>). El workspace
#   tambien llega ya elegido si la ventana define ATLASGEO_WORKSPACE. Fuera de una sesion
#   del daemon (CLI, tests, modo un-proceso) no hay compuerta.
# INPUTS: {"tool": "str", "ATLASGEO_REQUIRE_WORKSPACE": "0 desactiva (default 1)"}
# OUTPUTS: {"block_message": "str | None", "select": "dict"}
# DEPENDENCIES: [gateway.session, gateway.workspace]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
from typing import Any

from atlasgeo_ai.gateway import session as _session
from atlasgeo_ai.gateway import workspace

# Permitido antes de elegir workspace: elegir/crear/ver workspaces, comprobar el estado y CONSULTAR
# (solo lectura) el cerebro y lo existente. Un workspace solo hace falta cuando se va a usar o guardar archivos.
ALLOWED_TOOLS = frozenset({
    "workspace_list", "workspace_select", "workspace_create", "workspace_catalog", "workspace_refresh",
    "biblioteca_list", "biblioteca_find", "resolve_resource", "workflow_list", "workflow_info", "workflow_validate",
    "workflow_save", "workflow_job",
    "gateway_health", "atlasgeo_get_paths",
    "search_memory", "read_memory", "buscar_en_cerebro", "leer_nota_cerebro", "listar_notas_cerebro",
    "atlas_servers", "atlas_describe",
    "learning_stats", "find_tool_for_task", "list_generated_scripts", "list_skills", "read_skill",
    "list_components", "atlasgeo_tool_template", "atlasgeo_tool_template_arcgis",
    "atlasgeo_tool_template_metashape", "atlasgeo_tool_template_rustgis",
})


def _enabled() -> bool:
    return os.getenv("ATLASGEO_REQUIRE_WORKSPACE", "1").strip().lower() not in ("0", "false", "no", "off")


def block_message(tool: str) -> str | None:
    """Texto de rechazo si la sesion aun no tiene workspace y `tool` no es de elegir/crear; si no, None."""
    if tool in ALLOWED_TOOLS or not _enabled():
        return None
    info = _session.current()
    if info is None or info.workspace:
        return None
    names = sorted(workspace.list_workspaces())
    existentes = ", ".join(f"/{n}" for n in names) if names else "(aún no hay ninguno)"
    return (
        "[WORKSPACE REQUERIDO] Aún no hay un workspace elegido para esta sesión, así que '" + tool + "' no se "
        "ejecutó (nada se guarda fuera de un workspace). NO uses otra herramienta ni guardes archivos todavía. "
        "Pregunta al usuario cuál usar, o si prefiere crear uno nuevo:\n"
        f"  - Workspaces existentes: {existentes}\n"
        "  - Si el usuario eligió uno (o escribió /nombre o //nombre en su mensaje), llama workspace_select(name).\n"
        "  - Para uno nuevo pide nombre, carpeta (opcional) y zona UTM (p. ej. 18S) y llama workspace_create(...).\n"
        "Después repite lo que el usuario pidió."
    )


def select(name: str) -> dict[str, Any]:
    """Fija el workspace de ESTA sesion (acepta '/nombre' o '//nombre'; sin distinguir mayusculas)."""
    wanted = str(name or "").strip().lstrip("/").strip()
    if not wanted:
        return {"estado": "sin_nombre", "detalle": "indica el nombre del workspace"}
    registered = workspace.list_workspaces()
    match = next((n for n in registered if n.lower() == wanted.lower()), None)
    if match is None:
        return {"estado": "no_registrado", "workspace": wanted, "existentes": sorted(registered)}
    info = _session.current()
    if info is not None:
        info.workspace = match
    else:                                # modo un-proceso: el foco sale del entorno del proceso
        os.environ["ATLASGEO_WORKSPACE"] = match
    return {"estado": "seleccionado", "workspace": match, "path": registered[match].get("path", "")}
