# ==============================================================================
# SCRIPT_ID: lidar_classify_ml_device
# DESCRIPTION: Dispositivo del ML: detección de GPU NVIDIA/XGBoost y RAM disponible.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Dispositivo del ML: detección de GPU NVIDIA/XGBoost y RAM disponible."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


_GPU: dict[str, Any] = {}


def _nvidia() -> dict[str, Any] | None:
    """Nombre y VRAM (MB) de la GPU NVIDIA vía nvidia-smi; None si no hay driver/GPU."""
    import subprocess

    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=6).stdout.strip().splitlines()
        name, total, free, drv = [v.strip() for v in out[0].split(",")]
        return {"name": name, "total_mb": int(total), "free_mb": int(free), "driver": drv}
    except Exception:  # noqa: BLE001
        return None


def gpu_status(refresh: bool = False) -> dict[str, Any]:
    """¿Se puede entrenar/predecir en GPU? Comprueba de verdad (un entrenamiento mínimo): un driver antiguo
    o una GPU no soportada hacen que XGBoost caiga en silencio a CPU, y eso NO cuenta como GPU."""
    if _GPU and not refresh:
        nv = _nvidia()
        return {**_GPU, "free_mb": nv["free_mb"] if nv else _GPU.get("free_mb")}
    info: dict[str, Any] = {"available": False, "name": None, "total_mb": None, "free_mb": None, "reason": ""}
    nv = _nvidia()
    if nv is None:
        info["reason"] = "no hay GPU NVIDIA o driver (nvidia-smi)"
    else:
        info.update(name=nv["name"], total_mb=nv["total_mb"], free_mb=nv["free_mb"])
        try:
            import warnings

            import xgboost as xgb
        except ImportError:
            info["reason"] = "xgboost no instalado (atlasgeo install extras lidar)"
        else:
            try:
                X = np.random.default_rng(0).random((400, 4)).astype(np.float32)
                y = (X[:, 0] > 0.5).astype(int)
                with warnings.catch_warnings(record=True) as w:
                    warnings.simplefilter("always")
                    xgb.XGBClassifier(n_estimators=2, tree_method="hist", device="cuda").fit(X, y)
                bad = [str(x.message) for x in w if "GPU" in str(x.message) or "CUDA" in str(x.message)]
                if bad:
                    info["reason"] = f"la GPU no es utilizable con esta versión de XGBoost (driver {nv['driver']}): actualiza el driver NVIDIA"
                else:
                    info["available"] = True
            except Exception as exc:  # noqa: BLE001
                info["reason"] = f"CUDA no funciona ({str(exc).splitlines()[0][:120]})"
    _GPU.clear()
    _GPU.update(info)
    return dict(info)


def resolve_device(pref: str = "auto") -> tuple[str, str]:
    """('gpu'|'cpu', descripción legible). pref: auto (GPU si funciona) | gpu (GPU o aviso+CPU) | cpu."""
    pref = (pref or "auto").strip().lower()
    if pref == "cpu":
        return "cpu", "CPU (elegido)"
    g = gpu_status()
    if g["available"]:
        return "gpu", f"GPU {g['name']} ({g['free_mb']} MB libres)"
    why = g["reason"] or "sin GPU"
    return "cpu", f"CPU (RAM del equipo): {why}"


def _avail_ram() -> int:
    try:
        import psutil

        return int(psutil.virtual_memory().available)
    except Exception:  # noqa: BLE001
        return 4 * 1024**3


@dataclass
class MemoryLimits:
    """Tamaños que dependen de la RAM libre; los módulos del ML los leen de `LIMITS` en cada uso."""
    chunk: int = 60_000                   # puntos por lote en las consultas kNN
    max_core_points: int = 4_000_000      # sobre este tamaño se clasifica un núcleo y se propaga al resto


LIMITS = MemoryLimits()


def _tune_memory() -> None:
    """Ajusta lotes y tamaño del núcleo a la RAM libre AHORA: en equipos justos procesa en trozos más chicos."""
    avail = _avail_ram()
    LIMITS.chunk = int(min(max(avail * 0.15 / 2500, 10_000), 200_000))              # ~2.5 KB por punto en un lote kNN
    LIMITS.max_core_points = int(min(max(avail * 0.35 / 450, 400_000), 4_000_000))  # ~450 B por punto (rasgos + árbol)
