# ==============================================================================
# SCRIPT_ID: cli_comandos_md_tests
# DESCRIPTION: COMANDOS.md documenta TODOS los comandos y opciones del parser: si se anade o cambia un comando sin
#   documentarlo, este test falla (la guia no puede quedar desactualizada).
# INPUTS: {}
# OUTPUTS: {"asserts": "ningun comando ni opcion sin documentar"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.views.cli.parser import build_parser  # noqa: E402

DOC = Path(__file__).resolve().parents[4] / "COMANDOS.md"


def _walk(parser: argparse.ArgumentParser, prefix: str = ""):
    """(comando completo, opciones largas) de cada subcomando del parser."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                full = f"{prefix} {name}".strip()
                options = [o for a in sub._actions for o in a.option_strings if o.startswith("--") and o != "--help"]
                yield full, options
                yield from _walk(sub, full)


@pytest.mark.skipif(not DOC.is_file(), reason="COMANDOS.md no viaja en el paquete instalado")
def test_comandos_md_documenta_cada_comando_y_opcion():
    doc = DOC.read_text(encoding="utf-8")
    sin_comando, sin_opcion = [], []
    for command, options in _walk(build_parser()):
        if not re.search(rf"\b{re.escape(command)}\b", doc):
            sin_comando.append(command)
        sin_opcion += [f"{command} {opt}" for opt in options if opt not in doc]
    assert not sin_comando, f"comandos sin documentar en COMANDOS.md: {sin_comando}"
    assert not sin_opcion, f"opciones sin documentar en COMANDOS.md: {sin_opcion}"
