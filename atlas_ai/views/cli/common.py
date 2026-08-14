# ==============================================================================
# SCRIPT_ID: views_cli_common
# DESCRIPTION: Helpers compartidos de la vista CLI de AtlasAI: impresion
#   JSON/plano (_print), deteccion de terminal interactiva (_interactive) y
#   creacion rapida de argparse.Namespace (_ns) para el menu. Sin dependencias.
# INPUTS: {"obj": "any", "kwargs": "dict"}
# OUTPUTS: {"stdout": "salida formateada", "argparse.Namespace": "objeto ns"}
# DEPENDENCIES: [argparse, json, sys]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import json
import sys


def _print(obj) -> None:
    if isinstance(obj, dict) or isinstance(obj, list):
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(obj)


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _ns(**kwargs) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


__all__ = ["_print", "_interactive", "_ns"]