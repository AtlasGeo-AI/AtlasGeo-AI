"""Fixtures del MCP de Metashape: perfil temporal y Metashape SIMULADO (tests/fixtures/fake_metashape_env).

El runtime corre como subproceso real (`python run_in_metashape.py pedido.json`) contra el modulo simulado,
igual que con `metashape.exe -r`. La instalacion real de Metashape (si la hay) se oculta."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

FAKE_DIR = Path(__file__).parent / "fixtures" / "fake_metashape_env"


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    from atlasgeo_ai import paths
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
    from atlasgeo_ai.builtin_mcps.metashape.core import install

    monkeypatch.setenv(paths.ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    monkeypatch.delenv(protocol.ENV_BRIDGE_DIR, raising=False)
    # Dentro de Metashape el cargador del puente apunta al manifiesto; aqui se hace lo mismo.
    monkeypatch.setenv(protocol.ENV_PATHS_MANIFEST, str(paths.publish_layout()))
    monkeypatch.setenv("METASHAPE_PYTHON_PATH", sys.executable)
    monkeypatch.delenv("METASHAPE_EXE", raising=False)
    monkeypatch.setattr(install, "find_exe", lambda: None)
    monkeypatch.setenv("PYTHONPATH", str(FAKE_DIR) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    monkeypatch.delenv("FAKE_METASHAPE_FAIL_ALIGN", raising=False)
    monkeypatch.delenv("FAKE_METASHAPE_SLEEP", raising=False)
    return tmp_path


@pytest.fixture()
def env(perfil):
    photos = perfil / "fotos"
    photos.mkdir()
    for i in range(5):
        (photos / f"IMG_{i}.jpg").write_bytes(b"jpg")
    (photos / "notas.txt").write_text("x", encoding="utf-8")
    return perfil, photos


@pytest.fixture()
def fake_metashape(monkeypatch):
    """El modulo simulado importado en este proceso (para probar el runtime sin subproceso)."""
    monkeypatch.syspath_prepend(str(FAKE_DIR))
    sys.modules.pop("Metashape", None)
    import Metashape

    yield Metashape
    sys.modules.pop("Metashape", None)


def wait_job(job_id: str, timeout: float = 60.0) -> dict:
    from atlasgeo_ai.builtin_mcps.metashape.session import jobs

    end = time.time() + timeout
    while time.time() < end:
        st = jobs.status(job_id)
        if st.get("state") not in ("running", None):
            return st
        time.sleep(0.3)
    raise AssertionError(f"job {job_id} no terminó: {jobs.status(job_id)}")
