"""Fragmentos PyQGIS FIJOS (``snippets/<nombre>.py``): revisados, no escritos por el LLM, y ejecutados en QGIS."""

import os
from typing import Any

from atlasgeo_ai.builtin_mcps.qgis.mcp_qgis import connection, headless



SNIPPETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "snippets")


def _read_snippet(name: str) -> str:
    with open(os.path.join(SNIPPETS_DIR, f"{name}.py"), encoding="utf-8") as fh:
        return fh.read()


def build_snippet(name: str, *, prelude: tuple[str, ...] = (), **params: Any) -> str:
    """Fragmento PyQGIS FIJO (snippets/<name>.py) con sus parametros antepuestos como `P = {...}`.
    `prelude`: snippets de funciones comunes (p. ej. "_layout_common") que se anteponen al fragmento."""
    parts = [f"P = {params!r}"] + [_read_snippet(common) for common in prelude] + [_read_snippet(name)]
    return "\n".join(parts)


async def run_snippet(code: str) -> dict:
    """Ejecuta un fragmento PyQGIS FIJO y revisado (no del LLM) y devuelve su `_result`."""
    res = await connection.send(headless.CODE_COMMAND, {"code": code})
    if isinstance(res, dict):
        for key in ("result", "_result", "output"):
            if isinstance(res.get(key), dict):
                # Sin ventana se conserva el modo: quien lo usa sabe que no hay mapa donde cargar las salidas.
                return {**res[key], "mode": res["mode"]} if res.get("mode") else res[key]
    return res if isinstance(res, dict) else {"result": res}
