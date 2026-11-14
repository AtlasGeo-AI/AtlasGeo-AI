# ==============================================================================
# SCRIPT_ID: lidar_classify_ml_models
# DESCRIPTION: Persistencia de modelos de clasificación LiDAR: rutas, metadatos, carga y guardado.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Persistencia de modelos de clasificación LiDAR: rutas, metadatos, carga y guardado."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.ml.features import FEATURE_NAMES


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


def _load_bundle(model: str):
    import joblib

    f = _model_file(model)
    if not f.is_file():
        raise FileNotFoundError(f"No existe el modelo '{model}'. Modelos: atlasgeo lidar models")
    return joblib.load(f), f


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
