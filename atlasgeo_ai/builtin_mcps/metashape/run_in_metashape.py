"""Entrada para `metashape.exe -r run_in_metashape.py <request.json>` (o un Python con la rueda Metashape).

Metashape ejecuta este archivo como script suelto: se agrega su carpeta al path para importar el paquete
`atlasgeo_metashape` (que no depende de atlasgeo_ai)."""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0]))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from atlasgeo_metashape import entry  # noqa: E402

if __name__ == "__main__":
    sys.exit(entry.main(sys.argv[1:]))
