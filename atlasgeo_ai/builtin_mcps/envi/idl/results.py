"""Lectura de lo que devuelve ENVI: lineas OUT/ERR/DONE y rasters producidos."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

RASTER_EXT = {".dat", ".tif", ".tiff", ".img", ".jp2"}
_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s'\"<>|]+?\.(?:dat|tif|tiff|img|hdr|jp2)", re.IGNORECASE)
_NUM = r"-?\d*\.?\d+([eE][-+]?\d+)?"


def coerce(val: str) -> Any:
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(_NUM, val):
        return float(val)
    if "," in val and all(re.fullmatch(_NUM, p) for p in val.split(",")):
        return [float(p) for p in val.split(",")]
    return val


def parse_lines(lines: list[str]) -> tuple[dict[str, Any], str | None, bool]:
    outputs: dict[str, Any] = {}
    error = None
    done = False
    for line in lines:
        parts = line.split("\t")
        if parts[0] == "ERR":
            error = " ".join(parts[1:]).strip() or "error desconocido de ENVI"
        elif parts[0] == "DONE":
            done = True
        elif parts[0] == "OUT" and len(parts) >= 3:
            name, val = parts[1].lower(), parts[2]
            item: Any = {"path": val, "size_cols_rows_bands": parts[3]} if len(parts) >= 4 else coerce(val)
            if name in outputs:
                outputs[name] = (outputs[name] if isinstance(outputs[name], list) else [outputs[name]]) + [item]
            else:
                outputs[name] = item
    return outputs, error, done


def text_lines(lines: list[str]) -> list[str]:
    """Lineas libres que escribio el codigo (sin las de protocolo)."""
    return [line for line in lines if line.split("\t")[0] not in ("OUT", "DONE", "ERR")]


def output_rasters(outputs: dict[str, Any]) -> list[str]:
    """Rasters de salida de una tarea (OUT con dimensiones) que existen en disco."""
    return [o["path"] for v in outputs.values() for o in (v if isinstance(v, list) else [v])
            if isinstance(o, dict) and "size_cols_rows_bands" in o and Path(str(o["path"])).exists()]


def rasters_from_result(outputs: dict[str, Any], lines: list[str]) -> list[str]:
    """Rasters que el codigo produjo (salidas OUT o rutas impresas) y que existen en disco, para mostrarlos al final."""
    cands: list[str] = []
    for v in outputs.values():
        for o in (v if isinstance(v, list) else [v]):
            if isinstance(o, dict) and o.get("path"):
                cands.append(str(o["path"]))
            elif isinstance(o, str):
                cands.append(o)
    for line in lines:
        cands += _PATH_RE.findall(line)
    found: list[str] = []
    for c in cands:
        path = Path(c.strip())
        if path.suffix.lower() == ".hdr":      # el header acompana al binario .dat/.img
            for ext in (".dat", ".img", ""):
                alt = path.with_suffix(ext)
                if alt != path and alt.is_file():
                    path = alt
                    break
        if path.suffix.lower() in RASTER_EXT and path.is_file() and str(path) not in found:
            found.append(str(path))
    return found
