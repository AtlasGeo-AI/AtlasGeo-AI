# ==============================================================================
# SCRIPT_ID: script_step
# DESCRIPTION: Caja «Script» de las recetas de AtlasGeo: ejecuta un script Python (escrito en la caja o cargado de
#   un archivo .py) en el sandbox de AtlasGeo, sin elegir servidor ni programa. Antes de ejecutarlo pasa la misma
#   revision de seguridad que run_generated_script (executor.ast_inspector). El script recibe sus
#   datos ya resueltos (ARGS, WORKSPACE, OUTPUTS) y, si su ultima linea impresa es un objeto JSON, sus campos son el
#   resultado de la caja (p. ej. {"path": "..."}) para las cajas siguientes. Corre en la carpeta del job (queda el
#   script ejecutado) y escribe sus productos en outputs/ del workspace.
# INPUTS: {"code": "str", "file": "str ruta .py", "args": "dict", "workspace": "dict"}
# OUTPUTS: {"dict": "campos del JSON final + stdout, exit_code, produced_files"}
# DEPENDENCIES: [executor.sandbox, executor.ast_inspector, tools.recipes]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from atlasgeo_ai.executor.ast_inspector import inspect as ast_inspect
from atlasgeo_ai.tools.recipes import SCRIPT_MAX_CHARS, SCRIPT_SUFFIX

logger = logging.getLogger(__name__)

LANGUAGE = "py"
STDOUT_TAIL = 4000
# Variables listas para usar al comienzo del script (los datos llegan en un JSON como primer argumento); `json` ya
# esta importado para imprimir el resultado. El preludio es de AtlasGeo: la revision de seguridad mira solo el
# codigo del usuario.
CONTEXT_FILE = "atlas_context.json"
_PRELUDE = ("import json\nimport sys as _atlas_sys\n"
            "with open(_atlas_sys.argv[1], encoding='utf-8') as _atlas_f:\n    _ATLAS = json.load(_atlas_f)\n"
            "ARGS, WORKSPACE, OUTPUTS = _ATLAS['args'], _ATLAS['workspace'], _ATLAS['outputs']\n")


class ScriptError(RuntimeError):
    """El script no se pudo preparar o termino con error (el mensaje va al usuario)."""


def source_of(step: dict[str, Any], file_path: str | None) -> str:
    """Codigo de la caja: el escrito en ella o el del archivo (leido al ejecutar, asi se usa su version actual)."""
    if file_path:
        path = Path(file_path)
        if path.suffix.lower() != SCRIPT_SUFFIX or not path.is_file():
            raise ScriptError(f"El archivo de script no existe o no es {SCRIPT_SUFFIX}: {file_path}")
        code = path.read_text(encoding="utf-8")
    else:
        code = str(step.get("code") or "")
    if not code.strip():
        raise ScriptError(f"La caja Script no tiene codigo: escribelo o carga un archivo {SCRIPT_SUFFIX}.")
    if len(code) > SCRIPT_MAX_CHARS:
        raise ScriptError(f"El script supera {SCRIPT_MAX_CHARS} caracteres.")
    return code


def check_safety(code: str) -> None:
    """Revision de seguridad de run_generated_script: rechaza comandos del sistema, procesos, red no declarada,
    eval/exec e importaciones dinamicas antes de ejecutar."""
    violations = ast_inspect(code)
    if violations:
        raise ScriptError("El script no pasa la revision de seguridad: " + "; ".join(v.message for v in violations))


def parse_result(stdout: str) -> dict[str, Any]:
    """Campos de la ultima linea impresa si es un objeto JSON (vacio si no)."""
    for line in reversed(stdout.strip().splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


async def run(step: dict[str, Any], code: str, args: dict[str, Any], workspace: dict[str, Any], workdir: Path,
              timeout: float | None = None) -> dict[str, Any]:
    """Ejecuta el script en `workdir` con el sandbox de AtlasGeo y devuelve su resultado."""
    from atlasgeo_ai.executor.sandbox import Sandbox

    check_safety(code)
    outputs = Path(workspace["path"]) / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)
    context = workdir / CONTEXT_FILE
    context.write_text(json.dumps({"args": args, "workspace": workspace, "outputs": str(outputs)},
                                  ensure_ascii=False, default=str), encoding="utf-8")
    res = await Sandbox(logger=logger, base_dir=workdir.parent).run_code(
        _PRELUDE + code, language=LANGUAGE, script_id=step["id"], args=[str(context)],
        timeout=timeout, workdir=workdir)
    if not res.success:
        detail = res.error or (res.stderr or "").strip()[-1500:] or f"codigo de salida {res.exit_code}"
        raise ScriptError(f"El script fallo: {detail}")
    return {**parse_result(res.stdout), "stdout": res.stdout[-STDOUT_TAIL:], "exit_code": res.exit_code,
            "produced_files": [f for f in res.produced_files if f.get("path") != CONTEXT_FILE]}
