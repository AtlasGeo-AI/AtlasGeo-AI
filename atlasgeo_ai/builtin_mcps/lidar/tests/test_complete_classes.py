# ==============================================================================
# SCRIPT_ID: lidar_complete_classes_tests
# DESCRIPTION: Clasificación completa sobre una nube sintética con suelo, una casa
#   (techo plano, un retorno), árboles (rugosos, varios retornos), arbustos y un
#   punto bajo: 6, 3/4/5, 7 y nada en 0. Sin red ni PDAL.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de classify.complete"}
# DEPENDENCIES: [pytest, numpy, scipy, laspy]
# EPSG_TARGET: 32718 (sintetico)
# ==============================================================================

from __future__ import annotations

import numpy as np
import pytest

laspy = pytest.importorskip("laspy")
pytest.importorskip("scipy")

from atlasgeo_ai.builtin_mcps.lidar.classify.calibration.zone_classifier import make_zone_classifier  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.classify.complete import classify_arrays, complete_classes, max_points_for_ram, multi_returns  # noqa: E402
from atlasgeo_ai.builtin_mcps.lidar.tests.support import patch_lidar  # noqa: E402

def _cloud(path):
    rng = np.random.default_rng(3)
    parts = []                                                    # (x, y, z, clase, n_retornos)

    def add(x, y, z, c, nr):
        parts.append((np.asarray(x, float), np.asarray(y, float), np.asarray(z, float),
                      np.full(len(x), c, np.uint8), np.full(len(x), nr, np.uint8)))

    gx, gy = rng.uniform(0, 100, 40000), rng.uniform(0, 100, 40000)
    ground_z = lambda a, b: 100 + 0.02 * a                       # noqa: E731
    add(gx, gy, ground_z(gx, gy), 2, 1)
    hx, hy = rng.uniform(20, 32, 3000), rng.uniform(20, 30, 3000)          # casa 12x10 m, techo plano a 6 m
    add(hx, hy, ground_z(hx, hy) + 6.0 + rng.normal(0, 0.02, 3000), 0, 1)
    for cx, cy in ((70, 70), (75, 40), (60, 85)):                          # árboles: copa rugosa, varios retornos
        n = 1500
        r, a = 3 * np.sqrt(rng.random(n)), rng.uniform(0, 2 * np.pi, n)
        tx, ty = cx + r * np.cos(a), cy + r * np.sin(a)
        add(tx, ty, ground_z(tx, ty) + rng.uniform(3, 12, n), 0, 3)
    sx, sy = rng.uniform(40, 50, 800), rng.uniform(60, 70, 800)            # arbustos bajos
    add(sx, sy, ground_z(sx, sy) + rng.uniform(0.4, 1.5, 800), 0, 2)
    rx, ry = rng.uniform(5, 15, 600), rng.uniform(80, 90, 600)               # calle: pegada al suelo, no es vegetación
    add(rx, ry, ground_z(rx, ry) + rng.uniform(0.02, 0.15, 600), 0, 1)
    add([50.0], [50.0], [ground_z(50, 50) - 3.0], 0, 1)                    # punto bajo (ruido)
    x, y, z, c, nr = (np.concatenate(v) for v in zip(*parts))
    hdr = laspy.LasHeader(point_format=3, version="1.2")
    hdr.scales, hdr.offsets = [0.01, 0.01, 0.01], [0, 0, 0]
    las = laspy.LasData(hdr)
    las.x, las.y, las.z, las.classification = x, y, z, c
    las.return_number = np.ones(len(x), np.uint8)
    las.number_of_returns = nr
    las.write(str(path))
    return len(x)


def test_clases_completas(tmp_path):
    src, out = tmp_path / "n.las", tmp_path / "o.las"
    total = _cloud(src)
    rep = complete_classes(str(src), str(out))
    assert "error" not in rep, rep
    got = laspy.read(str(out))
    c = np.asarray(got.classification)
    x, y = np.asarray(got.x), np.asarray(got.y)
    assert len(c) == total and (c != 0).all()                               # nada queda «nunca clasificado»
    house = (x > 21) & (x < 31) & (y > 21) & (y < 29) & (c != 2)
    assert (c[house] == 6).mean() > 0.8                                     # el techo es edificio
    trees = (np.hypot(x - 70, y - 70) < 2.5) & (c != 2)
    assert (c[trees] == 6).mean() < 0.05 and np.isin(c[trees], (4, 5)).mean() > 0.9
    shrubs = (x > 40.5) & (x < 49.5) & (y > 60.5) & (y < 69.5) & (c != 2)
    assert (c[shrubs] == 3).mean() > 0.9
    assert c[np.argmin(np.asarray(got.z) - 0.02 * x)] == 7                  # el punto bajo es ruido
    assert rep["class_counts"][2] == 40000                                  # el suelo no se toca
    road = (x > 5.5) & (x < 14.5) & (y > 80.5) & (y < 89.5) & (c != 2)
    assert (c[road] == 1).mean() > 0.9


def test_errores(tmp_path):
    src = tmp_path / "n.las"
    _cloud(src)
    assert "error" in complete_classes(str(src), str(src))
    assert "error" in complete_classes(str(src), str(tmp_path / "o.las"), veg_low=5, veg_high=2)
    assert "error" in complete_classes(str(src), str(tmp_path / "o.las"), veg_min=3)


def test_por_arreglos_igual_que_por_archivo(tmp_path):
    """La misma función sirve por zona (arreglos): mismo resultado que la nube entera."""
    src, out = tmp_path / "n.las", tmp_path / "o.las"
    _cloud(src)
    complete_classes(str(src), str(out))
    las = laspy.read(str(src))
    arr = classify_arrays(las.x, las.y, las.z, las.classification, multi_returns(las))
    assert np.array_equal(arr, np.asarray(laspy.read(str(out)).classification))
    assert classify_arrays(las.x, las.y, las.z, np.zeros(len(arr), np.uint8)) is None      # sin suelo


def test_limite_automatico_por_ram(tmp_path, monkeypatch):
    src = tmp_path / "n.las"
    _cloud(src)
    patch_lidar(monkeypatch, "max_points_for_ram", lambda: 1000)
    rep = complete_classes(str(src), str(tmp_path / "o.las"))
    assert "error" in rep and "por zonas" in rep["error"] and not (tmp_path / "o.las").exists()
    monkeypatch.undo()
    assert max_points_for_ram() > 0


@pytest.mark.parametrize("complete", [True, False])
def test_flujo_por_zonas_completa_clases(tmp_path, monkeypatch, complete):
    """Con «Nube completa» las clases se completan dentro de cada zona (sin leer la nube entera)."""
    src = tmp_path / "n.las"
    _cloud(src)
    las = laspy.read(str(src))
    g = np.asarray(las.classification) == 2
    gx, gy, gz = (np.asarray(v)[g] for v in (las.x, las.y, las.z))
    patch_lidar(monkeypatch, "_ground_points", lambda *a, **k: (gx, gy, gz))   # el filtro de suelo (PDAL) devuelve el suelo real
    las.classification = np.zeros(len(g), np.uint8)                                  # la zona llega sin clasificar
    classify = make_zone_classifier({"method": "smrf", "name": "t"}, 1.0, consensus=False, adaptive=False,
                                             complete=complete)
    new, _ = classify(las, "z1")
    got = set(np.unique(new).tolist())
    assert 0 not in got and 2 in got
    assert ({3, 4, 6} <= got) if complete else (got == {1, 2})
