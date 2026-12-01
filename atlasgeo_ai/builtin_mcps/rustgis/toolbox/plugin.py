# ==============================================================================
# SCRIPT_ID: rustgis_toolbox_plugin
# DESCRIPTION: El plugin "AtlasGeo-AI" de RustGIS: genera su main.py (lanzador con el Python de AtlasGeo) y su
#   plugin.json a partir de las tools de ~/.atlasgeo/tools/rustgis/, lo instala una vez en RustGIS
#   (`rustgis-cli plugins install <carpeta>`, que lo deja cargado desde esa carpeta) e informa su estado.
#   rustgis-cli relee el plugin.json en cada ejecucion; la app lo carga al arrancar (una tool NUEVA aparece en su
#   caja tras reiniciar RustGIS).
# INPUTS: {"folder": "Path carpeta del plugin (por defecto tools_dir('rustgis'))"}
# OUTPUTS: {"manifest": "dict plugin.json", "install": "dict resultado de rustgis-cli"}
# DEPENDENCIES: [rustgis-cli]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.rustgis.toolbox import tools as toolbox
from atlasgeo_ai.paths import tools_dir
from atlasgeo_ai.tools.config_store import atomic_write_text

SERVER = "rustgis"
PLUGIN_ID = "atlasgeoai"
PLUGIN_NAME = "AtlasGeo-AI"
PLUGIN_VERSION = "1.0.0"
MIN_RUSTGIS_VERSION = "0.1.0"
MANIFEST = "plugin.json"
LAUNCHER = "main.py"
CLI_TIMEOUT_S = 120
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
LAUNCHER_CODE = (
    '"""Plugin AtlasGeo-AI de RustGIS. Lo genera AtlasGeo (`atlasgeo rustgis install-plugin`): no se edita."""\n'
    "from pathlib import Path\n\n"
    "from atlasgeo_ai.builtin_mcps.rustgis.toolbox.host import main\n\n"
    "main(Path(__file__).resolve().parent)\n"
)


def plugin_folder() -> Path:
    return tools_dir(SERVER)


def rustgis_tool_id(name: str) -> str:
    """Id de la tool dentro del plugin (RustGIS solo admite minusculas, digitos y guiones)."""
    return name.replace("_", "-")


def run_id(name: str) -> str:
    """Id con el que RustGIS ejecuta la tool (gp.run, run_tool, rustgis-cli)."""
    return f"plugin:{PLUGIN_ID}/{rustgis_tool_id(name)}"


def _param_entry(spec: dict[str, Any]) -> dict[str, Any]:
    entry = {"name": spec["name"], "label": spec.get("label") or spec["name"], "kind": spec["kind"],
             "required": "default" not in spec and spec.get("required", True)}
    for key in ("default", "choices", "extensions"):
        if key in spec:
            entry[key] = spec[key]
    if spec.get("description"):
        entry["help"] = spec["description"]
    return entry


def manifest(tools: list[type]) -> dict[str, Any]:
    """plugin.json del plugin con una entrada por tool, todas en la caja AtlasGeo-AI: RustGIS muestra la caja de un
    plugin en un solo nivel (Plugins > caja) y no anida grupos; el `group` de una tool queda solo en su ficha."""
    uses_files = any(p["kind"] == "file" for tool in tools for p in tool.parameters)
    return {
        "id": PLUGIN_ID, "name": PLUGIN_NAME, "version": PLUGIN_VERSION, "author": PLUGIN_NAME, "license": "MIT",
        "description": "Tools reutilizables de AtlasGeo-AI: procesos guardados con sus parametros.",
        "abi": 1, "minRustgisVersion": MIN_RUSTGIS_VERSION, "runtime": "process",
        "run": [sys.executable, LAUNCHER],
        "permissions": ["files"] if uses_files else [],
        "tools": [{"id": rustgis_tool_id(tool.__name__), "name": toolbox.label(tool),
                   "summary": (getattr(tool, "description", "") or toolbox.label(tool)).strip().splitlines()[0],
                   "toolbox": PLUGIN_NAME, "params": [_param_entry(p) for p in tool.parameters]}
                  for tool in tools],
    }


