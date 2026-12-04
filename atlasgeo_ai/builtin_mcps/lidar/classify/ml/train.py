# ==============================================================================
# SCRIPT_ID: lidar_classify_ml_train
# DESCRIPTION: Entrenamiento de modelos con nubes ya clasificadas (etiquetas ASPRS reales).
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Entrenamiento de modelos con nubes ya clasificadas (etiquetas ASPRS reales)."""

from __future__ import annotations

import os
import time
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.ml.classifier import _fit, deps_error
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.device import _tune_memory, resolve_device
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.features import _prepare
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.models import _load_sample, _model_file, _save
from atlasgeo_ai.builtin_mcps.lidar.core.io import _read_las
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Progress, _noop




def train_model(training_paths: list[str], name: str, *, add: bool = True, device: str = "auto",
                progress: Progress = _noop) -> dict[str, Any]:
    """Aprende de nubes YA clasificadas (etiquetas ASPRS reales). El modelo queda en ~/.atlasgeo/biblioteca/modelos/lidar/.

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
            las = _read_las(path)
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
