"""Modo headless: `metashape.exe -r run_in_metashape.py <request.json>` ejecuta UNA operacion y sale.

El pedido lleva `response` (donde escribir el resultado) y, si es un job, `job_dir` (progress.json)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

from .jsonio import read_json, write_json


def main(argv: List[str]) -> int:
    args = [a for a in argv if not a.startswith("-")]
    if not args:
        print("uso: run_in_metashape.py request.json", file=sys.stderr)
        return 2
    req_path = Path(args[-1])
    req = read_json(req_path)
    if not isinstance(req, dict):
        write_json(req_path.with_suffix(".out.json"), {"ok": False, "error": f"pedido ilegible: {req_path}"})
        return 2
    response = Path(req.get("response") or req_path.with_suffix(".out.json"))
    try:
        import Metashape as M
    except Exception as exc:  # noqa: BLE001
        write_json(response, {"ok": False, "error": f"No se pudo importar Metashape: {type(exc).__name__}: {exc}"})
        return 1
    from .dispatch import run

    res = run(M, M.Document(), req, live=False)
    write_json(response, res)
    return 0 if res.get("ok") else 1
