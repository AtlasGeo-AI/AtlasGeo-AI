"""Los modulos del paquete se documentan con su docstring, no con la cabecera de contrato.

La cabecera ``SCRIPT_ID / DESCRIPTION / INPUTS ...`` (Regla 2.2) es para los scripts que el usuario guarda en su
Biblioteca: alli la valida el sandbox y la indexa el cerebro. En el codigo del paquete solo duplicaria el docstring,
la firma y los imports, y se desactualizaria sin que nada lo detecte.
"""

from __future__ import annotations

import re
from pathlib import Path

import atlasgeo_ai

_PACKAGE = Path(atlasgeo_ai.__file__).resolve().parent
_HEADER = re.compile(r"^# SCRIPT_ID:", re.MULTILINE)
_HEAD_LINES = 15


def _head(path: Path) -> str:
    with path.open(encoding="utf-8", errors="replace") as fh:
        return "".join(line for _, line in zip(range(_HEAD_LINES), fh))


def test_ningun_modulo_del_paquete_abre_con_la_cabecera_de_contrato():
    offenders = sorted(
        str(p.relative_to(_PACKAGE)) for p in _PACKAGE.rglob("*.py") if _HEADER.search(_head(p))
    )
    assert not offenders, "Usa un docstring de modulo en lugar de la cabecera SCRIPT_ID: " + ", ".join(offenders)
