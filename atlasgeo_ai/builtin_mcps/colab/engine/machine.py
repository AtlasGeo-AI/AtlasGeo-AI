# ==============================================================================
# SCRIPT_ID: colab_machine
# DESCRIPTION: Ejecutar funciones de AtlasGeo dentro de la maquina de Colab y leer su resultado: el codigo corre fuera
#   del historial del usuario (`run_internal`), recibe sus parametros como JSON y responde una linea marcada con
#   RESULT_MARKER. Lo usan Drive (transferencias) y las funciones espaciales (capas, vista en mapa).
# INPUTS: {"source": "codigo que define la funcion", "function": "su nombre", "params": "dict JSON"}
# OUTPUTS: {"Any": "lo que la funcion devolvio, ya decodificado"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================
"""Funciones de AtlasGeo ejecutadas en la maquina de Colab."""

from __future__ import annotations

import json
from typing import Any, Protocol

from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError

RESULT_MARKER = "ATLASGEO_RESULT "
ERROR_KEY = "__atlas_error__"          # un error esperado (dato del usuario) vuelve como mensaje, no como traceback


class KernelRunner(Protocol):
    """Lo que necesitan estos modulos de la sesion de Colab: ejecutar codigo de AtlasGeo fuera del historial."""

    def run_internal(self, code: str, idle_timeout: float) -> list[dict[str, Any]]: ...


def result_of(raw: list[dict[str, Any]], what: str) -> Any:
    """Decodifica la linea de resultado que imprimio el codigo de la maquina."""
    text = "".join(str(o.get("text") or "") for o in raw if o.get("output_type") == "stream")
    line = next((ln for ln in reversed(text.splitlines()) if ln.startswith(RESULT_MARKER)), None)
    if line is None:
        raise ColabError(f"La maquina no informo el resultado de {what}.")
    value = json.loads(line[len(RESULT_MARKER):])
    if isinstance(value, dict) and ERROR_KEY in value:
        raise ColabError(str(value[ERROR_KEY]))
    return value


def call(runner: KernelRunner, source: str, function: str, params: dict[str, Any], *, what: str,
         idle_timeout: float) -> Any:
    """Define `function` (en `source`) en el kernel, la llama con `params` y la borra. Un ValueError de la funcion
    llega como ColabError con su mensaje."""
    code = (f"{source}\n"
            f"try:\n"
            f"    try:\n"
            f"        __atlas_out = {function}({json.dumps(params)!r})\n"
            f"    except ValueError as __atlas_exc:\n"
            f"        __atlas_out = {{{ERROR_KEY!r}: str(__atlas_exc)}}\n"
            f"    print({RESULT_MARKER!r} + __import__('json').dumps(__atlas_out, default=str))\n"
            f"finally:\n"
            f"    del {function}\n"
            f"    globals().pop('__atlas_out', None)\n")
    return result_of(runner.run_internal(code, idle_timeout), what)
