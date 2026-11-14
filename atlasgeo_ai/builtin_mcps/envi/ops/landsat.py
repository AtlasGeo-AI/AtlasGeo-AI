"""Landsat 9 en versiones de ENVI que no lo reconocen: copia del MTL declarada como Landsat 8 (mismo OLI/TIRS)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_SPACECRAFT_RE = re.compile(r'^(\s*SPACECRAFT_ID\s*=\s*")LANDSAT_9(")', re.MULTILINE | re.IGNORECASE)


def prepare_landsat_impl(mtl_path: str) -> dict[str, Any]:
    """La copia queda JUNTO al original (las bandas se resuelven por nombre); el original no se toca."""
    src = Path(mtl_path)
    if not src.is_file():
        return {"error": f"No existe el archivo: {src}"}
    if "MTL" not in src.name.upper():
        return {"error": "Se espera el archivo de metadatos *_MTL.txt de la escena Landsat."}
    text = src.read_text(encoding="utf-8", errors="replace")
    if not re.search(r'SPACECRAFT_ID\s*=\s*"LANDSAT_9"', text, re.IGNORECASE):
        m = re.search(r'SPACECRAFT_ID\s*=\s*"([^"]+)"', text)
        return {"status": "ok", "changed": False, "mtl_path": str(src),
                "note": f"No es Landsat 9 (SPACECRAFT_ID={m.group(1) if m else 'desconocido'}): usa el MTL original."}
    patched = _SPACECRAFT_RE.sub(r"\1LANDSAT_8\2", text)
    dest = src.with_name(src.stem.replace("_MTL", "") + "_L8compat_MTL" + src.suffix)
    dest.write_text(patched, encoding="utf-8", newline="")
    bands = sorted({m.group(1) for m in re.finditer(r'FILE_NAME_BAND_\w+\s*=\s*"([^"]+)"', text)})
    missing = [b for b in bands if not (src.parent / b).exists()]
    out: dict[str, Any] = {
        "status": "ok", "changed": True, "mtl_path": str(dest), "original": str(src),
        "change": 'SPACECRAFT_ID "LANDSAT_9" -> "LANDSAT_8"',
        "next": "Abre con envi: run_envi_task(...) usando mtl_path como entrada raster (o e.OpenRaster).",
    }
    if missing:
        out["warning"] = f"Faltan {len(missing)} banda(s) referenciadas junto al MTL: {missing[:4]}"
    return out
