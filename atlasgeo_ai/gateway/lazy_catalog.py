# ==============================================================================
# SCRIPT_ID: gateway_lazy_catalog
# DESCRIPTION: Catalogo PEREZOSO de herramientas. En modo "lazy" el cliente solo ve (list_tools)
#   un conjunto minimo: meta-tools (atlas_servers/atlas_describe/atlas_call), descubrimiento,
#   cerebro/scripts, workspace y las herramientas PELIGROSAS (destructivas o que ejecutan
#   codigo), que siguen visibles por nombre para que el cliente pida permiso explicito.
#   El resto se descubre con find_tool_for_task / atlas_describe y se ejecuta con atlas_call.
#   Ahorra los tokens de enviar todas las definiciones al LLM en cada conversacion.
# INPUTS: {"ATLASGEO_TOOL_EXPOSURE": "lazy (defecto) | full"}
# OUTPUTS: {"visible": "frozenset[str]", "handlers": "atlas_servers / atlas_describe / atlas_call"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import os
from typing import Any

# Herramientas que SIEMPRE se listan en modo lazy.
META_TOOLS = frozenset({"atlas_servers", "atlas_describe", "atlas_call"})

# Eliminan/sobrescriben datos o ejecutan codigo/comandos arbitrarios: visibles por nombre y
# NUNCA ejecutables via atlas_call (asi el cliente las aprueba una a una).
DANGEROUS_TOOLS = frozenset({
    "run_qgis_code", "run_idl_code", "run_arcpy_tool", "run_arcpy_code", "rustgis_run_command", "rustgis_run_tool",
    "delete_file", "delete_dataset", "remove_layer", "remove_temporary_layers", "remove_task", "close_arcgis_pro", "db_migrate",
    "enable_extension",
    "gee_delete_asset", "gee_run_code", "colab_run_code",
    "run_metashape_code", "metashape_close_session",
})

# Nucleo del flujo (cerebro, scripts, workspace): barato y se usa en casi toda tarea.
CORE_TOOLS = frozenset({
    "workspace_list", "workspace_select", "workspace_create",
    "find_tool_for_task", "list_skills", "read_skill",
    "buscar_en_cerebro", "leer_nota_cerebro",
    "list_generated_scripts", "run_generated_script", "validate_script", "log_execution",
})

VISIBLE_IN_LAZY = META_TOOLS | DANGEROUS_TOOLS | CORE_TOOLS


def exposure() -> str:
    """'lazy' (defecto) o 'full' (catalogo completo, comportamiento anterior)."""
    value = os.getenv("ATLASGEO_TOOL_EXPOSURE", "lazy").strip().lower()
    return "full" if value in ("full", "all", "0", "off") else "lazy"


def is_lazy() -> bool:
    return exposure() == "lazy"


def filter_visible(tools: list[Any]) -> list[Any]:
    """Aplica el modo de exposicion a la lista de Tool del router."""
    if not is_lazy():
        return tools
    return [t for t in tools if t.name in VISIBLE_IN_LAZY]


def _text(payload: Any, *, error: bool = False) -> dict[str, Any]:
    return {
        "isError": error,
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
    }


def _schema_of(tool: Any) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": tool.description or "",
        "inputSchema": tool.inputSchema,
    }


def servers_summary(router: Any) -> dict[str, Any]:
    """Servidores activos con numero de tools y una descripcion corta (sin listar cada tool)."""
    counts: dict[str, int] = {}
    for tool_name, server in router.routes.items():
        counts[server] = counts.get(server, 0) + 1
    rows = []
    for server, n in sorted(counts.items()):
        desc = ""
        with_desc = getattr(router, "_description", None)
        if with_desc is not None:
            try:
                desc = with_desc(server) or ""
            except Exception:  # noqa: BLE001 - la descripcion es opcional
                desc = ""
        rows.append({"server": server, "tools": n, "description": desc})
    return {
        "servers": rows,
        "how": (
            "Para ejecutar: find_tool_for_task(query) -> atlas_call(name, arguments). "
            "Para ver el schema de una tool concreta: atlas_describe(name). "
            f"Las peligrosas ({', '.join(sorted(DANGEROUS_TOOLS)[:4])}...) se llaman directo por su nombre."
        ),
    }


