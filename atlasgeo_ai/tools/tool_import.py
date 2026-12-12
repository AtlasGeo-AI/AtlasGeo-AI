# ==============================================================================
# SCRIPT_ID: tools_tool_import
# DESCRIPTION: Importar una tool (un .py que te pasaron o que escribiste) a la caja AtlasGeo-AI de su programa desde
#   la CLI o la WebUI, sin el LLM: reconoce el programa por la forma del codigo, toma el nombre del archivo y lee los
#   datos de prueba. El guardado lo hace el gateway con el mismo validate_script(save=true) que usa el LLM:
#   inspeccion de seguridad, validacion en el programa con los datos de prueba, ficha, cerebro y recarga de la caja;
#   si algo falla no se guarda nada.
# INPUTS: {"code": "str codigo de la tool", "name": "str nombre (el del archivo)", "server": "str|None",
#          "test_parameters": "dict"}
# OUTPUTS: {"dict": "saved/tool_id/card/test_result o error"}
# DEPENDENCIES: [gateway.local_tools (TOOLBOX_SERVERS), gateway.router]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools import tool_parameters

NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,62}$")
# Metashape y RustGIS comparten execute(self, ctx, params): RustGIS declara cada parametro con `kind`, Metashape con
# `type`.
_RUSTGIS_KIND = re.compile(r"""["']kind["']\s*:""")
# El gateway corta la espera del cliente; la validacion de una tool (p. ej. Metashape sin ventana) puede ser larga.
IMPORT_TIMEOUT_S = 1900.0
MAX_TOOL_BYTES = 1024 * 1024             # una tool es un solo .py; algo mayor no es una tool
TRUST_NOTICE = "Es codigo que correra en tu PC con tus permisos: importa solo tools de fuentes de confianza."
NO_GATEWAY = "El gateway no esta en marcha: inicialo con `atlasgeo gateway start` y repite."


def toolbox_servers() -> dict[str, Any]:
    from atlasgeo_ai.gateway.local_tools import TOOLBOX_SERVERS

    return TOOLBOX_SERVERS


def detect_server(code: str) -> tuple[str | None, str | None]:
    """(programa, None) por la forma del codigo; (None, motivo) si no es una tool o es ambigua."""
    matches = [server for server, spec in toolbox_servers().items() if spec.tool_mark in code]
    if {"metashape", "rustgis"} <= set(matches):
        matches = [s for s in matches if s != ("metashape" if _RUSTGIS_KIND.search(code) else "rustgis")]
    if len(matches) == 1:
        return matches[0], None
    shapes = "; ".join(f"{spec.label}: {spec.tool_shape}" for spec in toolbox_servers().values())
    if not matches:
        return None, f"El archivo no tiene la forma de una tool de AtlasGeo-AI ({shapes}). Pidele a Atlas que lo convierta."
    return None, f"No se pudo saber de que programa es ({', '.join(matches)}): indicalo con --server."


def tool_name(path: str | Path) -> tuple[str | None, str | None]:
    """Nombre de la tool: el del archivo (la clase y el script_id se llaman igual)."""
    name = Path(path).stem
    if Path(path).suffix.lower() != ".py":
        return None, "La tool es un archivo .py."
    if not NAME_PATTERN.match(name):
        return None, f"El archivo '{Path(path).name}' debe llamarse como la tool: letras, numeros y '_' (p. ej. area_por_clase.py)."
    return name, None


def parse_test_parameters(items: list[str] | None) -> tuple[dict[str, Any], str | None]:
    """--test clave=valor: el valor se lee como JSON si lo es (numeros, true, listas) y si no, como texto."""
    values: dict[str, Any] = {}
    for item in items or []:
        key, sep, raw = item.partition("=")
        if not sep or not key.strip():
            return {}, f"Dato de prueba mal escrito: {item!r} (usa clave=valor)."
        try:
            values[key.strip()] = json.loads(raw)
        except ValueError:
            values[key.strip()] = raw
    return values, None


def summary(code: str) -> dict[str, Any]:
    """Lo que conviene ver antes de importar: clases, modulos que importa y lineas (es codigo que correra en tu PC)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return {"error": f"El codigo no es Python valido: {exc.msg} (linea {exc.lineno})."}
    imports = sorted({alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                      for alias in node.names}
                     | {node.module.split(".")[0] for node in ast.walk(tree)
                        if isinstance(node, ast.ImportFrom) and node.module})
    classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
    return {"classes": classes, "imports": imports, "lines": len(code.splitlines())}


def prepare(path: str | Path, server: str | None = None) -> dict[str, Any]:
    """Todo lo que se muestra antes de importar: nombre, programa, resumen del codigo y parametros declarados; o el
    motivo por el que el archivo no se puede importar."""
    path = Path(path)
    if not path.is_file():
        return {"error": f"No existe el archivo {path}."}
    if path.stat().st_size > MAX_TOOL_BYTES:
        return {"error": f"El archivo pesa mas de {MAX_TOOL_BYTES // 1024} KB: una tool es un solo .py."}
    name, problem = tool_name(path)
    if problem:
        return {"error": problem}
    code = path.read_text(encoding="utf-8")
    if server not in (None, ""):
        if server not in toolbox_servers():
            return {"error": f"Programa no valido: {server!r} (usa {', '.join(toolbox_servers())})."}
    else:
        server, problem = detect_server(code)
        if problem:
            return {"error": problem}
    info = summary(code)
    if "error" in info:
        return info
    mismatch = tool_parameters.name_problem(code, name, server)
    if mismatch:
        return {"error": mismatch}
    try:
        parameters = tool_parameters.read(code, name)
    except tool_parameters.Unreadable:
        return {"error": tool_parameters.standard_problem(code, name, server)}
    return {"path": str(path), "name": name, "server": server, "label": toolbox_servers()[server].label,
            "code": code, **info, "parameters": parameters}


async def request_import(name: str, code: str, server: str, test_parameters: dict[str, Any],
                         overwrite: bool) -> dict[str, Any] | None:
    """Pide al daemon del gateway que pruebe y guarde la tool; None si el gateway no esta en marcha."""
    from atlasgeo_ai.gateway import daemon_client

    return await daemon_client.send_control_command(daemon_client.daemon_port(), {"cmd": "tool_import", "args": {
        "code": code, "name": name, "server": server, "test_parameters": test_parameters, "overwrite": overwrite}},
        timeout=IMPORT_TIMEOUT_S)


def _result(res: Any) -> dict[str, Any]:
    from atlasgeo_ai.gateway import tool_results

    text = tool_results.text(res)
    try:
        data = json.loads(text or "{}")
    except ValueError:
        data = {"error": text}
    if tool_results.is_error(res) and "error" not in data:
        data["error"] = text or "no se pudo importar la tool"
    return data


async def run(router: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Importa la tool con el mismo guardado que validate_script(save=true) (lo lanza el usuario, no el LLM)."""
    code, name = str(args.get("code") or ""), str(args.get("name") or "")
    server = args.get("server") or detect_server(code)[0]
    if server not in toolbox_servers():
        return {"error": detect_server(code)[1] or f"Programa no valido: {server!r}."}
    spec = toolbox_servers()[server]
    if spec.tool_mark not in code:
        return {"error": f"No es una tool de {spec.label} ({spec.tool_shape})."}
    res = await router.call_local("validate_script", {
        "script": code, "script_id": name, "server": server, "save": True,
        "test_parameters": dict(args.get("test_parameters") or {}), "overwrite": bool(args.get("overwrite"))})
    return {"server": server, **_result(res)}