def write_plugin(folder: Path | None = None) -> dict[str, Any]:
    """(Re)escribe main.py y plugin.json con las tools validas de la carpeta; los archivos rotos se informan."""
    folder = Path(folder or plugin_folder())
    folder.mkdir(parents=True, exist_ok=True)
    tools, errors = toolbox.load_tools(folder)
    launcher = folder / LAUNCHER
    if not launcher.is_file() or launcher.read_text(encoding="utf-8") != LAUNCHER_CODE:
        atomic_write_text(launcher, LAUNCHER_CODE)
    atomic_write_text(folder / MANIFEST, json.dumps(manifest(tools), ensure_ascii=False, indent=2))
    return {"folder": str(folder), "tools": [t.__name__ for t in tools], "errors": errors,
            "cards": [toolbox.describe(t) for t in tools]}


def write_plugin_isolated(folder: Path, timeout: float = CLI_TIMEOUT_S) -> dict[str, Any]:
    """write_plugin en un proceso aparte: cargar una tool ejecuta su codigo, y un error o un bloqueo al importarla no
    debe afectar al servidor que la guarda."""
    try:
        proc = subprocess.run([sys.executable, "-m", __name__, str(folder)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"no se pudo cargar la tool: {type(exc).__name__}: {exc}"}
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {"error": (proc.stderr or proc.stdout).strip()[-2000:] or "no se pudo cargar la tool"}


def cli_process(args: list[str], timeout: float = CLI_TIMEOUT_S, cwd: Path | None = None,
                env: dict[str, str] | None = None) -> subprocess.CompletedProcess | str:
    """Ejecuta rustgis-cli; devuelve el proceso terminado o el motivo por el que no se pudo ejecutar."""
    from atlasgeo_ai.builtin_mcps.rustgis.server import cli_path

    exe = cli_path()
    if not exe:
        return "No se encontro rustgis-cli: instala RustGIS o ejecuta `atlasgeo install rustgis`."
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL, cwd=cwd,
                              env={**os.environ, **env} if env else None, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"rustgis-cli no respondio: {type(exc).__name__}: {exc}"


def _cli(*args: str) -> dict[str, Any]:
    """Ejecuta rustgis-cli y devuelve su JSON ({"error": ...} si falla o no esta instalado)."""
    proc = cli_process(list(args))
    if isinstance(proc, str):
        return {"error": proc}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"error": (proc.stderr or proc.stdout).strip() or f"rustgis-cli termino con codigo {proc.returncode}"}


def installed() -> tuple[dict[str, Any] | None, str | None]:
    """(plugin AtlasGeo-AI tal como lo tiene registrado RustGIS o None, motivo si no se pudo consultar)."""
    listing = _cli("plugins")
    if "error" in listing:
        return None, listing["error"]
    return next((p for p in listing.get("plugins", []) if p.get("id") == PLUGIN_ID), None), None


def install(folder: Path | None = None) -> dict[str, Any]:
    """Genera el plugin y lo registra en RustGIS desde su carpeta (una sola vez: las tools nuevas solo se anaden)."""
    written = write_plugin(folder)
    res = _cli("plugins", "install", written["folder"])
    if "error" in res:
        return {"ok": False, **written, "error": res["error"]}
    return {"ok": True, **written, "plugin": PLUGIN_ID,
            "note": "Abre (o reinicia) RustGIS: las tools aparecen en la caja de herramientas, grupo "
                    f"Plugins > {PLUGIN_NAME}. Una tool nueva aparece al reiniciar RustGIS."}


def uninstall() -> dict[str, Any]:
    """Quita el plugin de RustGIS (las tools siguen en su carpeta)."""
    res = _cli("plugins", "uninstall", PLUGIN_ID)
    return {"ok": "error" not in res, **res}


def status() -> dict[str, Any]:
    """Si el plugin esta instalado, desde que carpeta y con que tools."""
    folder = plugin_folder()
    entry, problem = installed()
    if problem:
        return {"ok": False, "error": problem}
    tools, errors = toolbox.load_tools(folder)
    source = (entry or {}).get("source")
    return {"installed": entry is not None,
            "same_folder": bool(source) and Path(source).resolve() == folder.resolve(),
            "enabled": (entry or {}).get("enabled"), "folder": str(folder),
            "tools": [t.__name__ for t in tools], "errors": errors,
            "registered_tools": [t.get("id") for t in (entry or {}).get("tools", [])]}


if __name__ == "__main__":
    print(json.dumps(write_plugin(Path(sys.argv[1])), ensure_ascii=False))
