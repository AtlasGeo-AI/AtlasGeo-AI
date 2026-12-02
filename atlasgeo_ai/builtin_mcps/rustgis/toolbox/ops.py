# ==============================================================================
# SCRIPT_ID: rustgis_toolbox_ops
# DESCRIPTION: Tools reutilizables de AtlasGeo-AI para RustGIS (lado del servidor): validarlas con rustgis-cli sin
#   ventana y sin instalarlas (`run --plugin <carpeta temporal>` con los datos de test_parameters), instalarlas en
#   el plugin AtlasGeo-AI (~/.atlasgeo/tools/rustgis/ + su ficha .json + plugin.json regenerado) y ejecutarlas sin
#   ventana, guardando las capas resultado en una carpeta de salida. La ejecucion en la ventana abierta la hace el
#   servidor por el relay (run_tool), porque comparte su sesion con RustGIS.
# INPUTS: {"name": "str", "code": "str", "test_parameters": "dict (+ data/project reservados)"}
# OUTPUTS: {"dict": "saved/tool_id/card o error; resultado de la tool"}
# DEPENDENCIES: [rustgis-cli, toolbox.plugin, toolbox.host, tools.script_registry]
# EPSG_TARGET: dinamico (RustGIS entrega las capas en EPSG:4326)
# ==============================================================================

from __future__ import annotations

import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.rustgis.toolbox import host, plugin
from atlasgeo_ai.builtin_mcps.rustgis.toolbox.tools import LAYER_KINDS

SERVER = plugin.SERVER
ALIAS = "atlasgeoai"
CARD_SUFFIX = ".json"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,62}$")
TOOL_MARK = "def execute(self, ctx"
KIND_MARK = re.compile(r"""["']kind["']""")          # los parametros de RustGIS llevan `kind` (los de Metashape, `type`)
TEMPLATE_FILE = Path(__file__).resolve().parents[1] / "templates" / "atlasgeo_tool.py"
TEMPLATE_TOOL = "atlasgeo_tool_template_rustgis"
RUN_TOOL = "run_rustgis_tool"
RESERVED_TEST_KEYS = ("data", "project")   # en test_parameters: con que datos se prueba, no parametros de la tool
VALIDATE_TIMEOUT_S = 600.0
CLI_PREFIX = "rustgis-cli: "


def tools_folder() -> Path:
    return plugin.plugin_folder()


def tool_id(name: str) -> str:
    return f"{ALIAS}:{name}"


def run_with(name: str) -> str:
    return f"{RUN_TOOL}(tool='{name}', params={{...}}, output_dir=<carpeta de salida si no hay ventana>)"


def template() -> str:
    return TEMPLATE_FILE.read_text(encoding="utf-8")


def name_problem(name: str, code: str) -> str | None:
    """Por que no se puede guardar (None si se puede)."""
    if not NAME_PATTERN.match(name or ""):
        return "tool_name: minusculas, numeros y '_' (3-63 caracteres, empieza por letra), p. ej. contar_por_clase"
    if TOOL_MARK not in code or f"class {name}" not in code or not KIND_MARK.search(code):
        return (f"Una tool de RustGIS es una clase `{name}` con `parameters` (cada uno con su `kind`) y "
                f"`execute(self, ctx, params)` (plantilla: {TEMPLATE_TOOL}). Este codigo no lo es: no se puede "
                "guardar como tool.")
    return None


