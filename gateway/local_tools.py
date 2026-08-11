# ==============================================================================
# SCRIPT_ID: gateway_local_tools
# DESCRIPTION: Herramientas locales del gateway (Fase 2 - Sandbox de Validación):
#   - validate_script: ejecuta código Python en el sandbox aislado, devuelve el
#     feedback (exit_code/stdout/stderr/error) para el bucle de autocorrección y,
#     si save=True y exit_code==0, persiste el script en generated_scripts/<server>/.
#   - list_generated_scripts: lista los scripts persistidos por servidor.
# INPUTS: {"router": "Router", "sandbox": "Sandbox", "logger": "Logger"}
# OUTPUTS: {"list[(Tool, handler)]": "tools locales para router.register_local"}
# DEPENDENCIES: [mcp, gateway.sandbox, gateway.config]
# ==============================================================================

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.types import Tool

from gateway.config import SCRIPTS_PATH
from gateway.sandbox import Sandbox, check_contract_header

ALLOWED_SERVERS = ("qgis", "spatialite", "postgis", "obsidian", "graphify", "executor")

# ---------------------------------------------------------------------------
# Schemas JSON de las herramientas locales
# ---------------------------------------------------------------------------

VALIDATE_SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "script": {
            "type": "string",
            "description": "Código Python completo a validar en el sandbox.",
        },
        "script_id": {
            "type": "string",
            "description": "Identificador snake_case del script (ej. ndvi_landsat).",
        },
        "server": {
            "type": "string",
            "enum": list(ALLOWED_SERVERS),
            "default": "executor",
            "description": "Servidor destino. 'qgis' valida contra el entorno QGIS vivo (execute_code).",
        },
        "timeout": {
            "type": "integer",
            "minimum": 1,
            "maximum": 300,
            "default": 60,
            "description": "Tiempo máximo de ejecución en segundos.",
        },
        "args": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Argumentos de línea de comandos para sys.argv.",
        },
        "env": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Variables de entorno extra para el subproceso (no acepta secrets).",
        },
        "save": {
            "type": "boolean",
            "default": False,
            "description": "Si exit_code == 0, persiste el script en generated_scripts/<server>/ y sus salidas en outputs/.",
        },
        "keep_sandbox": {
            "type": "boolean",
            "default": False,
            "description": "Conserva el directorio temporal del sandbox para inspección (default: se limpia).",
        },
    },
    "required": ["script", "script_id"],
}

LIST_SCRIPTS_SCHEMA = {
    "type": "object",
    "properties": {
        "server": {
            "type": "string",
            "enum": list(ALLOWED_SERVERS),
            "description": "Filtrar por servidor. Si se omite, lista todos.",
        },
    },
}


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

def _error(message: str) -> dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": message}]}


def _persist_script(
    code: str,
    script_id: str,
    server: str,
    result,
    logger: Any,
) -> dict[str, Any]:
    """Guarda el script validado y sus salidas en generated_scripts/<server>/."""
    dest_dir = Path(SCRIPTS_PATH) / server
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{script_id}.py"
    dest.write_text(code, encoding="utf-8")

    outputs = []
    if result.produced_files and result.workdir:
        out_dir = dest_dir / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        workdir = Path(result.workdir)
        for item in result.produced_files:
            src = workdir / item["path"]
            if src.is_file():
                target = out_dir / Path(item["path"]).name
                target.write_bytes(src.read_bytes())
                outputs.append(str(target))

    saved = {"path": str(dest), "outputs": outputs, "server": server}
    logger.info(f"[sandbox] script '{script_id}' persistido en {dest}")
    return saved


async def _handle_validate_script(router, sandbox: Sandbox, args: dict[str, Any]) -> dict[str, Any]:
    script = args.get("script")
    script_id = args.get("script_id")
    if not script or not script_id:
        return _error("[gateway] validate_script requiere 'script' y 'script_id'")

    server = args.get("server") or "executor"
    if server not in ALLOWED_SERVERS:
        server = "executor"
    timeout = args.get("timeout") or sandbox.default_timeout
    save = bool(args.get("save", False))
    keep_sandbox = bool(args.get("keep_sandbox", False))

    # PyQGIS: se valida en el entorno QGIS vivo vía el backend (execute_code).
    if server == "qgis":
        qgis_result = await router.call_tool("execute_code", {"code": script})
        is_error = bool(getattr(qgis_result, "isError", False))
        text = ""
        if hasattr(qgis_result, "content"):
            text = "\n".join(
                c.text for c in qgis_result.content if getattr(c, "type", "") == "text"
            )
        return {
            "isError": is_error,
            "content": [{"type": "text", "text": text or str(qgis_result)}],
            "note": "validado contra el entorno QGIS vivo (execute_code); sandbox local no aplica a PyQGIS",
        }

    result = await sandbox.run_python(
        script,
        script_id=script_id,
        args=args.get("args") or [],
        timeout=timeout,
        env_extra=args.get("env"),
    )

    payload = result.to_dict()
    payload["feedback"] = (
        "PILAR 1 (autocorrección): si success=false, corrige el script según stderr/error y "
        "vuelve a llamar validate_script. No se persiste hasta que exit_code == 0."
    )

    if result.success and save:
        payload["contract_warnings"] = check_contract_header(script)
        payload["saved"] = _persist_script(script, script_id, server, result, sandbox.logger)

    if not keep_sandbox and result.workdir:
        sandbox.clean_session_dir(Path(result.workdir))
        payload["workdir"] = "(sandbox limpio)"

    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_list_scripts(args: dict[str, Any]) -> dict[str, Any]:
    server = args.get("server")
    base = Path(SCRIPTS_PATH)
    listing: dict[str, list[str]] = {}
    if not base.exists():
        return {"isError": False, "content": [{"type": "text", "text": "{}"}]}
    for sub in sorted(p for p in base.iterdir() if p.is_dir()):
        if server and sub.name != server:
            continue
        files = sorted(p.name for p in sub.iterdir() if p.is_file())
        listing[sub.name] = files
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(listing, indent=2, ensure_ascii=False)}]}


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------

def build_local_tools(router, sandbox: Sandbox, logger: Any) -> list[tuple[Tool, Any]]:
    """Devuelve las herramientas locales listas para router.register_local()."""
    return [
        (
            Tool(
                name="validate_script",
                description=(
                    "Valida código Python en un sandbox aislado (Fase 2). Captura stdout/stderr, "
                    "aplica timeout y devuelve el feedback (exit_code/error) para el bucle de "
                    "autocorrección. Con save=true y exit_code==0, persiste el script en "
                    "generated_scripts/<server>/ y sus salidas en outputs/."
                ),
                inputSchema=VALIDATE_SCRIPT_SCHEMA,
            ),
            lambda args: _handle_validate_script(router, sandbox, args),
        ),
        (
            Tool(
                name="list_generated_scripts",
                description="Lista los scripts ya persistidos en generated_scripts/ por servidor.",
                inputSchema=LIST_SCRIPTS_SCHEMA,
            ),
            lambda args: _handle_list_scripts(args),
        ),
    ]
