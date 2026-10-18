# ==============================================================================
# SCRIPT_ID: lidar_ml_classify
# DESCRIPTION: Clasificación de nubes LiDAR con machine learning, sin calibrar
#   umbrales a mano. Modo "auto" (auto-entrenamiento): estima solos los
#   parámetros (celda, pendiente, tolerancia de suelo) desde la propia nube,
#   etiqueta con reglas geométricas SOLO los puntos de los que está seguro,
#   entrena un gradient boosting sobre ~30 rasgos (altura sobre el suelo, forma
#   local 3D multi-escala, retornos, intensidad, color) y clasifica el resto.
#   Modo supervisado: `train_model` aprende de nubes ya clasificadas (p.ej. las
#   oficiales de tu zona) y el modelo guardado se reutiliza en otras hojas con
#   `classify_ml(model=<nombre>)`. Funciones planas (sin MCP): las usan el MCP
#   lidar, los Jobs de la WebUI y el CLI `atlasgeo lidar`.
# INPUTS: {"input_path": "str ruta .las/.laz", "output_path": "str ruta salida", "model": "str 'auto' o nombre de modelo guardado"}
# OUTPUTS: {"dict": "reporte: conteo por clase, parámetros estimados, métricas, confianza"}
# DEPENDENCIES: [laspy, numpy, scipy, scikit-learn, joblib]
# EPSG_TARGET: dynamic (unidades del CRS de la nube; debe ser proyectado en metros)
# ==============================================================================
"""Clasificación LiDAR por ML (ASPRS: 2 suelo, 3/4/5 vegetación, 6 edificio, 7/18 ruido)."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.lidar import pdal_cli

try:
    import numpy as np
    _NUMPY = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
    _NUMPY = False

try:
    import laspy
except ImportError:  # pragma: no cover
    laspy = None  # type: ignore[assignment]

Progress = Callable[[str], None]

K_NEIGHBORS = 32          # vecinos por punto (rasgos a 2 escalas: los 8 primeros y los 32)
K_SMALL = 8
CHUNK = 60_000            # puntos por lote en las consultas kNN (acota la RAM)
MAX_CORE_POINTS = 4_000_000   # sobre este tamaño se clasifica un núcleo y se propaga al resto
MAX_TRAIN_PER_CLASS = 40_000

FEATURE_NAMES = [
    "hag", "d8", "r32", "log_density", "zstd8", "zstd32", "zrange32", "z_minus_mean32",
    "z_minus_min32", "max_minus_z32", "lin8", "pla8", "sph8", "curv8", "nz8", "lin32", "pla32",
    "sph32", "curv32", "nz32", "omni32", "intensity", "return_number", "number_of_returns",
    "return_ratio", "is_last", "red", "green", "blue", "exg",
]
CLASS_NAMES = {2: "suelo", 3: "veg. baja", 4: "veg. media", 5: "veg. alta", 6: "edificio", 7: "ruido", 18: "ruido alto"}
_PRESERVED_MIN = 8     # clases ASPRS >= 8 que ya traía la nube (agua, puente...) se respetan salvo 18


# ------------------------------------------------------------------------------
# Dependencias, rutas y E/S
# ------------------------------------------------------------------------------

def deps_error() -> str | None:
    """Mensaje accionable si falta algo del stack ML; None si todo está."""
    import sys

    missing = []
    for mod, pip in (("numpy", "numpy"), ("laspy", "laspy[lazrs]"), ("scipy", "scipy"), ("sklearn", "scikit-learn"), ("joblib", "joblib")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pip)
    if missing:
        return ("Falta instalar para la clasificación ML: " + ", ".join(missing) + ". Este AtlasGeo corre con "
                + sys.executable + " -> instala ahí:  uv pip install --python \"" + sys.executable + "\" "
                + " ".join(f'"{m}"' for m in missing) + "   (o: \"" + sys.executable + "\" -m pip install " + " ".join(f'"{m}"' for m in missing) + ")")
    return None


# ------------------------------------------------------------------------------
# Memoria y dispositivo: GPU si se puede, si no (o si se queda sin memoria) la máquina (CPU + RAM)
# ------------------------------------------------------------------------------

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
            info["reason"] = "xgboost no instalado (uv pip install xgboost)"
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


def _tune_memory() -> None:
    """Ajusta lotes y tamaño del núcleo a la RAM libre AHORA: en equipos justos procesa en trozos más chicos."""
    global CHUNK, MAX_CORE_POINTS
    avail = _avail_ram()
    CHUNK = int(min(max(avail * 0.15 / 2500, 10_000), 200_000))              # ~2.5 KB por punto en un lote kNN
    MAX_CORE_POINTS = int(min(max(avail * 0.35 / 450, 400_000), 4_000_000))  # ~450 B por punto (rasgos + árbol)


def _same_file(a: str, b: str) -> bool:
    """Misma ruta aunque difiera en mayúsculas (Windows), enlaces simbólicos o `..`."""
    from atlasgeo_ai.builtin_mcps.lidar.pdal_cli import same_file

    return same_file(a, b)


def models_dir() -> Path:
    from atlasgeo_ai.paths import lidar_models_dir

    return lidar_models_dir()


def _model_file(name_or_path: str) -> Path:
    """Archivo del modelo. SOLO dentro de ``models_dir()``.

    Un .joblib es un pickle: cargarlo ejecuta código. Por eso una ruta que apunte
    fuera de la carpeta de modelos del perfil se rechaza (ValueError) en vez de
    cargarse; un nombre simple se sanea y se resuelve dentro de ``models_dir()``.
    """
    raw = str(name_or_path).strip().strip('"')
    p = Path(raw)
    root = models_dir().resolve()
    if p.suffix.lower() == ".joblib" and p.is_absolute():
        rp = p.resolve()
        if not rp.is_relative_to(root):
            raise ValueError(
                f"Solo se cargan modelos de la carpeta de modelos ({root}); "
                f"'{raw}' queda fuera (un .joblib es código ejecutable)."
            )
        return rp
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._") or "modelo"
    return root / f"{safe}.joblib"


def _meta_path(f: Path) -> Path:
    """Sidecar JSON con los metadatos del modelo (para listar sin des-serializar el pickle)."""
    return f.with_suffix(".meta.json")


def _write_meta(f: Path, meta: dict[str, Any]) -> None:
    def _default(o: Any) -> Any:
        if hasattr(o, "item"):
            return o.item()
        if hasattr(o, "tolist"):
            return o.tolist()
        return str(o)

    try:
        _meta_path(f).write_text(json.dumps(meta, default=_default, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass   # el sidecar es solo una caché; listar cae al bundle


def _read_meta(f: Path) -> dict[str, Any] | None:
    mp = _meta_path(f)
    try:
        if mp.is_file() and mp.stat().st_mtime >= f.stat().st_mtime - 2:
            data = json.loads(mp.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        pass
    return None


def list_models() -> list[dict[str, Any]]:
    """Modelos guardados (nombre, fecha, clases, métricas) leyendo solo sus metadatos.

    Lee el sidecar ``<modelo>.meta.json``; solo si falta (modelos antiguos) carga el
    bundle UNA vez y escribe el sidecar, así listar no des-serializa pickles grandes.
    """
    out: list[dict[str, Any]] = []
    d = models_dir()
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.joblib")):
        try:
            m = _read_meta(f)
            if m is None:
                import joblib

                m = joblib.load(f).get("meta", {})
                _write_meta(f, m)
            out.append({"name": f.stem, "path": str(f), "created": m.get("created"), "classes": m.get("classes"),
                        "macro_f1": (m.get("metrics") or {}).get("macro_f1"), "source": m.get("source"),
                        "n_train": m.get("n_train"), "n_clouds": m.get("n_clouds") or 1, "spacing_m": m.get("spacing_m"),
                        "sources": m.get("sources") or ([m["source"]] if m.get("source") else [])})
        except Exception:  # noqa: BLE001
            out.append({"name": f.stem, "path": str(f), "error": "no se pudo leer"})
    return out


def _read(path: str):
    if str(path).lower().endswith(".laz") and not laspy.LazBackend.detect_available():
        raise RuntimeError("No se puede leer un .laz: instala `uv pip install \"laspy[lazrs]\"`.")
    return pdal_cli.read_las(path)


def _dim(las, name: str):
    """Dimensión opcional del LAS como float64 o None si el formato no la trae."""
    if name in las.point_format.dimension_names:
        return np.asarray(las[name], dtype=np.float64)
    return None


def _noop(_: str) -> None:
    return None


class Cancelled(Exception):
    """El usuario detuvo el proceso. `progress("")` es un latido: quien llama lo usa para lanzar Cancelled."""


# ------------------------------------------------------------------------------
# Suelo: superficie morfológica progresiva (tipo PMF) sobre grilla de mínimos
# ------------------------------------------------------------------------------

def estimate_params(x: "np.ndarray", y: "np.ndarray") -> dict[str, float]:
    """Parámetros desde la nube: densidad real (celdas ocupadas), espaciado y celda de la grilla de suelo."""
    n = int(x.shape[0])
    ext = max(float(x.max() - x.min()), float(y.max() - y.min()), 1.0)
    probe = ext / 300.0
    ix = np.floor((x - x.min()) / probe).astype(np.int64)
    iy = np.floor((y - y.min()) / probe).astype(np.int64)
    occupied = np.unique(iy * (int(ix.max()) + 1) + ix).size
    area = max(occupied * probe * probe, 1e-6)
    density = n / area
    spacing = 1.0 / max(density, 1e-6) ** 0.5
    cell = float(min(max(spacing * 3.0, 0.5), 5.0))
    while (ext / cell) ** 2 > 12_000_000:
        cell *= 1.5
    return {"points": n, "density_pts_m2": round(density, 3), "spacing_m": round(spacing, 3), "cell_m": round(cell, 3),
            "extent_m": round(ext, 1)}


def _cell_min(x, y, z, cell):
    minx, miny = float(x.min()), float(y.min())
    ix = np.floor((x - minx) / cell).astype(np.int64)
    iy = np.floor((y - miny) / cell).astype(np.int64)
    nx, ny = int(ix.max()) + 1, int(iy.max()) + 1
    cid = iy * nx + ix
    order = np.argsort(cid, kind="stable")
    cs, zs = cid[order], z[order]
    starts = np.flatnonzero(np.r_[True, cs[1:] != cs[:-1]])
    grid = np.full(nx * ny, np.nan)
    grid[cs[starts]] = np.minimum.reduceat(zs, starts)
    return grid.reshape(ny, nx), minx, miny


def ground_surface(x, y, z, cell: float, max_window_m: float | None = None) -> tuple["np.ndarray", dict[str, float]]:
    """Altura sobre el suelo por punto. La pendiente y la tolerancia se estiman de la nube (no hay que calibrarlas)."""
    from scipy import ndimage as ndi

    zmin, minx, miny = _cell_min(x, y, z, cell)
    valid = ~np.isnan(zmin)
    if not valid.any():
        raise RuntimeError("La nube no tiene puntos válidos.")
    if not valid.all():
        idx = ndi.distance_transform_edt(~valid, return_distances=False, return_indices=True)
        surf = zmin[tuple(idx)]
    else:
        surf = zmin.copy()
    smooth = ndi.median_filter(surf, size=3)
    gy, gx = np.gradient(smooth, cell)
    slope = float(np.clip(np.nanpercentile(np.hypot(gx, gy), 90), 0.12, 1.0))     # tan(pendiente) del terreno
    extent = max(surf.shape) * cell
    max_window = float(max_window_m or min(max(extent / 4.0, 20.0), 45.0))         # objeto más grande a quitar (edificio)
    dh0, dh_max = 0.25 + 0.1 * cell, 3.0
    radii, r = [], 1
    while r * cell * 2 < max_window:
        radii.append(r)
        r = r + 1 if r < 3 else int(round(r * 1.6))
    prev = 0
    for r in radii:
        opened = ndi.grey_opening(surf, size=(2 * r + 1, 2 * r + 1))
        dh = min(dh0 + slope * (r - prev) * cell, dh_max)
        surf = np.where((surf - opened) > dh, opened, surf)
        prev = r
    ny, nx = surf.shape
    fx = np.clip((x - minx) / cell - 0.5, 0, nx - 1)
    fy = np.clip((y - miny) / cell - 0.5, 0, ny - 1)
    dtm_at = ndi.map_coordinates(surf, [fy, fx], order=1, mode="nearest")
    hag = z - dtm_at
    low = hag[np.abs(hag) < 0.8]
    med = float(np.median(low)) if low.size else 0.0
    mad = float(np.median(np.abs(low - med))) if low.size else 0.05
    tol = float(np.clip(4.0 * 1.4826 * mad + 0.05, 0.15, 0.6))
    return hag, {"slope_tan": round(slope, 3), "window_m": round(max_window, 1), "ground_tol_m": round(tol, 3)}


# ------------------------------------------------------------------------------
# Rasgos por punto
# ------------------------------------------------------------------------------

def _eig_feats(nb: "np.ndarray") -> tuple["np.ndarray", ...]:
    c = nb - nb.mean(axis=1, keepdims=True)
    cov = np.einsum("nki,nkj->nij", c, c) / nb.shape[1]
    w, v = np.linalg.eigh(cov)                                   # ascendente
    w = np.clip(w, 1e-12, None)
    l3, l2, l1 = w[:, 0], w[:, 1], w[:, 2]
    tot = l1 + l2 + l3
    lin, pla, sph = (l1 - l2) / l1, (l2 - l3) / l1, l3 / l1
    curv = l3 / tot
    nz = np.abs(v[:, 2, 0])                                      # componente Z de la normal (autovector menor)
    omni = np.cbrt(l1 * l2 * l3)
    return lin, pla, sph, curv, nz, omni


def compute_features(x, y, z, hag, extras: dict[str, Any], tree=None, progress: Progress = _noop):
    """Matriz (n, len(FEATURE_NAMES)) float32. Lo que el formato LAS no trae va como NaN (el modelo lo tolera)."""
    from scipy.spatial import cKDTree

    n = x.shape[0]
    pts = np.column_stack([x - x.min(), y - y.min(), z - z.min()])
    tree = tree or cKDTree(pts)
    F = np.full((n, len(FEATURE_NAMES)), np.nan, dtype=np.float32)
    col = {name: i for i, name in enumerate(FEATURE_NAMES)}
    F[:, col["hag"]] = hag
    for start in range(0, n, CHUNK):
        sl = slice(start, min(start + CHUNK, n))
        progress("")
        d, idx = tree.query(pts[sl], k=min(K_NEIGHBORS, n), workers=-1)
        if d.ndim == 1:
            d, idx = d[:, None], idx[:, None]
        nb = pts[idx]                                          # (m, K, 3)
        zz = nb[:, :, 2]
        k8 = min(K_SMALL, nb.shape[1])
        F[sl, col["d8"]] = d[:, 1:k8].mean(axis=1) if k8 > 1 else 0
        r = np.maximum(d[:, -1], 1e-3)
        F[sl, col["r32"]] = r
        F[sl, col["log_density"]] = np.log(nb.shape[1] / (np.pi * r * r))
        F[sl, col["zstd8"]] = zz[:, :k8].std(axis=1)
        F[sl, col["zstd32"]] = zz.std(axis=1)
        F[sl, col["zrange32"]] = zz.max(axis=1) - zz.min(axis=1)
        zc = pts[sl, 2]
        F[sl, col["z_minus_mean32"]] = zc - zz.mean(axis=1)
        F[sl, col["z_minus_min32"]] = zc - zz.min(axis=1)
        F[sl, col["max_minus_z32"]] = zz.max(axis=1) - zc
        if nb.shape[1] >= 4:
            for tag, sub in (("8", nb[:, :k8]), ("32", nb)):
                lin, pla, sph, curv, nzv, omni = _eig_feats(sub)
                F[sl, col["lin" + tag]], F[sl, col["pla" + tag]], F[sl, col["sph" + tag]] = lin, pla, sph
                F[sl, col["curv" + tag]], F[sl, col["nz" + tag]] = curv, nzv
                if tag == "32":
                    F[sl, col["omni32"]] = omni
        if (start // CHUNK) % 10 == 9 or start + CHUNK >= n:
            progress(f"rasgos calculados {min(start + CHUNK, n):,}/{n:,}")
    it = extras.get("intensity")
    if it is not None:
        lo, hi = np.percentile(it, [1, 99])
        F[:, col["intensity"]] = np.clip((it - lo) / max(hi - lo, 1e-9), 0, 1)
    rn, nr = extras.get("return_number"), extras.get("number_of_returns")
    if rn is not None and nr is not None:
        F[:, col["return_number"]], F[:, col["number_of_returns"]] = rn, nr
        F[:, col["return_ratio"]] = rn / np.maximum(nr, 1)
        F[:, col["is_last"]] = (rn == nr).astype(np.float32)
    rgb = [extras.get(c) for c in ("red", "green", "blue")]
    if all(c is not None for c in rgb) and max(float(c.max()) for c in rgb) > 0:
        scale = 65535.0 if max(float(c.max()) for c in rgb) > 255 else 255.0
        r_, g_, b_ = (c / scale for c in rgb)
        F[:, col["red"]], F[:, col["green"]], F[:, col["blue"]] = r_, g_, b_
        F[:, col["exg"]] = (2 * g_ - r_ - b_) / np.maximum(r_ + g_ + b_, 1e-6)
    return F, tree, pts


# ------------------------------------------------------------------------------
# Pseudo-etiquetas (solo puntos seguros) y clasificador
# ------------------------------------------------------------------------------

def _f(F, name):
    return F[:, FEATURE_NAMES.index(name)]


def pseudo_labels(F, tol: float, min_building_h: float = 2.5) -> "np.ndarray":
    """0 = incierto (no se usa para entrenar). Reglas conservadoras: mejor dejar dudas que enseñar errores."""
    hag, curv, nz = _f(F, "hag"), _f(F, "curv32"), _f(F, "nz32")
    d8, exg, nr = _f(F, "d8"), _f(F, "exg"), _f(F, "number_of_returns")
    lab = np.zeros(F.shape[0], dtype=np.int16)
    with np.errstate(invalid="ignore"):
        green = np.nan_to_num(exg, nan=0.0) > 0.08
        multi = np.nan_to_num(nr, nan=1.0) > 1
        med = np.nanmedian(d8)
        mad = np.nanmedian(np.abs(d8 - med)) * 1.4826 + 1e-6
        iso = d8 > med + 8 * mad
        ground = (np.abs(hag) < tol) & (nz > 0.6) & (curv < 0.06)
        flat = (curv < 0.02) & (nz > 0.85)
        wall = (curv < 0.03) & (nz < 0.3)
        building = (hag > min_building_h) & (flat | (wall & (hag > 0.7 * min_building_h))) & ~green & ~multi
        veg = (hag > tol * 1.5) & ~building & ((curv > 0.04) | multi | green) & ~iso
        lab[ground] = 2
        lab[veg & (hag < 0.5)] = 3
        lab[veg & (hag >= 0.5) & (hag < 2.0)] = 4
        lab[veg & (hag >= 2.0)] = 5
        lab[building] = 6
        lab[iso] = 7
        lab[(hag < -max(1.0, 8 * tol)) & ~ground] = 7
        lab[(hag > 120) | (iso & (hag > 10))] = 18
    return lab


def _block_split(pts, frac_blocks=5) -> "np.ndarray":
    """True = test. Bloques espaciales (no puntos sueltos) para que la métrica no sea optimista por vecindad.
    Varias nubes entrenadas juntas llegan desplazadas 1e5 m entre sí: los bloques se arman POR nube (si no, una nube
    entera caía en un solo bloque y la validación quedaba vacía)."""
    cid = np.floor(pts[:, 0] / 1e5).astype(np.int64)
    loc = pts[:, :2] - cid[:, None] * 1e5
    ext = max(float(loc[:, 0].max()), float(loc[:, 1].max()), 1.0)
    b = ext / 12.0
    bx, by = (loc[:, 0] // b).astype(np.int64), (loc[:, 1] // b).astype(np.int64)
    return ((bx * 7 + by * 13 + cid * 3) % frac_blocks) == 0


class RasgoModel:
    """Gradient boosting que ignora las columnas sin información en el entrenamiento (todo NaN / constantes:
    p.ej. color en una nube sin RGB), así un modelo sirve en cualquier nube.

    Motor: XGBoost en GPU (device="gpu") o HistGradientBoosting de scikit-learn en CPU. Si la GPU falla o se
    queda sin memoria (entrenando o prediciendo) sigue solo en la CPU y lo anota en `fallback`."""

    def __init__(self, device: str = "cpu") -> None:
        self.device = device
        self.engine = "xgb" if device == "gpu" else "hgb"
        self.cols: "np.ndarray | None" = None
        self.clf: Any = None
        self.classes_: "np.ndarray | None" = None
        self.fallback = ""

    def _fit_hgb(self, X, y) -> None:
        from sklearn.ensemble import HistGradientBoostingClassifier

        self.engine = "hgb"
        self.clf = HistGradientBoostingClassifier(max_iter=60, learning_rate=0.2, max_leaf_nodes=31, class_weight="balanced",
                                                  early_stopping=False, random_state=0).fit(X, y)
        self.classes_ = self.clf.classes_

    def _fit_xgb(self, X, y) -> None:
        import xgboost as xgb

        classes, yi = np.unique(y, return_inverse=True)
        counts = np.bincount(yi)
        w = (len(yi) / (len(classes) * counts))[yi]                          # pesos balanceados
        free = (_nvidia() or {}).get("free_mb")
        if free:                                                              # cabe en la VRAM libre? si no, submuestrea
            max_rows = int(free * 1024**2 * 0.35 / (X.shape[1] * 4 * 4))
            if X.shape[0] > max_rows > 1000:
                keep = np.random.default_rng(0).choice(X.shape[0], max_rows, replace=False)
                X, yi, w = X[keep], yi[keep], w[keep]
                self.fallback = f"VRAM justa: se entrenó con {max_rows:,} muestras"
        self.clf = xgb.XGBClassifier(n_estimators=60, max_depth=8, learning_rate=0.2, tree_method="hist", device="cuda",
                                     subsample=0.8, verbosity=0).fit(X, yi, sample_weight=w)
        self.classes_ = classes
        self.engine = "xgb"

    def fit(self, X, y):
        with np.errstate(invalid="ignore"):
            ok = ~np.isnan(X).all(axis=0) & (np.nanmax(np.where(np.isnan(X), -np.inf, X), axis=0)
                                            > np.nanmin(np.where(np.isnan(X), np.inf, X), axis=0))
        self.cols = np.flatnonzero(ok)
        Xc = X[:, self.cols]
        if self.engine == "xgb":
            try:
                self._fit_xgb(Xc, y)
                return self
            except Exception as exc:  # noqa: BLE001  (sin memoria de vídeo, driver, CUDA…)
                self.fallback = f"la GPU falló ({str(exc).splitlines()[0][:100]}): se usó la CPU"
        self._fit_hgb(Xc, y)
        return self

    def use_device(self, pref: str) -> None:
        """Modelo cargado de disco: fuerza CPU si se pide o si no hay GPU utilizable en esta máquina."""
        if self.engine != "xgb":
            return
        dev, _ = resolve_device(pref)
        if dev == "cpu":
            self.clf.set_params(device="cpu")
            self.device = "cpu"

    def _xgb_predict(self, Xc):
        try:
            return self.clf.predict_proba(Xc)
        except Exception as exc:  # noqa: BLE001
            if self.clf.get_params().get("device") == "cpu":
                raise
            self.clf.set_params(device="cpu")                                 # se acabó la VRAM: sigue en la CPU
            self.device = "cpu"
            self.fallback = self.fallback or f"la GPU falló al predecir ({str(exc).splitlines()[0][:100]}): se usó la CPU"
            return self.clf.predict_proba(Xc)

    def predict_proba(self, X):
        Xc = X[:, self.cols]
        return self._xgb_predict(Xc) if self.engine == "xgb" else self.clf.predict_proba(Xc)

    def predict(self, X):
        return self.classes_[self.predict_proba(X).argmax(axis=1)]

    def report(self) -> dict[str, Any]:
        gpu = self.engine == "xgb" and self.device == "gpu"
        return {"device": "gpu" if gpu else "cpu", "engine": "xgboost-cuda" if gpu else ("xgboost-cpu" if self.engine == "xgb" else "sklearn-hgb"),
                "fallback": self.fallback}


def _fit(F, y, pts, progress: Progress, device: str = "cpu"):
    from sklearn.metrics import f1_score

    rng = np.random.default_rng(42)
    keep = []
    for c in np.unique(y):
        ids = np.flatnonzero(y == c)
        if c <= 0 or ids.size < 150:
            continue                                                   # clase con muy pocos ejemplos: no se aprende
        if ids.size > MAX_TRAIN_PER_CLASS:
            ids = rng.choice(ids, MAX_TRAIN_PER_CLASS, replace=False)
        keep.append(ids)
    if not keep:
        raise RuntimeError("Muy pocos puntos etiquetados con seguridad para entrenar (¿nube demasiado pequeña o sin estructura?).")
    ids = np.sort(np.concatenate(keep))
    test = _block_split(pts[ids])
    if test.sum() < 100 or (~test).sum() < 100 or len(np.unique(y[ids[~test]])) < 2:
        test = np.zeros(ids.size, dtype=bool)
    model = RasgoModel(device)
    progress("")
    progress(f"entrenando con {int((~test).sum()):,} puntos etiquetados…")
    model.fit(F[ids[~test]], y[ids[~test]])
    metrics: dict[str, Any] = {}
    if test.any():
        pred = model.predict(F[ids[test]])
        metrics = {"macro_f1": round(float(f1_score(y[ids[test]], pred, average="macro")), 4),
                   "accuracy": round(float((pred == y[ids[test]]).mean()), 4), "n_test": int(test.sum()),
                   "validation": "bloques espaciales retenidos"}
    return model, metrics, ids


def _knn_vote(tree, labels, pts, protect: "np.ndarray", k: int = 9, tick: Progress = _noop) -> "np.ndarray":
    """Voto mayoritario entre vecinos: quita puntos sueltos mal clasificados. `protect` no se toca."""
    out = labels.copy()
    n = labels.shape[0]
    classes = np.unique(labels)
    for start in range(0, n, CHUNK):
        tick("")
        sl = slice(start, min(start + CHUNK, n))
        _, idx = tree.query(pts[sl], k=min(k, n), workers=-1)
        nbl = labels[idx]
        counts = np.stack([(nbl == c).sum(axis=1) for c in classes], axis=1)
        out[sl] = classes[counts.argmax(axis=1)]
    out[protect] = labels[protect]
    return out


def _load_bundle(model: str):
    import joblib

    f = _model_file(model)
    if not f.is_file():
        raise FileNotFoundError(f"No existe el modelo '{model}'. Modelos: atlasgeo lidar models")
    return joblib.load(f), f


def _core_subset(n: int) -> "np.ndarray | None":
    if n <= MAX_CORE_POINTS:
        return None
    return np.sort(np.random.default_rng(0).choice(n, MAX_CORE_POINTS, replace=False))


def _extras(las) -> dict[str, Any]:
    return {k: _dim(las, k) for k in ("intensity", "return_number", "number_of_returns", "red", "green", "blue")}


def _voxel_thin(x, y, z, s: float) -> "np.ndarray":
    """Índices (ordenados) de un punto por voxel 3D de lado `s` m: baja la densidad conservando la estructura vertical."""
    ix = np.floor((x - x.min()) / s).astype(np.int64)
    iy = np.floor((y - y.min()) / s).astype(np.int64)
    iz = np.floor((z - z.min()) / s).astype(np.int64)
    ny, nz = int(iy.max()) + 1, int(iz.max()) + 1
    return np.sort(np.unique((ix * ny + iy) * nz + iz, return_index=True)[1])


def _prepare(las, progress: Progress, match_spacing: float | None = None):
    """Coordenadas + rasgos de un LAS (núcleo si es enorme). Devuelve dict con todo lo necesario.

    `match_spacing`: espaciado (m) de las nubes con que se entrenó el modelo. Los rasgos (distancias a vecinos, densidad)
    dependen de la densidad: una nube mucho más densa que la de entrenamiento se adelgaza a ese espaciado, se clasifica
    ese subconjunto y el resto hereda la etiqueta de su vecino 3D más cercano."""
    x, y, z = (np.asarray(v, dtype=np.float64) for v in (las.x, las.y, las.z))
    n = x.shape[0]
    core = None
    if match_spacing:
        own = estimate_params(x, y)["spacing_m"]
        if own < 0.7 * match_spacing:
            core = _voxel_thin(x, y, z, match_spacing)
            progress(f"la nube es más densa (espaciado {own} m) que la del entrenamiento ({match_spacing} m): "
                     f"se adelgaza a {core.size:,} puntos para clasificar y el resto hereda la etiqueta")
            if core.size > MAX_CORE_POINTS:
                core = np.sort(np.random.default_rng(0).choice(core, MAX_CORE_POINTS, replace=False))
            if core.size >= n:
                core = None
    if core is None:
        core = _core_subset(n)
    sel = slice(None) if core is None else core
    xs, ys, zs = x[sel], y[sel], z[sel]
    extras = {k: (None if v is None else v[sel]) for k, v in _extras(las).items()}
    params = estimate_params(xs, ys)
    progress(f"{n:,} puntos · densidad {params['density_pts_m2']} pts/m² · celda {params['cell_m']} m"
             + (f" · núcleo {xs.shape[0]:,} (el resto se propaga)" if core is not None else ""))
    # 1) suelo sin ruido bajo tierra: descarta aislados antes de construir la superficie
    from scipy.spatial import cKDTree

    pts0 = np.column_stack([xs - xs.min(), ys - ys.min(), zs - zs.min()])
    tree = cKDTree(pts0)
    d8 = np.concatenate([tree.query(pts0[i:i + CHUNK], k=min(9, xs.shape[0]), workers=-1)[0][:, 1:].mean(axis=1)
                         for i in range(0, xs.shape[0], CHUNK)])
    ok = d8 <= np.median(d8) + 8 * (np.median(np.abs(d8 - np.median(d8))) * 1.4826 + 1e-6)
    progress("estimando la superficie del terreno…")
    hag, gparams = _hag_all(xs, ys, zs, ok, params["cell_m"])
    F, _, pts = compute_features(xs, ys, zs, hag, extras, tree=tree, progress=progress)
    return {"x": x, "y": y, "z": z, "n": n, "core": core, "F": F, "pts": pts, "tree": tree, "params": {**params, **gparams}}


def _hag_all(xs, ys, zs, ok, cell):
    """Superficie del terreno con los puntos no aislados, evaluada en TODOS (los aislados toman la del vecino XY válido)."""
    hag_ok, gparams = ground_surface(xs[ok], ys[ok], zs[ok], cell)
    if ok.all():
        return hag_ok, gparams
    from scipy.spatial import cKDTree

    dtm_ok = zs[ok] - hag_ok
    _, j = cKDTree(np.column_stack([xs[ok], ys[ok]])).query(np.column_stack([xs[~ok], ys[~ok]]), k=1, workers=-1)
    hag = np.empty_like(zs)
    hag[ok] = hag_ok
    hag[~ok] = zs[~ok] - dtm_ok[j]
    return hag, gparams


# ------------------------------------------------------------------------------
# API pública
# ------------------------------------------------------------------------------

def _classify_las(las, model: str, *, min_building_height: float, smooth: bool, save_model: str,
                  only_unclassified: bool, progress: Progress, label: str, device: str = "auto") -> tuple["np.ndarray", dict[str, Any]]:
    """Clasifica un LasData YA cargado (toda la nube o una zona). Devuelve (clases nuevas, info)."""
    dev, dev_note = resolve_device(device)
    progress(f"dispositivo: {dev_note}")
    bundle, mf = (None, None) if model in ("", "auto") else _load_bundle(model)
    prep = _prepare(las, progress, ((bundle or {}).get("meta") or {}).get("spacing_m"))
    F, pts, tree, params = prep["F"], prep["pts"], prep["tree"], prep["params"]
    metrics: dict[str, Any] = {}
    noise_rule = np.zeros(F.shape[0], dtype=bool)
    if model in ("", "auto"):
        lab = pseudo_labels(F, params["ground_tol_m"], min_building_height)
        noise_rule = np.isin(lab, (7, 18))
        trainable = np.where(noise_rule, 0, lab)                       # el ruido lo decide la regla, no el clasificador
        if (trainable == 2).sum() < 150:
            raise RuntimeError("No se pudo identificar suelo (¿solo edificios/agua o CRS en grados?). Usa un CRS proyectado en metros.")
        progress(f"etiquetas seguras: {int((trainable > 0).sum()):,} de {len(trainable):,} puntos")
        clf, metrics, _ = _fit(F, trainable, pts, progress, dev)
        method = "ML auto-entrenado (gradient boosting sobre rasgos geométricos)"
        if save_model:
            _save(clf, metrics, "auto:" + label, save_model, int((trainable > 0).sum()))
    else:
        clf, metrics = bundle["model"], (bundle.get("meta") or {}).get("metrics", {})
        if hasattr(clf, "use_device"):
            clf.use_device(device)
        method = f"ML modelo guardado '{mf.stem}'"
    progress("clasificando todos los puntos…")
    parts = []
    for i in range(0, F.shape[0], CHUNK):
        progress("")
        parts.append(clf.predict_proba(F[i:i + CHUNK]))
    proba = np.concatenate(parts)
    pred = clf.classes_[proba.argmax(axis=1)].astype(np.int16)
    conf = proba.max(axis=1)
    if noise_rule.any():
        pred[noise_rule] = np.where(_f(F, "hag")[noise_rule] > 0, 18, 7)
    if smooth:
        pred = _knn_vote(tree, pred, pts, protect=noise_rule, tick=progress)
    if prep["core"] is not None:                                        # nubes enormes: propaga del núcleo al resto
        from scipy.spatial import cKDTree

        # Vecino más cercano en 3D (X,Y,Z), NO solo en XY: en bosque el suelo y el dosel comparten XY, y con XY
        # un punto de copa heredaba la etiqueta «suelo» de un punto del suelo (≈28 % del suelo quedaba a >3 m del terreno).
        c_xyz = np.column_stack([prep["x"][prep["core"]], prep["y"][prep["core"]], prep["z"][prep["core"]]])
        t2 = cKDTree(c_xyz)
        j = np.empty(prep["x"].shape[0], dtype=np.int64)
        for i in range(0, j.size, CHUNK * 10):
            progress("")
            sl = slice(i, i + CHUNK * 10)
            j[sl] = t2.query(np.column_stack([prep["x"][sl], prep["y"][sl], prep["z"][sl]]), k=1, workers=-1)[1]
        full, fconf = pred[j], conf[j]
        full[prep["core"]], fconf[prep["core"]] = pred, conf
        pred, conf = full, fconf
    old = np.asarray(las.classification).astype(np.int16)
    new = pred.copy()
    keep_old = (old >= _PRESERVED_MIN) & (old != 18)
    new[keep_old] = old[keep_old]
    if only_unclassified:
        new = np.where(old <= 1, new, old)
    dinfo = clf.report() if hasattr(clf, "report") else {"device": "cpu", "engine": "sklearn", "fallback": ""}
    dinfo["note"] = dev_note
    info = {"method": method, "params": params, "metrics": metrics, "device": dinfo, "mean_confidence": round(float(conf.mean()), 4),
            "low_confidence_pct": round(100.0 * float((conf < 0.6).mean()), 2)}
    return new, info


def _counts(cls: "np.ndarray") -> dict[str, int]:
    vals, cnt = np.unique(cls, return_counts=True)
    return {str(int(v)): int(c) for v, c in zip(vals, cnt)}


def _class_names(counts: dict[str, int]) -> dict[str, str]:
    return {k: CLASS_NAMES.get(int(k), f"clase {k}") for k in counts}


def classify_ml(input_path: str, output_path: str, model: str = "auto", *, min_building_height: float = 2.5,
                smooth: bool = True, save_model: str = "", only_unclassified: bool = False, device: str = "auto",
                progress: Progress = _noop) -> dict[str, Any]:
    """Clasifica `input_path` -> `output_path` (LAS/LAZ nuevo; nunca sobrescribe el original).

    `model="auto"`: auto-entrenamiento en la propia nube (sin etiquetas ni umbrales manuales).
    `model=<nombre>`: aplica un modelo entrenado antes (`train_model` o `save_model` de una corrida auto).
    Carga la nube entera: para nubes grandes usa `classify_zones` (procesa rectángulos de uno en uno).
    """
    err = deps_error()
    if err:
        return {"error": err}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "input_path y output_path no pueden coincidir (no se sobrescribe el original)."}
    t0 = time.time()
    _tune_memory()
    try:
        las = _read(input_path)
        if len(las.x) < 500:
            return {"error": "La nube tiene muy pocos puntos (<500) para clasificarla."}
        new, info = _classify_las(las, model, min_building_height=min_building_height, smooth=smooth, save_model=save_model,
                                  only_unclassified=only_unclassified, progress=progress, label=os.path.basename(input_path), device=device)
        las.classification = new.astype(np.asarray(las.classification).dtype)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
        las.write(output_path)
        counts = _counts(new)
        return {"input_path": input_path, "output_path": output_path, "engine": "ml", "total_points": int(len(new)),
                "class_counts": counts, "class_names": _class_names(counts), "seconds": round(time.time() - t0, 1), **info}
    except Cancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"error": f"Falló la clasificación ML: {exc}"}


# ------------------------------------------------------------------------------
# Zonas: nubes grandes procesadas por rectángulos, uno tras otro, con memoria acotada
# ------------------------------------------------------------------------------

def read_region(path: str, bbox: list[float], cancel_tick: Progress = _noop):
    """Lee SOLO los puntos dentro de `bbox` (minx, miny, maxx, maxy) recorriendo el archivo por bloques:
    la RAM usada es la de la zona, no la de la nube completa."""
    minx, miny, maxx, maxy = bbox
    with pdal_cli.open_las(path) as reader:
        h = reader.header
        parts = []
        for chunk in reader.chunk_iterator(2_000_000):
            cancel_tick("")
            x, y = np.asarray(chunk.x), np.asarray(chunk.y)
            m = (x >= minx) & (x <= maxx) & (y >= miny) & (y <= maxy)
            if m.any():
                parts.append(chunk.array[m])
        arr = np.concatenate(parts) if parts else np.empty(0, dtype=h.point_format.dtype())
    las = laspy.LasData(h)
    las.points = laspy.ScaleAwarePointRecord(arr, h.point_format, h.scales, h.offsets)
    return las


def lowest_per_cell(x: "np.ndarray", y: "np.ndarray", z: "np.ndarray", cell: float, x0: float, y0: float,
                    both: bool = False) -> "np.ndarray":
    """Índices (ordenados) del punto MÁS BAJO de cada celda de `cell` m; con `both`, también el MÁS ALTO.
    Es el adelgazado habitual para filtros de suelo: conserva el suelo bajo la vegetación y descarta la redundancia
    (en nubes de cientos de pts/m² quita un 98 %+). `both` sirve cuando además se necesita la superficie (DSM)."""
    ix = np.floor((x - x0) / cell).astype(np.int64)
    iy = np.floor((y - y0) / cell).astype(np.int64)
    key = ix * (1 << 31) + iy
    order = np.lexsort((z, key))
    ks = key[order]
    first = np.ones(ks.size, dtype=bool)
    first[1:] = ks[1:] != ks[:-1]
    sel = order[first]
    if both:
        last = np.ones(ks.size, dtype=bool)
        last[:-1] = ks[1:] != ks[:-1]
        sel = np.concatenate([sel, order[last]])
    return np.unique(sel)


def _thin_zone_file(path: str, cell: float, x0: float, y0: float, both: bool) -> None:
    """Adelgaza el archivo de una zona en el sitio (quita los duplicados entre bloques del archivo de entrada)."""
    las = pdal_cli.read_las(path)
    n = len(las.points)
    if n < 1000:
        return
    idx = lowest_per_cell(np.asarray(las.x), np.asarray(las.y), np.asarray(las.z), cell, x0, y0, both)
    if idx.size < 0.85 * n:
        las.points = las.points[idx]
        las.write(path)


def _split_zone_files(input_path: str, boxes: dict[int, list[float]], tmp_dir: str, progress: Progress = _noop,
                      batch: int = 60, thin_cell: float | None = None, keep_top: bool = False) -> dict[int, str]:
    """Reparte la nube en un archivo LAS temporal por zona (con su margen) recorriendo el archivo UNA vez por lote de
    `batch` zonas, en lugar de recorrerlo entero por cada zona. Devuelve {índice de zona: ruta} (sin entrada = sin puntos).

    Con `thin_cell` cada bloque se adelgaza (punto más bajo por celda; más el más alto con `keep_top`) ANTES de repartirlo:
    las zonas quedan con una fracción de los puntos y su procesado no depende de la densidad de la nube."""
    files: dict[int, str] = {}
    keys = sorted(boxes)
    n_batches = max(1, -(-len(keys) // batch))
    for bi in range(n_batches):
        group = keys[bi * batch:(bi + 1) * batch]
        with pdal_cli.open_las(input_path) as r:
            h = r.header
            total = max(int(h.point_count), 1)
            writers: dict[int, Any] = {}
            seen = 0
            try:
                for chunk in r.chunk_iterator(2_000_000):
                    progress("")
                    if thin_cell:
                        chunk = chunk[lowest_per_cell(np.asarray(chunk.x), np.asarray(chunk.y), np.asarray(chunk.z), thin_cell,
                                                      float(h.mins[0]), float(h.mins[1]), keep_top)]
                    x, y = np.asarray(chunk.x), np.asarray(chunk.y)
                    cx0, cx1, cy0, cy1 = x.min(), x.max(), y.min(), y.max()
                    for k in group:
                        bx = boxes[k]
                        if bx[0] > cx1 or bx[2] < cx0 or bx[1] > cy1 or bx[3] < cy0:
                            continue
                        m = (x >= bx[0]) & (x <= bx[2]) & (y >= bx[1]) & (y <= bx[3])
                        if not m.any():
                            continue
                        w = writers.get(k)
                        if w is None:
                            hdr = laspy.LasHeader(version=h.version, point_format=h.point_format)
                            hdr.scales, hdr.offsets = h.scales, h.offsets
                            hdr.vlrs.extend(h.vlrs)
                            files[k] = os.path.join(tmp_dir, f"zone_{k}.las")
                            w = writers[k] = laspy.open(files[k], mode="w", header=hdr)
                        w.write_points(chunk[m])
                    prev = seen
                    seen += len(chunk)
                    if int(seen * 10 / total) != int(prev * 10 / total) or seen >= total:
                        progress(f"repartiendo {len(keys)} zona(s) en una pasada"
                                 + (f" (lote {bi + 1}/{n_batches})" if n_batches > 1 else "")
                                 + f": {seen:,} de {total:,} puntos")
            finally:
                for w in writers.values():
                    w.close()
            if thin_cell:
                for k in group:
                    if k in files and os.path.isfile(files[k]):
                        progress("")
                        _thin_zone_file(files[k], thin_cell, float(h.mins[0]), float(h.mins[1]), keep_top)
    return files


def classify_zones(input_path: str, output_path: str, zones: list[dict[str, Any]], model: str = "auto", *,
                   buffer_m: float = 15.0, min_building_height: float = 2.5, smooth: bool = True, device: str = "auto",
                   merge_existing: bool = True, progress: Progress = _noop, on_zone: Callable[[str, str, dict[str, Any]], None] | None = None,
                   zone_classifier: Callable[[Any, str, list[float]], tuple[Any, dict[str, Any]]] | None = None,
                   thin_cell: float | None = None, keep_top: bool = False, workers: int = 1) -> dict[str, Any]:
    """Clasifica cada zona `{"name", "bbox": [minx, miny, maxx, maxy]}` por separado y las escribe en UN solo LAS.

    Cada zona se lee con `buffer_m` de margen (para que los bordes no pierdan contexto vecino) y solo se guardan
    los puntos de dentro del rectángulo; los solapes entre zonas no se duplican. Si el usuario detiene el proceso
    (`progress("")` lanza `Cancelled`) el archivo queda con las zonas ya terminadas.

    `thin_cell`: adelgaza la nube al repartirla (un punto por celda de ese tamaño; `keep_top` conserva además el más alto
    por celda, necesario para un DSM). El resultado trae entonces la nube adelgazada, no todos los puntos: a cambio el
    tiempo y la memoria por zona no dependen de la densidad. Sin `thin_cell` se procesan todos los puntos (lento).

    `workers`: zonas procesadas a la vez (solo con `zone_classifier` y `thin_cell`; la escritura sigue en orden).

    `zone_classifier(las, nombre, [minx, miny, maxx, maxy]) -> (clases, info)`: si se da, sustituye al ML (p. ej. el suelo calibrado de `auto_dtm`);
    `info` puede traer "metrics" y "mean_confidence". El resto del flujo (buffer, acumulado, avance parcial) es el mismo.

    `merge_existing`: si `output_path` ya existe (corridas anteriores sobre otras zonas de la misma nube) su contenido
    se conserva —copiado por bloques, sin cargarlo entero— salvo lo que caiga dentro de las zonas que se re-procesan.
    Así se puede clasificar una zona, revisarla y luego lanzar el resto: el resultado va acumulándose en un solo archivo.
    """
    err = deps_error()
    if err:
        return {"error": err}
    if not os.path.isfile(input_path):
        return {"error": f"No existe el archivo: {input_path}"}
    if _same_file(input_path, output_path):
        return {"error": "input_path y output_path no pueden coincidir (no se sobrescribe el original)."}
    if not zones:
        return {"error": "Dibuja al menos una zona."}
    notify = on_zone or (lambda *_: None)
    t0 = time.time()
    with pdal_cli.open_las(input_path) as r0:
        src = r0.header
        hdr = laspy.LasHeader(version=src.version, point_format=src.point_format)
        hdr.scales, hdr.offsets = src.scales, src.offsets
        hdr.vlrs.extend(src.vlrs)
        live_rate = min(1.0, 150_000 / max(int(src.point_count), 1))
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    totals: dict[str, int] = {}
    done: list[dict[str, Any]] = []
    cancelled = False
    # Instantánea ligera (~150 000 pts si todo termina) del avance, para verla en la WebUI sin esperar al final.
    live_file = os.path.splitext(output_path)[0] + ".live.las"
    live_parts: list[Any] = []
    live_rng = np.random.default_rng()

    def _live_add(rec: Any) -> None:
        if live_rate < 1.0:
            idx = np.flatnonzero(live_rng.random(len(rec)) < live_rate)
            if idx.size == 0:
                return
            rec = rec[idx]
        live_parts.append(rec)

    def _live_flush() -> None:
        if not live_parts:
            return
        tmp_live = os.path.splitext(output_path)[0] + ".live.tmp.las"
        try:
            with laspy.open(tmp_live, mode="w", header=hdr) as lw:
                for part in live_parts:
                    lw.write_points(part)
            os.replace(tmp_live, live_file)
        except Exception:  # noqa: BLE001  (el visor puede tener el archivo abierto; se omite esta instantánea)
            _rm(tmp_live)

    written = 0
    copied = 0
    device_info: dict[str, Any] = {}
    base, ext = os.path.splitext(output_path)
    tmp_path = f"{base}.tmp{ext or '.las'}"                          # se escribe aparte y se reemplaza al terminar
    new_boxes = []
    for z in zones:
        try:
            bx = [float(v) for v in z["bbox"]]
            if bx[2] > bx[0] and bx[3] > bx[1]:
                new_boxes.append(bx)
        except (KeyError, TypeError, ValueError, IndexError):
            pass
    zone_boxes: dict[int, list[float]] = {}
    for zi, z in enumerate(zones, 1):                                      # zonas válidas, con su margen
        try:
            zb = [float(v) for v in z["bbox"]]
            if zb[2] > zb[0] and zb[3] > zb[1]:
                zone_boxes[zi] = [zb[0] - buffer_m, zb[1] - buffer_m, zb[2] + buffer_m, zb[3] + buffer_m]
        except (KeyError, TypeError, ValueError, IndexError):
            pass
    split_dir = tempfile.mkdtemp(prefix="atlasgeo_zones_")
    writer = laspy.open(tmp_path, mode="w", header=hdr)
    try:
        zone_files: dict[int, str] = {}
        try:
            if zone_boxes:
                zone_files = _split_zone_files(input_path, zone_boxes, split_dir, progress, thin_cell=thin_cell, keep_top=keep_top)
        except Cancelled:                                                  # Detener durante el reparto: no se procesa ninguna zona
            cancelled = True
        if merge_existing and os.path.isfile(output_path):
            progress("conservando lo ya clasificado…")
            with pdal_cli.open_las(output_path) as prev_r:
                for chunk in prev_r.chunk_iterator(2_000_000):
                    progress("")
                    px, py = np.asarray(chunk.x), np.asarray(chunk.y)
                    keep = np.ones(px.shape[0], dtype=bool)
                    for bx in new_boxes:                              # lo que se vuelve a procesar se reemplaza
                        keep &= ~((px >= bx[0]) & (px <= bx[2]) & (py >= bx[1]) & (py <= bx[3]))
                    if keep.any():
                        sel = chunk[keep]
                        writer.write_points(sel)
                        _live_add(sel)
                        copied += int(keep.sum())
                        for k, v in _counts(np.asarray(chunk.classification)[keep]).items():
                            totals[k] = totals.get(k, 0) + v
            _live_flush()
        valid_idx = [i for i in range(1, len(zones) + 1) if i in zone_boxes]

        def _compute_zone(i: int, z: dict[str, Any]) -> dict[str, Any]:
            """Parte pesada de una zona (puede correr en un hilo): lee su archivo y obtiene las clases de sus puntos."""
            name = str(z.get("name") or f"Zona {i}")
            minx, miny, maxx, maxy = (float(v) for v in z["bbox"])
            progress("")
            notify(name, "procesando", {"index": i, "of": len(zones)})
            zf = zone_files.get(i)
            las = laspy.read(zf) if zf else None
            if las is None or len(las.points) < 500:
                return {"empty": int(len(las.points)) if las is not None else 0, "zf": zf}
            t1 = time.time()
            if zone_classifier is not None:
                new, info = zone_classifier(las, name, [minx, miny, maxx, maxy])
                info = {"metrics": {}, "mean_confidence": None, **info}
            else:
                new, info = _classify_las(las, model, min_building_height=min_building_height, smooth=smooth, save_model="",
                                          only_unclassified=False, progress=progress, label=name, device=device)
            return {"las": las, "new": new, "info": info, "t1": t1, "zf": zf}

        # Con el suelo calibrado y la nube adelgazada cada zona es liviana: varias se procesan a la vez (los filtros de PDAL
        # son procesos aparte). La escritura sigue siendo ordenada y de un solo hilo.
        pool = None
        futs: dict[int, Any] = {}
        n_workers = max(1, int(workers or 1))
        if zone_classifier is not None and thin_cell and n_workers > 1 and len(valid_idx) > 1 and not cancelled:
            from concurrent.futures import ThreadPoolExecutor

            pool = ThreadPoolExecutor(max_workers=min(n_workers, len(valid_idx)))
            futs = {i: pool.submit(_compute_zone, i, zones[i - 1]) for i in valid_idx}
            progress(f"procesando {len(valid_idx)} zona(s) con {min(n_workers, len(valid_idx))} en paralelo")
        try:
            for i, z in enumerate(zones, 1):
                if cancelled:
                    break
                name = str(z.get("name") or f"Zona {i}")
                try:
                    minx, miny, maxx, maxy = (float(v) for v in z["bbox"])
                    if not (maxx > minx and maxy > miny):
                        raise ValueError("rectángulo vacío")
                except (KeyError, TypeError, ValueError) as exc:
                    notify(name, "error", {"error": f"bbox inválido: {exc}"})
                    done.append({"name": name, "status": "error"})
                    continue
                try:
                    res = futs[i].result() if i in futs else _compute_zone(i, z)
                    if "empty" in res:
                        notify(name, "vacía", {"points": res["empty"], "index": i})
                        done.append({"name": name, "status": "vacía"})
                        if res["zf"]:
                            _rm(res["zf"])
                        continue
                    las, new, info, t1, zf = res["las"], res["new"], res["info"], res["t1"], res["zf"]
                    x, y = np.asarray(las.x), np.asarray(las.y)
                    core = (x >= minx) & (x <= maxx) & (y >= miny) & (y <= maxy)
                    for prev in done:                                       # no duplicar puntos en solapes
                        pb = prev.get("bbox")
                        if pb:
                            core &= ~((x >= pb[0]) & (x <= pb[2]) & (y >= pb[1]) & (y <= pb[3]))
                    las.classification = new.astype(np.asarray(las.classification).dtype)
                    sel = las.points[core]
                    writer.write_points(sel)
                    _live_add(sel)
                    _live_flush()
                    written += int(core.sum())
                    counts = _counts(new[core])
                    for k, v in counts.items():
                        totals[k] = totals.get(k, 0) + v
                    rec = {"name": name, "index": i, "status": "hecho", "points": int(core.sum()), "bbox": [minx, miny, maxx, maxy],
                           "seconds": round(time.time() - t1, 1), "class_counts": counts, "metrics": info["metrics"],
                           "mean_confidence": info["mean_confidence"]}
                    done.append(rec)
                    device_info = device_info or info.get("device", {})
                    notify(name, "hecho", rec)
                    del las, new, res
                    if zf:
                        _rm(zf)                                                  # libera el disco a medida que avanza
                except Cancelled:
                    cancelled = True
                    notify(name, "cancelada", {})
                    break
                except Exception as exc:  # noqa: BLE001
                    done.append({"name": name, "status": "error"})
                    notify(name, "error", {"error": str(exc), "index": i})
        finally:
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
    except BaseException:
        writer.close()
        _rm(tmp_path)
        _rm(live_file)
        shutil.rmtree(split_dir, ignore_errors=True)
        raise
    writer.close()
    _rm(live_file)
    shutil.rmtree(split_dir, ignore_errors=True)
    if written == 0:                                                     # nada nuevo: el resultado anterior (si había) queda intacto
        _rm(tmp_path)
        return {"error": "Detenido antes de terminar ninguna zona." if cancelled else "Ninguna zona produjo puntos (revisa los rectángulos y los errores)."}
    os.replace(tmp_path, output_path)
    return {"input_path": input_path, "output_path": output_path, "engine": "ml", "zones": done, "cancelled": cancelled,
            "total_points": written + copied, "new_points": written, "kept_points": copied, "device": device_info,
            "class_counts": totals, "class_names": _class_names(totals), "seconds": round(time.time() - t0, 1)}


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _save(clf, metrics, source: str, name: str, n_train: int, *, sample: dict | None = None,
          sources: list[str] | None = None, n_clouds: int = 1, spacings: list[float] | None = None) -> Path:
    """`sample` (X/y/pts submuestreados) viaja dentro del modelo para poder AÑADIR nubes después sin releer las viejas."""
    import joblib

    f = _model_file(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    bundle = {"model": clf, "feature_names": FEATURE_NAMES,
              "meta": {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "classes": [int(c) for c in clf.classes_],
                       "metrics": metrics, "source": source, "n_train": int(n_train),
                       "sources": sources or [source], "n_clouds": int(n_clouds),
                       "spacings": [float(v) for v in (spacings or [])],
                       "spacing_m": float(np.median(spacings)) if spacings else None}}
    if sample is not None:
        bundle["sample"] = sample
    tmp = f.with_name(f.name + ".part")          # atómico: un fallo a medias no corrompe el modelo previo
    try:
        joblib.dump(bundle, tmp)
        os.replace(tmp, f)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    _write_meta(f, bundle["meta"])
    return f


def _load_sample(name: str) -> tuple[dict | None, dict]:
    """Muestra acumulada de un modelo existente (None si no hay o sus features ya no coinciden) + sus metadatos."""
    f = _model_file(name)
    if not f.is_file():
        return None, {}
    import joblib

    try:
        b = joblib.load(f)
    except Exception:  # noqa: BLE001
        return None, {}
    sample = b.get("sample")
    if b.get("feature_names") != FEATURE_NAMES:
        sample = None
    return sample, b.get("meta", {})


def train_model(training_paths: list[str], name: str, *, add: bool = True, device: str = "auto",
                progress: Progress = _noop) -> dict[str, Any]:
    """Aprende de nubes YA clasificadas (etiquetas ASPRS reales). El modelo queda en ~/.atlasgeo/lidar/models/.

    `add=True` (defecto): si `name` ya existe, el modelo ACUMULA — combina la muestra que guardó con las nubes nuevas
    y reentrena, así un solo modelo crece con cada nube. `add=False` lo reemplaza desde cero."""
    err = deps_error()
    if err:
        return {"error": err}
    if not training_paths:
        return {"error": "Indica al menos una nube clasificada para entrenar."}
    t0 = time.time()
    _tune_memory()
    progress(f"dispositivo: {resolve_device(device)[1]}")
    try:
        Fs, ys, ps = [], [], []
        prev_sample, prev_meta = _load_sample(name) if add else (None, {})
        k0 = int(prev_meta.get("n_clouds", 0)) if prev_sample is not None else 0
        prev_sources = list(prev_meta.get("sources") or []) if prev_sample is not None else []
        spacings = list(prev_meta.get("spacings") or []) if prev_sample is not None else []
        if prev_sample is not None:
            Fs.append(prev_sample["X"]); ys.append(prev_sample["y"]); ps.append(prev_sample["pts"])
            progress(f"añadiendo al modelo '{name}' ({k0} nube(s), {len(prev_sample['y']):,} puntos guardados)")
        elif add and _model_file(name).is_file():
            progress(f"el modelo '{name}' no guarda muestra (es anterior o de otra versión): se reentrena solo con las nubes nuevas")
        for i, path in enumerate(training_paths):
            if not os.path.isfile(path):
                return {"error": f"No existe el archivo: {path}"}
            las = _read(path)
            lab = np.asarray(las.classification).astype(np.int16)
            if len(np.unique(lab[lab > 1])) < 2:
                return {"error": f"'{os.path.basename(path)}' no trae clasificación útil (necesita al menos 2 clases distintas de 0/1)."}
            prep = _prepare(las, progress)
            spacings.append(float(prep["params"]["spacing_m"]))
            lab_core = lab if prep["core"] is None else lab[prep["core"]]
            m = lab_core > 1
            Fs.append(prep["F"][m]); ys.append(lab_core[m]); ps.append(prep["pts"][m] + (k0 + i) * 1e5)
        F, y, pts = np.vstack(Fs), np.concatenate(ys), np.vstack(ps)
        clf, metrics, ids = _fit(F, y, pts, progress, resolve_device(device)[0])
        names = [os.path.basename(p) for p in training_paths]
        sources = prev_sources + names
        sample = {"X": F[ids].astype(np.float32), "y": y[ids].astype(np.int16), "pts": pts[ids]}
        f = _save(clf, metrics, ", ".join(sources), name, int(ids.size), sample=sample, sources=sources,
                  n_clouds=k0 + len(training_paths), spacings=spacings)
        vals, cnt = np.unique(y, return_counts=True)
        return {"model_path": str(f), "name": f.stem, "classes": {str(int(v)): int(c) for v, c in zip(vals, cnt)},
                "metrics": metrics, "trained_on": names, "added_to_existing": prev_sample is not None,
                "n_clouds": k0 + len(training_paths), "n_train": int(ids.size),
                "seconds": round(time.time() - t0, 1)}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"Falló el entrenamiento: {exc}"}
