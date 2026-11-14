"""run_idl_code: codigo IDL libre (ultimo recurso) y avisos cuando se programa lo que ya es una ENVITask."""

from __future__ import annotations

import re
import uuid
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results
from atlasgeo_ai.builtin_mcps.envi.ops import display
from atlasgeo_ai.builtin_mcps.envi.session import manager

log = get_logger("envi-mcp", server_name="envi")

CODE_CALLS = {"n": 0}   # llamadas seguidas de codigo libre (vuelve a 0 al usar una tarea nativa)


def code_hint(code: str, cat: dict[str, dict[str, Any]]) -> list[str]:
    """Avisos cuando se programa lo que ya existe como tarea (para no reinventarlo en IDL)."""
    hints = []
    used = {m.group(1).lower() for m in re.finditer(r"ENVITask\(\s*['\"](\w+)['\"]", code)}
    known = sorted(t for t in used if t in cat)
    if known:
        hints.append(f"Las tareas {known} existen: run_envi_task(task_name, params) las ejecuta sin escribir IDL.")
    if "flaash" in code.lower() and "flaash" not in cat:
        hints.append("FLAASH no tiene ENVITask en esta instalacion: prueba RadiometricCalibration + DarkSubtractionCorrection/"
                     "QUAC, o la interfaz de ENVI. Emularlo en IDL es lento y propenso a errores.")
    CODE_CALLS["n"] += 1
    if CODE_CALLS["n"] >= 4:
        hints.append(f"Llevas {CODE_CALLS['n']} llamadas de codigo IDL: revisa search_envi_tasks / get_envi_task_details; "
                     "probablemente ya hay tarea para lo que sigues programando.")
    return hints


def run_code_impl(code: str, timeout: float, gui: bool = False, show: bool = True) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    pro_name = f"req_{uuid.uuid4().hex[:10]}"
    try:
        body = codegen.user_code_lines(code)   # variables ya definidas: e (ENVI), u (unidad de salida), tab
    except ValueError as exc:
        return {"status": "error", "error": str(exc)}
    if not body:
        return {"status": "error", "error": "No hay sentencias que ejecutar."}
    log.info("[envi] run_idl_code")
    res = manager.run_body(exe, pro_name, body, timeout, gui=gui)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = results.parse_lines(res["lines"])
    text = results.text_lines(res["lines"])
    try:
        hints = code_hint(code, catalog.catalog(str(exe)))
    except Exception:  # noqa: BLE001 - un aviso nunca debe romper la ejecucion
        hints = []
    extra = {"hints": hints} if hints else {}
    if error or not done:
        return {"status": "error", "error": error or "El codigo IDL no termino.", "output": text,
                "elapsed_s": res["elapsed_s"], **extra}
    result = {"status": "ok", "output": text, "outputs": outputs, "elapsed_s": res["elapsed_s"], **extra}
    # Al final, lo producido se carga en la vista de ENVI para que el usuario vea como quedo y continue.
    if show and not gui and manager.persistent():
        rasters = results.rasters_from_result(outputs, text)
        if rasters:
            result["displayed_paths"] = rasters
            display.show_into(result, rasters)
    return result
