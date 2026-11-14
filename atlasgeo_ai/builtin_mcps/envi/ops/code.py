"""run_idl_code: codigo IDL libre (ultimo recurso) y avisos cuando se programa lo que ya es una ENVITask."""

from __future__ import annotations

import re
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
from atlasgeo_ai.builtin_mcps.envi.idl import codegen, results
from atlasgeo_ai.builtin_mcps.envi.ops import display
from atlasgeo_ai.builtin_mcps.envi.session import manager

log = get_logger("envi-mcp", server_name="envi")

HINT_AFTER_CALLS = 4     # tras tantas llamadas seguidas de codigo libre se recuerda buscar una tarea nativa
_CODE_CALLS = {"n": 0}   # llamadas seguidas de codigo libre (vuelve a 0 al usar una tarea nativa)
_TASK_CALL_RE = re.compile(r"ENVITask\(\s*['\"](\w+)['\"]")


def reset_code_calls() -> None:
    _CODE_CALLS["n"] = 0


def code_hint(code: str, cat: dict[str, dict[str, Any]]) -> list[str]:
    """Avisos cuando se programa lo que ya existe como tarea (para no reinventarlo en IDL)."""
    hints = []
    used = {m.group(1).lower() for m in _TASK_CALL_RE.finditer(code)}
    known = sorted(t for t in used if t in cat)
    if known:
        hints.append(f"Las tareas {known} existen: run_envi_task(task_name, params) las ejecuta sin escribir IDL.")
    if "flaash" in code.lower() and "flaash" not in cat:
        hints.append("FLAASH no tiene ENVITask en esta instalacion: prueba RadiometricCalibration + DarkSubtractionCorrection/"
                     "QUAC, o la interfaz de ENVI. Emularlo en IDL es lento y propenso a errores.")
    _CODE_CALLS["n"] += 1
    if _CODE_CALLS["n"] >= HINT_AFTER_CALLS:
        hints.append(f"Llevas {_CODE_CALLS['n']} llamadas de codigo IDL: revisa search_envi_tasks / get_envi_task_details; "
                     "probablemente ya hay tarea para lo que sigues programando.")
    return hints


def run_code_impl(code: str, timeout: float, gui: bool = False, show: bool = True) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    try:
        body = codegen.user_code_lines(code)   # variables ya definidas: e (ENVI), u (unidad de salida), tab
    except ValueError as exc:
        return {"status": "error", "error": str(exc)}
    if not body:
        return {"status": "error", "error": "No hay sentencias que ejecutar."}
    log.info("run_idl_code (%d sentencias)", len(body))
    res = manager.run_body(exe, body, timeout, gui=gui)
    if "error" in res:
        return {"status": "error", **res}
    outputs, error, done = results.parse_lines(res["lines"])
    text = results.text_lines(res["lines"])
    try:
        hints = code_hint(code, catalog.catalog(str(exe)))
    except Exception:  # noqa: BLE001 - un aviso nunca debe romper la ejecucion
        log.warning("no se pudieron calcular los avisos de run_idl_code", exc_info=True)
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
