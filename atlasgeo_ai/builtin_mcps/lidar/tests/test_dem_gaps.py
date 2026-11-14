# ==============================================================================
# SCRIPT_ID: lidar_dem_gaps_tests
# DESCRIPTION: Relleno suave de huecos sin suelo del MDT (dem_gaps): recupera planos y lomas
#   sin facetas, no toca las celdas con suelo cerca y respeta el sin dato. Sin red ni PDAL.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de dem_gaps.fill_gaps_smooth y ground_spacing"}
# DEPENDENCIES: [pytest, numpy, scipy]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("scipy")

from atlasgeo_ai.builtin_mcps.lidar import dem_gaps  # noqa: E402

RES = 0.5
NOD = -9999.0


def _grid(n=120):
    yy, xx = np.mgrid[0:n, 0:n] * RES
    return xx, yy


def _with_hole(z, r0, r1, c0, c1):
    """Simula el TIN: dentro del hueco no hay suelo y el valor es la interpolación en línea recta entre los bordes."""
    count = np.ones(z.shape, dtype=np.int32)
    count[r0:r1, c0:c1] = 0
    facet = z.copy()
    left, right = z[r0:r1, c0 - 1], z[r0:r1, c1]
    t = (np.arange(c0, c1) - (c0 - 1)) / float(c1 - (c0 - 1))
    facet[r0:r1, c0:c1] = left[:, None] + (right - left)[:, None] * t[None, :]
    return facet, count


def test_plano_inclinado_se_recupera_exacto():
    xx, yy = _grid()
    z = 100 + 0.3 * xx - 0.1 * yy
    facet, count = _with_hole(z, 40, 80, 50, 90)
    out, st = dem_gaps.fill_gaps_smooth(facet, count, RES, NOD)
    assert st["holes"] == 1 and st["filled_pct"] > 0
    assert np.abs(out - z).max() < 1e-3                  # un plano es biarmónico: se recupera sin error


def test_loma_curva_sin_facetas_y_mejor_que_el_tin():
    xx, yy = _grid()
    z = 50 + 8 * np.exp(-((xx - 30) ** 2 + (yy - 30) ** 2) / 300.0)     # loma suave
    facet, count = _with_hole(z, 45, 75, 45, 75)
    out, _ = dem_gaps.fill_gaps_smooth(facet, count, RES, NOD)
    hole = count == 0
    err_new = np.abs(out[hole] - z[hole]).mean()
    err_tin = np.abs(facet[hole] - z[hole]).mean()
    assert err_new < 0.25 * err_tin
    gy, gx = np.gradient(out, RES)
    assert np.abs(np.diff(gx[hole].reshape(30, 30), axis=1)).max() < 0.05   # pendiente continua: sin aristas de faceta


def test_no_toca_celdas_con_suelo_ni_huecos_pequenos():
    xx, yy = _grid()
    z = 10 + 0.05 * xx
    count = np.ones(z.shape, dtype=np.int32)
    count[10, 10] = 0                                     # una celda sin suelo entre puntos: TIN normal, no es hueco
    noisy = z + np.random.default_rng(1).normal(0, 0.02, z.shape)
    out, st = dem_gaps.fill_gaps_smooth(noisy, count, RES, NOD)
    assert st["holes"] == 0 and np.array_equal(out, noisy.astype(np.float32))


def test_respeta_el_sin_dato():
    xx, yy = _grid()
    z = 20 + 0.1 * yy
    facet, count = _with_hole(z, 30, 60, 30, 60)
    facet[:, :10] = NOD
    count[:, :10] = 0
    out, _ = dem_gaps.fill_gaps_smooth(facet, count, RES, NOD)
    assert (out[:, :10] == NOD).all()
    assert np.abs(out[30:60, 30:60] - z[30:60, 30:60]).max() < 1e-3


def test_separacion_del_suelo():
    count = np.full((10, 10), 4, dtype=np.int32)          # 4 puntos por celda de 0.5 m = 16 pt/m2 -> 0.25 m
    valid = np.ones((10, 10), bool)
    assert dem_gaps.ground_spacing(count, valid, 0.5) == pytest.approx(0.25)
    assert dem_gaps.ground_spacing(np.zeros((3, 3)), np.ones((3, 3), bool), 1.0) is None
