# ==============================================================================
# SCRIPT_ID: workflow_args
# DESCRIPTION: Nombres de los argumentos de las tools de workflows del gateway (workflow_list/info/validate/run/
#   save/job y job_confirmation). Los nombres son en ingles; los anteriores en espanol se siguen aceptando y se
#   traducen al entrar, para que no se rompan las propuestas guardadas en confirmaciones.json, las recetas ni los
#   clientes que aun los usen. Si llegan los dos, gana el nombre en ingles.
# INPUTS: {"args": "dict argumentos de la tool"}
# OUTPUTS: {"dict": "argumentos con los nombres en ingles"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

LEGACY_ARGS = {
    "nombre": "name", "parametros": "parameters", "desde_paso": "from_step", "herramienta": "tool",
    "solo_validar": "validate_only", "forzar": "force", "calibracion_fija": "fixed_calibration",
    "confirmar_sobrescritura": "confirm_overwrite", "estado": "state", "texto": "text", "receta": "recipe",
    "sobrescribir": "overwrite", "accion": "action", "propuesta": "proposal", "reintento": "retry",
}
LEGACY_ACTIONS = {"estado": "status", "cancelar": "cancel", "proponer": "propose", "aprobar": "approve",
                  "rechazar": "reject"}
# Argumentos de workflow_run que una propuesta (job_confirmation) puede cambiar para el reintento.
RETRY_ARGS = ("project", "from_step", "target", "force", "parameters", "tool", "output_dir", "fixed_calibration",
              "confirm_overwrite")


def english(args: dict[str, Any] | None) -> dict[str, Any]:
    """Argumentos con los nombres en ingles (los antiguos en espanol se traducen; el ingles gana si llegan ambos)."""
    args = dict(args or {})
    out = {k: v for k, v in args.items() if k not in LEGACY_ARGS}
    for old, new in LEGACY_ARGS.items():
        if old in args and new not in out:
            out[new] = args[old]
    if isinstance(out.get("action"), str):
        out["action"] = LEGACY_ACTIONS.get(out["action"], out["action"])
    if isinstance(out.get("retry"), dict):
        out["retry"] = english(out["retry"])
    return out
