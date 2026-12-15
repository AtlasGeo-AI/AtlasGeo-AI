"""COMANDOS.md documenta TODOS los comandos y opciones del parser: si se anade o cambia un comando sin
documentarlo, este test falla (la guia no puede quedar desactualizada). Una opcion cuenta como documentada solo si
aparece en una seccion de COMANDOS.md que nombra SU comando (`--nombre` de otro comando no la cubre)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.views.cli.parser import build_parser

DOC = Path(__file__).resolve().parents[4] / "COMANDOS.md"
_HEADING = re.compile(r"(?m)^(?=#{1,4} )")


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
    sections = _HEADING.split(DOC.read_text(encoding="utf-8"))
    sin_comando, sin_opcion = [], []
    for command, options in _walk(build_parser()):
        named = re.compile(rf"\b{re.escape(command)}\b")
        own = "\n".join(s for s in sections if named.search(s))
        if not own:
            sin_comando.append(command)
        sin_opcion += [f"{command} {opt}" for opt in options
                       if not re.search(rf"(?<![\w-]){re.escape(opt)}(?![\w-])", own)]
    assert not sin_comando, f"comandos sin documentar en COMANDOS.md: {sin_comando}"
    assert not sin_opcion, f"opciones sin documentar en COMANDOS.md: {sin_opcion}"