def prepare_inputs(params: dict[str, Any], parameters: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """Una capa puede darse por su nombre (capa del proyecto/ventana) o por la ruta de un archivo: el archivo se
    carga con --data y el parametro pasa a ser su nombre de capa (el nombre del archivo sin extension). Lanza
    ValueError si la ruta de una capa no existe."""
    layer_params = {p["name"] for p in parameters if p.get("type") in LAYER_KINDS}
    values, data = dict(params), []
    for name in layer_params & set(values):
        path = Path(str(values[name]))
        if path.suffix and path.is_file():
            data.append(str(path))
            values[name] = path.stem
        elif path.suffix and (path.is_absolute() or len(path.parts) > 1):
            raise ValueError(f"No existe el archivo de la capa '{name}': {path}")
    return values, data


def _cli_error(stderr: str, returncode: int) -> str:
    lines = [line.removeprefix(CLI_PREFIX) for line in stderr.strip().splitlines() if line.strip()]
    return "\n".join(lines[-15:]) or f"rustgis-cli termino con codigo {returncode}"


def run_cli(folder: Path, name: str, params: dict[str, Any], data: list[str], project: str | None,
            export_dir: Path, timeout: float) -> dict[str, Any]:
    """Ejecuta la tool con rustgis-cli cargando el plugin desde `folder` (sin instalarlo) y lee su resumen."""
    args = ["run", *(["--project", project] if project else [])]
    for path in data:
        args += ["--data", path]
    args += ["--plugin", str(folder), "--cmd", "gp.run=" + json.dumps({"tool": plugin.run_id(name), "params": params},
                                                                      ensure_ascii=False)]
    proc = plugin.cli_process(args, timeout=timeout, env={host.EXPORT_ENV: str(export_dir)})
    if isinstance(proc, str):
        return {"status": "error", "error": proc}
    if proc.returncode != 0:
        return {"status": "error", "error": _cli_error(proc.stderr, proc.returncode)}
    summary_file = export_dir / host.RESULT_FILE
    if not summary_file.is_file():
        return {"status": "error", "error": "RustGIS no ejecuto la tool: " + _cli_error(proc.stderr, proc.returncode)}
    return {"status": "ok", "result": json.loads(summary_file.read_text(encoding="utf-8"))}


def _validate(name: str, code: str, test_parameters: dict[str, Any]) -> dict[str, Any]:
    """Carga y ejecuta la tool nueva desde una carpeta temporal con los datos de prueba (no toca el plugin instalado)."""
    values = dict(test_parameters or {})
    extra_data, project = (values.pop(key, None) for key in RESERVED_TEST_KEYS)
    folder = Path(tempfile.mkdtemp(prefix="atlasgeoai_rustgis_tool_"))
    try:
        (folder / f"{name}.py").write_text(code, encoding="utf-8")
        loaded = plugin.write_plugin_isolated(folder)
        if "error" in loaded or f"{name}.py" in loaded.get("errors", {}):
            return {"status": "error", "error": loaded.get("error") or loaded["errors"][f"{name}.py"]}
        card = loaded["cards"][0]
        try:
            values, data = prepare_inputs(values, card["parameters"])
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        extras = [extra_data] if isinstance(extra_data, str) else list(extra_data or [])
        run = run_cli(folder, name, values, data + extras, project, folder / "salida", VALIDATE_TIMEOUT_S)
        if run["status"] != "ok":
            return run
        result = run["result"]
        result["layers"] = [{k: v for k, v in layer.items() if k != "path"} for layer in result.get("layers", [])]
        return {"status": "ok", **card, "result": result}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _card(name: str, report: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_id": tool_id(name), "name": name, "server": SERVER, "rustgis_id": plugin.run_id(name),
        "display_name": report.get("display_name") or name, "description": report.get("description") or "",
        "group": report.get("group") or "",
        "parameters": report.get("parameters") or [], "outputs": [],
        "run_tool": RUN_TOOL, "run_with": run_with(name), "updated": datetime.now().isoformat(timespec="seconds"),
    }


def save_impl(name: str, code: str, test_parameters: dict[str, Any], overwrite: bool = False,
              app_open: bool = False) -> dict[str, Any]:
    """Valida la tool con rustgis-cli y, si funciona, la instala en el plugin AtlasGeo-AI con su ficha."""
    problem = name_problem(name, code)
    if problem:
        return {"saved": False, "error": problem}
    dest = tools_folder() / f"{name}.py"
    if dest.is_file() and not overwrite:
        return {"saved": False, "error": f"Ya existe la tool {tool_id(name)}: reutilizala, o pasa overwrite=true para "
                                         "reemplazarla (la version anterior se archiva)."}
    report = _validate(name, code, test_parameters)
    if report.get("status") != "ok":
        return {"saved": False, "error": report.get("error") or "la tool fallo al validarla"}

    from atlasgeo_ai.tools import script_registry, tool_registry   # versiones en _versions/ y regla del grupo

    group_error = tool_registry.group_problem(report.get("group"))
    if group_error:
        return {"saved": False, "error": group_error}

    dest.parent.mkdir(parents=True, exist_ok=True)
    previous = script_registry.archive_previous(dest, code)
    dest.write_text(code, encoding="utf-8")
    card = _card(name, report)
    dest.with_suffix(CARD_SUFFIX).write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    regenerated = plugin.write_plugin_isolated(tools_folder())
    out: dict[str, Any] = {"saved": True, "tool_id": card["tool_id"], "path": str(dest), "card": card,
                           "test_result": report.get("result"), "rustgis_plugin": regenerated}
    if previous is not None:
        out["replaced_version"] = str(previous)
    out["rustgis_notice"] = _visibility_notice(name, previous is not None, app_open)
    return out


def _visibility_notice(name: str, replaced: bool, app_open: bool) -> str:
    """Cuando la vera el usuario en RustGIS (la app carga los plugins al arrancar)."""
    installed, problem = plugin.installed()
    if problem:
        return problem
    if installed is None:
        return ("El plugin AtlasGeo-AI no esta instalado en RustGIS: pidele al usuario `atlasgeo rustgis "
                "install-plugin` para verla en la caja de herramientas. Mientras, se ejecuta sin ventana.")
    if replaced:
        return ("Tool actualizada: RustGIS usa el codigo nuevo desde la proxima ejecucion; un cambio de nombre, grupo "
                "o parametros se ve en su caja AtlasGeo-AI al reiniciar la app.")
    if app_open:
        return (f"La tool '{name}' aparecera en la caja AtlasGeo-AI de RustGIS al reiniciar la app. "
                f"Mientras, {RUN_TOOL} la ejecuta sin ventana y carga el resultado en su mapa.")
    return "Aparecera en la caja AtlasGeo-AI la proxima vez que se abra RustGIS."


def card_of(name: str) -> dict[str, Any] | None:
    card = tools_folder() / f"{name}{CARD_SUFFIX}"
    if not (tools_folder() / f"{name}.py").is_file() or not card.is_file():
        return None
    return json.loads(card.read_text(encoding="utf-8"))


def run_standalone(name: str, params: dict[str, Any], output_dir: str | None, timeout: float) -> dict[str, Any]:
    """Ejecuta una tool instalada sin ventana; las capas resultado quedan en <output_dir>/<tool>_<fecha>/."""
    card = card_of(name)
    if card is None:
        return {"error": f"No existe la tool {tool_id(name)} (list_generated_scripts muestra las instaladas)."}
    if not output_dir:
        return {"error": "Sin ventana de RustGIS las capas resultado se guardan en archivos: indica output_dir "
                         "(una carpeta de salida del workspace; los datos originales no se tocan)."}
    try:
        values, data = prepare_inputs(params, card["parameters"])
    except ValueError as exc:
        return {"error": str(exc)}
    export_dir = Path(output_dir) / f"{name}_{datetime.now():%Y%m%d_%H%M%S}"
    run = run_cli(tools_folder(), name, values, data, None, export_dir, timeout)
    if run["status"] != "ok":
        return {"error": run["error"]}
    return {"status": "ok", "target": "standalone", "output_dir": str(export_dir), **run["result"]}
