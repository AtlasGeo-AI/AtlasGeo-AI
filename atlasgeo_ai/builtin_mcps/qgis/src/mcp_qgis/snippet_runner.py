"""Fragmentos PyQGIS FIJOS (``snippets/<nombre>.py``): revisados, no escritos por el LLM, y ejecutados en QGIS."""

import os
from typing import Any

from src.mcp_qgis import connection



SNIPPETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snippets")


def build_snippet(name: str, **params: Any) -> str:
    """Fragmento PyQGIS FIJO (snippets/<name>.py) con sus parametros antepuestos como `P = {...}`."""
    with open(os.path.join(SNIPPETS_DIR, f"{name}.py"), encoding="utf-8") as fh:
        return f"P = {params!r}\n" + fh.read()


async def run_snippet(code: str) -> dict:
    """Ejecuta un fragmento PyQGIS FIJO y revisado (no del LLM) y devuelve su `_result`."""
    res = await connection.send("execute_code", {"code": code})
    if isinstance(res, dict):
        for key in ("result", "_result", "output"):
            if isinstance(res.get(key), dict):
                return res[key]
    return res if isinstance(res, dict) else {"result": res}
