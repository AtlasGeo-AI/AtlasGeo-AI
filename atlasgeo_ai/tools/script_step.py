# ==============================================================================
# SCRIPT_ID: script_step
# DESCRIPTION: Caja «Script» de las recetas de AtlasGeo: ejecuta un script Python o JavaScript (escrito en la caja o
#   cargado de un archivo .py/.js) en el sandbox de AtlasGeo, sin elegir servidor ni programa. El script recibe sus
#   datos ya resueltos (ARGS, WORKSPACE, OUTPUTS) y, si su ultima linea impresa es un objeto JSON, sus campos son el
#   resultado de la caja (p. ej. {"path": "..."}) para las cajas siguientes. Corre en la carpeta del job (queda el
#   script ejecutado) y escribe sus productos en outputs/ del workspace.
# INPUTS: {"language": "py|js", "code": "str", "file": "str ruta .py/.js", "args": "dict", "workspace": "dict"}
# OUTPUTS: {"dict": "campos del JSON final + stdout, exit_code, produced_files"}
# DEPENDENCIES: [executor.sandbox]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

LANGUAGES = {"py": ".py", "js": ".js"}
MAX_CODE_CHARS = 200_000
STDOUT_TAIL = 4000
# Variables listas para usar al comienzo del script (los datos llegan en un JSON como primer argumento); en Python
# `json` ya esta importado para imprimir el resultado.
CONTEXT_FILE = "atlas_context.json"
_PRELUDE = {
    "py": ("import json\nimport sys as _atlas_sys\n"
           "_ATLAS = json.load(open(_atlas_sys.argv[1], encoding='utf-8'))\n"
           "ARGS, WORKSPACE, OUTPUTS = _ATLAS['args'], _ATLAS['workspace'], _ATLAS['outputs']\n"),
    "js": ("const _ATLAS = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));\n"
           "const ARGS = _ATLAS.args, WORKSPACE = _ATLAS.workspace, OUTPUTS = _ATLAS.outputs;\n"),
}


class ScriptError(RuntimeError):
    """El script no se pudo preparar o termino con error (el mensaje va al usuario)."""


def language_of(step: dict[str, Any]) -> str:
    """Lenguaje de la caja: el elegido, o el de la extension del archivo cargado."""
    lang = str(step.get("language") or "").lower()
    if lang in LANGUAGES:
        return lang
    suffix = Path(str(step.get("file") or "")).suffix.lower()
    return next((k for k, ext in LANGUAGES.items() if ext == suffix), "py")


def source_of(step: dict[str, Any], file_path: str | None) -> str:
    """Codigo de la caja: el escrito en ella o el del archivo (leido al ejecutar, asi se usa su version actual)."""
    if file_path:
        path = Path(file_path)
        if path.suffix.lower() not in LANGUAGES.values() or not path.is_file():
            raise ScriptError(f"El archivo de script no existe o no es .py/.js: {file_path}")
        code = path.read_text(encoding="utf-8")
    else:
        code = str(step.get("code") or "")
    if not code.strip():
        raise ScriptError("La caja Script no tiene codigo: escribelo o carga un archivo .py/.js.")
    if len(code) > MAX_CODE_CHARS:
        raise ScriptError(f"El script supera {MAX_CODE_CHARS} caracteres.")
    return code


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

    language = language_of(step)
    outputs = Path(workspace["path"]) / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)
    context = workdir / CONTEXT_FILE
    context.write_text(json.dumps({"args": args, "workspace": workspace, "outputs": str(outputs)},
                                  ensure_ascii=False, default=str), encoding="utf-8")
    res = await Sandbox(logger=logger, base_dir=workdir.parent).run_code(
        _PRELUDE[language] + code, language=language, script_id=step["id"], args=[str(context)],
        timeout=timeout, workdir=workdir)
    if not res.success:
        detail = res.error or (res.stderr or "").strip()[-1500:] or f"codigo de salida {res.exit_code}"
        raise ScriptError(f"El script fallo: {detail}")
    return {**parse_result(res.stdout), "stdout": res.stdout[-STDOUT_TAIL:], "exit_code": res.exit_code,
            "produced_files": [f for f in res.produced_files if f.get("path") != CONTEXT_FILE], "language": language}
