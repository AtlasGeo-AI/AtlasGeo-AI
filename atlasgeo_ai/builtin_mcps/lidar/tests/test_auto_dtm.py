"""MDT automático: perfil de terreno, candidatos, limpieza de picos y validación cruzada (sin PDAL)."""

from __future__ import annotations

import numpy as np

from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.metrics import _score, consensus_merge, holdout, local_spikes  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.profile import candidates, terrain_profile  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.zones import classify_zones  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.core.spatial import lowest_per_cell  # noqa: E402

def _grid(fn, n=90):
    xs, ys = np.meshgrid(np.linspace(0, 300, n), np.linspace(0, 300, n))
    x, y = xs.ravel(), ys.ravel()
    return x, y, fn(x, y)


def test_perfil_distingue_llano_y_escarpado():
    x, y, z = _grid(lambda x, y: 10 + 0.01 * x)
    assert terrain_profile(x, y, z)["label"] == "llano"
    x, y, z = _grid(lambda x, y: 0.9 * x)            # ~42° de pendiente
    assert terrain_profile(x, y, z)["label"] == "escarpado"


def test_candidatos_segun_terreno():
    llano = candidates({"label": "llano", "objects_dense": False})
    ciudad = candidates({"label": "llano", "objects_dense": True})
    assert any(c["method"] == "csf" for c in llano) and len(llano) >= 5
    assert min(c["params"]["window"] for c in ciudad if c["method"] == "smrf") >= 32     # ventana mayor que los edificios


def test_local_spikes_quita_picos_y_conserva_terreno():
    x, y, z = _grid(lambda x, y: 20 + 0.05 * x + 2 * np.sin(y / 40))
    z2 = z.copy()
    z2[[10, 500, 3000]] += 6.0       # vegetación colada
    z2[[77, 4000]] -= 5.0            # punto bajo (multitrayecto)
    keep = local_spikes(x, y, z2)
    assert not keep[[10, 500, 3000, 77, 4000]].any()
    assert keep.mean() > 0.99


def test_holdout_mide_error_bajo_en_suelo_limpio_y_alto_con_ruido():
    rng = np.random.default_rng(1)
    x, y, z = _grid(lambda x, y: 20 + 0.05 * x)
    limpio = holdout(x, y, z, rng)
    sucio = holdout(x, y, z + np.random.default_rng(2).normal(0, 0.5, z.size), rng)
    assert limpio["rmse"] < 0.05 and sucio["rmse"] > 5 * limpio["rmse"]


def test_score_penaliza_baja_cobertura():
    m = {"rmse": 0.1, "p95": 0.2, "mae": 0.1, "n": 100}
    assert _score(m, 1.0) < _score(m, 0.3)
    assert _score(None, 1.0) > 1e6


def test_consenso_toma_el_metodo_mas_bajo_donde_discrepan_y_rellena_huecos():
    rng = np.random.default_rng(4)
    n = 4000
    x, y = rng.uniform(0, 100, n), rng.uniform(0, 100, n)
    z = 10 + 0.02 * x
    zb = z.copy()
    veg = (x > 50)                                    # A dejó vegetación como suelo en la mitad este (+3 m)
    za = z + np.where(veg, 3.0, 0.0)
    xb, yb = x[y < 90], y[y < 90]                     # B no tiene datos en la franja norte
    x2, y2, z2, st, (cx, cy, dz) = consensus_merge((x, y, za), (xb, yb, zb[y < 90]), 5.0, 0.3)
    east = x2 > 55
    assert abs(float(np.mean(z2[east] - (10 + 0.02 * x2[east])))) < 0.5      # ganó el método bajo (B) en discrepancia
    assert st["cells_disagree"] > 0 and st["cells_agree"] > 0
    assert (dz > 0).sum() >= st["cells_disagree"]                             # A más alto que B en las discrepantes
    assert y2.max() > 90                                                      # la franja sin B se conserva con A


def test_lowest_per_cell_both_conserva_el_mas_bajo_y_el_mas_alto():
    x = np.array([0.1, 0.2, 0.3, 5.1, 5.2])
    y = np.zeros(5)
    z = np.array([3.0, 1.0, 2.0, 7.0, 9.0])
    bajo = lowest_per_cell(x, y, z, 1.0, 0.0, 0.0)
    ambos = lowest_per_cell(x, y, z, 1.0, 0.0, 0.0, both=True)
    assert sorted(z[bajo]) == [1.0, 7.0]                 # un punto por celda: el más bajo
    assert sorted(z[ambos]) == [1.0, 3.0, 7.0, 9.0]      # más el más alto de cada celda


def test_classify_zones_adelgazada_procesa_muchos_menos_puntos(tmp_path):
    import laspy

    rng = np.random.default_rng(3)
    n = 120_000                                            # 48 pts/m² en 50×50 m
    h = laspy.LasHeader(point_format=3, version="1.2")
    h.scales, h.offsets = [0.001] * 3, [0, 0, 0]
    las = laspy.LasData(h)
    las.x, las.y, las.z = rng.uniform(0, 50, n), rng.uniform(0, 50, n), rng.uniform(0, 5, n)
    las.write(str(tmp_path / "a.las"))
    zonas = [{"name": "Z1", "bbox": [0, 0, 25, 50]}, {"name": "Z2", "bbox": [25, 0, 50, 50]}]

    def clasificador(zona, nombre, nucleo):                # sin PDAL: marca todo como suelo
        return np.full(len(zona.points), 2, dtype=np.uint8), {}

    completa = classify_zones(str(tmp_path / "a.las"), str(tmp_path / "c.las"), zonas, zone_classifier=clasificador)
    fina = classify_zones(str(tmp_path / "a.las"), str(tmp_path / "f.las"), zonas, zone_classifier=clasificador, thin_cell=1.0)
    assert completa["total_points"] == n
    assert fina["total_points"] < 0.05 * n and fina["total_points"] > 1000           # ~1 punto por celda de 1 m (2 500)
    assert len(laspy.read(str(tmp_path / "f.las")).points) == fina["total_points"]
