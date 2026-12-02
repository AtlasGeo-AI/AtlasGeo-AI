# ==============================================================================
# SCRIPT_ID: rustgis_toolbox_host
# DESCRIPTION: Protocolo de un plugin de proceso de RustGIS para las tools de AtlasGeo-AI. RustGIS lanza main.py por
#   cada ejecucion y le escribe UNA linea JSON {abi, kind, id, params, layers, files, lang}; aqui se carga la tool
#   (id local con guiones = archivo con guiones bajos), se ejecuta y se responde con lineas {"log"}/{"progress"} y
#   al final {"ok": {layers, tables, messages}} o {"error"}. Lo que la tool imprima va a stderr: no ensucia el
#   protocolo. Con ATLASGEO_RUSTGIS_EXPORT_DIR (solo la pone AtlasGeo al ejecutar sin ventana) tambien escribe cada
#   capa resultado como <nombre>.geojson y el resumen en _result.json.
# INPUTS: {"stdin": "pedido JSON de RustGIS", "folder": "Path carpeta del plugin"}
# OUTPUTS: {"stdout": "lineas JSON del protocolo"}
# DEPENDENCIES: []
# EPSG_TARGET: dinamico (el de las capas que entrega RustGIS)
# ==============================================================================

from __future__ import annotations

import json
import os
import re
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Callable, TextIO

from atlasgeo_ai.builtin_mcps.rustgis.toolbox import tools as toolbox

RESULT_KEYS = ("layers", "tables", "messages", "selection")
EXPORT_ENV = "ATLASGEO_RUSTGIS_EXPORT_DIR"
RESULT_FILE = "_result.json"
_UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def tool_file(tool_id: str) -> str:
    """Archivo de una tool a partir de su id de RustGIS (los ids solo admiten guiones)."""
    return tool_id.replace("-", "_") + ".py"


class ToolContext:
    """Lo que recibe ``execute``: las capas de entrada (GeoJSON por nombre), los archivos, el idioma de la interfaz,
    ``log(texto)`` y ``progress(texto)``."""

    def __init__(self, layers: dict[str, Any], files: dict[str, Any], lang: str,
                 emit: Callable[[dict[str, Any]], None]) -> None:
        self.layers = layers
        self.files = files
        self.lang = lang
        self._emit = emit

    def features(self, layer: str) -> list[dict[str, Any]]:
        """Entidades de una capa de entrada (la que indica un parametro de tipo capa)."""
        if layer not in self.layers:
            raise ValueError(f"RustGIS no envio la capa {layer!r}; capas recibidas: {sorted(self.layers)}")
        return self.layers[layer].get("features", [])

    def log(self, text: str) -> None:
        self._emit({"log": str(text)})

    def progress(self, text: str) -> None:
        self._emit({"progress": str(text)})


def normalize_result(value: Any) -> dict[str, Any]:
    """Resultado de execute en la forma que RustGIS entiende: texto -> mensaje; claves ajenas -> un mensaje JSON."""
    if value is None:
        return {"layers": [], "messages": []}
    if isinstance(value, str):
        return {"layers": [], "messages": [value]}
    if not isinstance(value, dict):
        return {"layers": [], "messages": [json.dumps(value, ensure_ascii=False, default=str)]}
    result = {k: value[k] for k in RESULT_KEYS if k in value}
    extra = {k: v for k, v in value.items() if k not in RESULT_KEYS}
    result.setdefault("layers", [])
    if extra:
        result["messages"] = [*result.get("messages", []), json.dumps(extra, ensure_ascii=False, default=str)]
    return result


def layer_file(name: str) -> str:
    """Archivo GeoJSON de una capa resultado (su nombre sin caracteres que no admite el sistema de archivos)."""
    return (_UNSAFE_NAME.sub("_", str(name)).strip(" .") or "capa") + ".geojson"


def export_result(result: dict[str, Any], folder: Path) -> dict[str, Any]:
    """Escribe las capas resultado como GeoJSON y el resumen (nombres, archivos y mensajes) en _result.json."""
    folder.mkdir(parents=True, exist_ok=True)
    layers = []
    for layer in result.get("layers", []):
        path = folder / layer_file(layer.get("name", ""))
        path.write_text(json.dumps(layer.get("geojson", {}), ensure_ascii=False), encoding="utf-8")
        layers.append({"name": layer.get("name"), "path": str(path),
                       "features": len((layer.get("geojson") or {}).get("features", []))})
    summary = {"layers": layers, "messages": result.get("messages", []), "tables": len(result.get("tables", []))}
    (folder / RESULT_FILE).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def run_request(request: dict[str, Any], folder: Path, emit: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    """Ejecuta un pedido de RustGIS y devuelve la linea final ({"ok": ...} o {"error": ...})."""
    if request.get("kind") != "tool":
        return {"error": f"el plugin AtlasGeo-AI solo tiene tools (pedido {request.get('kind')!r})"}
    path = Path(folder) / tool_file(str(request.get("id", "")))
    if not path.is_file():
        return {"error": f"no existe la tool {request.get('id')!r} en {folder}"}
    tool, problem = toolbox.load_tool(path)
    if problem:
        return {"error": problem}
    params, problem = toolbox.resolve_params(tool, request.get("params") or {})
    if problem:
        return {"error": problem}
    ctx = ToolContext(request.get("layers") or {}, request.get("files") or {}, request.get("lang") or "en", emit)
    try:
        with redirect_stdout(sys.stderr):
            value = tool().execute(ctx, params)
    except Exception as exc:  # noqa: BLE001 - el error de la tool se devuelve a RustGIS, no tumba el proceso
        for line in traceback.format_exc().splitlines():
            emit({"log": line})
        return {"error": f"{type(exc).__name__}: {exc}"}
    result = normalize_result(value)
    export_dir = os.environ.get(EXPORT_ENV, "").strip()
    if export_dir:
        export_result(result, Path(export_dir))
    return {"ok": result}


def main(folder: Path, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
    """Punto de entrada de main.py: lee el pedido, lo ejecuta y escribe el protocolo."""
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout

    def emit(message: dict[str, Any]) -> None:
        stdout.write(json.dumps(message, ensure_ascii=False, default=str) + "\n")
        stdout.flush()

    try:
        request = json.loads(stdin.readline() or "{}")
    except json.JSONDecodeError as exc:
        emit({"error": f"pedido ilegible: {exc}"})
        return
    emit(run_request(request, folder, emit))
