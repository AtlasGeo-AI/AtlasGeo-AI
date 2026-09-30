"""MDT automático: perfil de terreno, candidatos, limpieza de picos y validación cruzada (sin PDAL)."""

from __future__ import annotations

import numpy as np

from atlas_ai.builtin_mcps.lidar import auto_dtm


def _grid(fn, n=90):
    xs, ys = np.meshgrid(np.linspace(0, 300, n), np.linspace(0, 300, n))
    x, y = xs.ravel(), ys.ravel()
    return x, y, fn(x, y)


def test_perfil_distingue_llano_y_escarpado():
    x, y, z = _grid(lambda x, y: 10 + 0.01 * x)
    assert auto_dtm.terrain_profile(x, y, z)["label"] == "llano"
    x, y, z = _grid(lambda x, y: 0.9 * x)            # ~42° de pendiente
    assert auto_dtm.terrain_profile(x, y, z)["label"] == "escarpado"


def test_candidatos_segun_terreno():
    llano = auto_dtm.candidates({"label": "llano", "objects_dense": False})
    ciudad = auto_dtm.candidates({"label": "llano", "objects_dense": True})
    assert any(c["method"] == "csf" for c in llano) and len(llano) >= 5
    assert min(c["params"]["window"] for c in ciudad if c["method"] == "smrf") >= 32     # ventana mayor que los edificios


def test_local_spikes_quita_picos_y_conserva_terreno():
    x, y, z = _grid(lambda x, y: 20 + 0.05 * x + 2 * np.sin(y / 40))
    z2 = z.copy()
    z2[[10, 500, 3000]] += 6.0       # vegetación colada
    z2[[77, 4000]] -= 5.0            # punto bajo (multitrayecto)
    keep = auto_dtm.local_spikes(x, y, z2)
    assert not keep[[10, 500, 3000, 77, 4000]].any()
    assert keep.mean() > 0.99


def test_holdout_mide_error_bajo_en_suelo_limpio_y_alto_con_ruido():
    rng = np.random.default_rng(1)
    x, y, z = _grid(lambda x, y: 20 + 0.05 * x)
    limpio = auto_dtm.holdout(x, y, z, rng)
    sucio = auto_dtm.holdout(x, y, z + np.random.default_rng(2).normal(0, 0.5, z.size), rng)
    assert limpio["rmse"] < 0.05 and sucio["rmse"] > 5 * limpio["rmse"]


def test_score_penaliza_baja_cobertura():
    m = {"rmse": 0.1, "p95": 0.2, "mae": 0.1, "n": 100}
    assert auto_dtm._score(m, 1.0) < auto_dtm._score(m, 0.3)
    assert auto_dtm._score(None, 1.0) > 1e6


def test_consenso_toma_el_metodo_mas_bajo_donde_discrepan_y_rellena_huecos():
    rng = np.random.default_rng(4)
    n = 4000
    x, y = rng.uniform(0, 100, n), rng.uniform(0, 100, n)
    z = 10 + 0.02 * x
    zb = z.copy()
    veg = (x > 50)                                    # A dejó vegetación como suelo en la mitad este (+3 m)
    za = z + np.where(veg, 3.0, 0.0)
    xb, yb = x[y < 90], y[y < 90]                     # B no tiene datos en la franja norte
    x2, y2, z2, st, (cx, cy, dz) = auto_dtm.consensus_merge((x, y, za), (xb, yb, zb[y < 90]), 5.0, 0.3)
    east = x2 > 55
    assert abs(float(np.mean(z2[east] - (10 + 0.02 * x2[east])))) < 0.5      # ganó el método bajo (B) en discrepancia
    assert st["cells_disagree"] > 0 and st["cells_agree"] > 0
    assert (dz > 0).sum() >= st["cells_disagree"]                             # A más alto que B en las discrepantes
    assert y2.max() > 90                                                      # la franja sin B se conserva con A
