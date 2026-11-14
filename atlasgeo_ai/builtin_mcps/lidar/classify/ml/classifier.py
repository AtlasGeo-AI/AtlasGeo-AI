# ==============================================================================
# SCRIPT_ID: lidar_classify_ml_classifier
# DESCRIPTION: Clasificador ML (pseudo-etiquetas + gradiente) y clasificación de una nube completa.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [numpy, laspy, rasterio, scipy, pdal (opcional)]
# EPSG_TARGET: dynamic (CRS de la nube; proyectado en metros)
# ==============================================================================
"""Clasificador ML (pseudo-etiquetas + gradiente) y clasificación de una nube completa."""

from __future__ import annotations

import os
import time
from typing import Any

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.ml.device import LIMITS, _nvidia, _tune_memory, resolve_device
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.features import _f, _prepare, pseudo_labels
from atlasgeo_ai.builtin_mcps.lidar.classify.ml.models import _load_bundle, _save
from atlasgeo_ai.builtin_mcps.lidar.core.io import _read_las, _same_file
from atlasgeo_ai.builtin_mcps.lidar.core.progress import Cancelled, Progress, _noop


MAX_TRAIN_PER_CLASS = 40_000

CLASS_NAMES = {2: "suelo", 3: "veg. baja", 4: "veg. media", 5: "veg. alta", 6: "edificio", 7: "ruido", 18: "ruido alto"}

_PRESERVED_MIN = 8     # clases ASPRS >= 8 que ya traía la nube (agua, puente...) se respetan salvo 18


def deps_error() -> str | None:
    """Mensaje accionable si falta algo del stack ML; None si todo está."""
    missing = []
    for mod, pip in (("numpy", "numpy"), ("laspy", "laspy[lazrs]"), ("scipy", "scipy"), ("sklearn", "scikit-learn"), ("joblib", "joblib")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pip)
    if missing:
        return ("Falta instalar para la clasificación ML: " + ", ".join(missing)
                + ". Instala el extra con: `atlasgeo install extras lidar`.")
    return None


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
    for start in range(0, n, LIMITS.chunk):
        tick("")
        sl = slice(start, min(start + LIMITS.chunk, n))
        _, idx = tree.query(pts[sl], k=min(k, n), workers=-1)
        nbl = labels[idx]
        counts = np.stack([(nbl == c).sum(axis=1) for c in classes], axis=1)
        out[sl] = classes[counts.argmax(axis=1)]
    out[protect] = labels[protect]
    return out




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
    for i in range(0, F.shape[0], LIMITS.chunk):
        progress("")
        parts.append(clf.predict_proba(F[i:i + LIMITS.chunk]))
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
        for i in range(0, j.size, LIMITS.chunk * 10):
            progress("")
            sl = slice(i, i + LIMITS.chunk * 10)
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
        las = _read_las(input_path)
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
