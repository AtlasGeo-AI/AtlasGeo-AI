"""MA-24: los errores de las tools de ArcGIS Pro traen `error` (como los demas servidores) sin perder `status`,
`error_type` y `message`."""

from __future__ import annotations

import ast
from pathlib import Path

from atlasgeo_ai.builtin_mcps.arcgispro.arcgis_mcp import server

SERVER = Path(server.__file__)


def test_failed_agrega_error_y_conserva_lo_demas():
    out = server._failed({"status": "error", "error_type": "BridgeNotActive", "message": "sin puente", "pid": 3})
    assert out == {"status": "error", "error_type": "BridgeNotActive", "message": "sin puente", "pid": 3,
                   "error": "sin puente"}


def test_ningun_error_literal_sale_sin_pasar_por_failed():
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    sueltos = [node.lineno for node in ast.walk(tree)
               if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict)
               and any(isinstance(k, ast.Constant) and k.value == "status" and isinstance(v, ast.Constant)
                       and v.value == "error" for k, v in zip(node.value.keys, node.value.values))]
    assert sueltos == []