def tools_overview(router: Any) -> dict[str, Any]:
    """Todas las tools del gateway agrupadas por servidor, tal como las ve el LLM: como se llama cada una (directa o por
    atlas_call), sus parametros y si borra/sobrescribe (y como pide confirmacion). Lo usa la WebUI."""
    from atlasgeo_ai.gateway.write_guard import PROTECTED_TOOLS

    schemas = getattr(router, "_schemas", {})
    lazy = is_lazy()
    by_server: dict[str, list[dict[str, Any]]] = {}
    for name, server in sorted(router.routes.items()):
        tool = schemas.get(name)
        props = ((tool.inputSchema or {}).get("properties") or {}) if tool is not None else {}
        required = set(((tool.inputSchema or {}).get("required") or [])) if tool is not None else set()
        if not lazy or name in VISIBLE_IN_LAZY:
            access = "solo_directa" if name in DANGEROUS_TOOLS else "directa"
        else:
            access = "atlas_call"
        desc = " ".join(((tool.description if tool is not None else "") or "").split())
        by_server.setdefault(server, []).append({
            "name": name,
            "description": desc[:280] + ("…" if len(desc) > 280 else ""),
            "params": [{"name": p, "required": p in required} for p in props],
            "access": access,
            "protection": PROTECTED_TOOLS.get(name, ""),
        })
    describe = getattr(router, "_description", None)
    servers = []
    for server in sorted(by_server):
        try:
            desc = (describe(server) if describe else "") or ""
        except Exception:  # noqa: BLE001 - la descripcion es opcional
            desc = ""
        servers.append({"server": server, "description": desc, "tools": by_server[server]})
    return {"mode": exposure(), "total": sum(len(s["tools"]) for s in servers), "servers": servers}


async def handle_servers(router: Any, args: dict[str, Any]) -> dict[str, Any]:
    return _text(servers_summary(router))


async def handle_describe(router: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Schema completo de una o varias tools (por nombre, o todas las de un servidor)."""
    names = args.get("names") or ([args["name"]] if args.get("name") else [])
    server = args.get("server")
    schemas = getattr(router, "_schemas", {})
    found, missing = [], []
    if server:
        for tool_name, srv in router.routes.items():
            if srv == server and tool_name in schemas:
                found.append(_schema_of(schemas[tool_name]))
    for name in names:
        if name in schemas:
            found.append(_schema_of(schemas[name]))
        else:
            missing.append(name)
    if not found and not missing:
        return _text({"error": "indica 'name', 'names' o 'server'"}, error=True)
    payload: dict[str, Any] = {"tools": found}
    if missing:
        payload["no_encontradas"] = missing
        payload["pista"] = "usa find_tool_for_task(query) para localizar el nombre correcto"
    return _text(payload, error=bool(missing and not found))


async def handle_call(router: Any, args: dict[str, Any]) -> Any:
    """Ejecuta una tool por nombre pasando por el router (check-first, workspace, circuito, telemetria)."""
    name = args.get("name")
    if not name or not isinstance(name, str):
        return _text({"error": "falta 'name' (usa find_tool_for_task para encontrarlo)"}, error=True)
    if name in META_TOOLS:
        return _text({"error": f"'{name}' no se invoca via atlas_call: llamala directamente"}, error=True)
    if name in DANGEROUS_TOOLS:
        return _text(
            {"error": f"'{name}' es destructiva o ejecuta codigo: llamala DIRECTAMENTE por su nombre, "
                      "no via atlas_call, para que el cliente pida confirmacion."},
            error=True,
        )
    if name not in router.routes:
        return _text(
            {"error": f"herramienta desconocida: '{name}'", "pista": "find_tool_for_task(query) o atlas_servers"},
            error=True,
        )
    arguments = args.get("arguments") or {}
    if not isinstance(arguments, dict):
        return _text({"error": "'arguments' debe ser un objeto JSON"}, error=True)
    return await router.call_tool(name, arguments)


LAZY_NOTICE = (
    "MODO CATALOGO PEREZOSO: solo ves un subconjunto de herramientas. Las demás NO están listadas pero existen: "
    "1) find_tool_for_task(query) devuelve la tool y su schema; 2) atlas_describe(name|server) da el schema de "
    "otra; 3) atlas_call(name, arguments) la ejecuta. atlas_servers resume los servidores activos. Las "
    "herramientas destructivas o que ejecutan código (run_qgis_code, delete_*, run_arcpy_tool...) se llaman "
    "directo por su nombre, nunca por atlas_call. Nunca inventes argumentos: pide el schema antes."
)
