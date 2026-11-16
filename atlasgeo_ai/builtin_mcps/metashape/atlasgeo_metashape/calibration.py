"""Calibracion de la camara: fijarla desde el EXIF y detectar cuando la autocalibracion degenera.

En vuelos solo nadir sin GCP la focal y la altura del bloque se compensan entre si: la autocalibracion puede llevar
la focal a una fraccion de la real y aplastar el DEM aunque el error de las camaras salga 0. Sin dependencias de
los modulos `ops_*` (lo usan la etapa `align`, los workflows y la calidad).
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

from .context import OpError

# Deriva maxima de la focal ajustada respecto del EXIF antes de dar el bloque por degenerado: una camara real se
# autocalibra a pocos % del EXIF.
DERIVA_FOCAL_MAX_PCT = 25.0


def fix_calibration(M: Any, ch: Any) -> List[str]:
    """Fija la calibracion de cada camara (sin autocalibracion) partiendo de la focal y el pixel del EXIF.
    Sin EXIF se usa la calibracion que ya tenga la camara."""
    fixed = []
    for sensor in ch.sensors:
        focal, pixel = getattr(sensor, "focal_length", None), getattr(sensor, "pixel_width", None)
        if focal and pixel:
            cal = M.Calibration()
            cal.width, cal.height = sensor.width, sensor.height
            cal.f = float(focal) / float(pixel)
        elif getattr(getattr(sensor, "calibration", None), "f", None):
            cal = sensor.calibration
        else:
            raise OpError(f"La cámara '{sensor.label}' no tiene focal ni tamaño de píxel en el EXIF ni una "
                          "calibración previa: indícalos en Metashape (Herramientas > Calibración de cámara).")
        sensor.user_calib = cal
        sensor.fixed_calibration = True
        fixed.append(sensor.label)
    return fixed


def focal_drift(sensors: Iterable[Any]) -> List[Dict[str, Any]]:
    """Focal ajustada vs la del EXIF (focal mm / pixel mm) por sensor. Sin EXIF o sin calibrar no se informa."""
    out = []
    for s in sensors:
        focal, pixel = getattr(s, "focal_length", None), getattr(s, "pixel_width", None)
        f = getattr(getattr(s, "calibration", None), "f", None)
        if not (focal and pixel and f):
            continue
        exif = float(focal) / float(pixel)
        out.append({"sensor": s.label, "f_exif_px": round(exif, 1), "f_px": round(float(f), 1),
                    "deriva_pct": round(100.0 * (float(f) - exif) / exif, 1),
                    "fija": bool(getattr(s, "fixed_calibration", False))})
    return out


def focal_collapse(sensors: Iterable[Any]) -> List[Dict[str, Any]]:
    """Sensores autocalibrados cuya focal se alejo del EXIF mas de DERIVA_FOCAL_MAX_PCT (bloque degenerado)."""
    return [d for d in focal_drift(sensors) if not d["fija"] and abs(d["deriva_pct"]) > DERIVA_FOCAL_MAX_PCT]
