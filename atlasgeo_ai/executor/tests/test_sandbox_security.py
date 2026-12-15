"""Tests de endurecimiento del Sandbox: entorno por lista blanca (sin HOME real ni PYTHONPATH del repo), lista
negra de claves de env del LLM, salida parcial en timeout y tope de bytes de salida."""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.executor.sandbox import (
    ResourceLimits,
    Sandbox,
    build_safe_env,
    validate_env_extra,
)


def _run(sb: Sandbox, code: str, **kw):
    return asyncio.run(sb.run_python(code, script_id="t_sec", **kw))


@pytest.fixture()
def sb(tmp_path):
    return Sandbox(logger=logging.getLogger("t_sandbox_sec"), base_dir=tmp_path / "sbx")


def test_safe_env_is_allowlist(monkeypatch, tmp_path):
    monkeypatch.setenv("MY_SECRET_THING", "x")
    monkeypatch.setenv("RANDOM_OTHER", "y")
    monkeypatch.setenv("PYTHONPATH", "/repo")
    env = build_safe_env(home=tmp_path)
    assert "MY_SECRET_THING" not in env
    assert "RANDOM_OTHER" not in env
    assert "PYTHONPATH" not in env
    assert env["HOME"] == str(tmp_path)
    assert env["USERPROFILE"] == str(tmp_path)
    assert env["APPDATA"] == str(tmp_path)
    assert env["LOCALAPPDATA"] == str(tmp_path)


def test_safe_env_limita_hilos_de_blas(monkeypatch, tmp_path):
    """numpy/scipy reservan un bufer por hilo al importarse: con todos los hilos agotan los 512 MB del sandbox."""
    monkeypatch.delenv("ATLASGEO_SANDBOX_THREADS", raising=False)
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "16")
    env = build_safe_env(home=tmp_path)
    assert env["OPENBLAS_NUM_THREADS"] == env["OMP_NUM_THREADS"] == env["MKL_NUM_THREADS"] == "2"
    monkeypatch.setenv("ATLASGEO_SANDBOX_THREADS", "1")
    assert build_safe_env(home=tmp_path)["OPENBLAS_NUM_THREADS"] == "1"
    assert build_safe_env(home=tmp_path, extra={"OMP_NUM_THREADS": "4"})["OMP_NUM_THREADS"] == "4"


def test_sandbox_importa_numpy_y_scipy_dentro_del_tope(sb):
    pytest.importorskip("scipy")
    res = _run(sb, "import numpy, scipy.ndimage\na = numpy.zeros((3, 4641, 4275), numpy.float32)\nprint(a.nbytes)")
    assert res.exit_code == 0, res.stderr


def test_validate_env_extra_blocks_dangerous_keys():
    ok, bad = validate_env_extra(
        {"PATH": "x", "pythonpath": "y", "PYTHONHOME": "z", "MY_VAR": "1", "LD_PRELOAD": "a", "bad key": "b"}
    )
    assert ok == {"MY_VAR": "1"}
    assert set(bad) == {"PATH", "pythonpath", "PYTHONHOME", "LD_PRELOAD", "bad key"}


def test_script_sees_temp_home_not_real_profile(sb, monkeypatch):
    # user_home() (perfil de AtlasGeo) debe resolverse DENTRO del HOME temporal del
    # sandbox: la configuración real (contraseñas de PostGIS) no es alcanzable.
    monkeypatch.delenv("ATLASGEO_HOME", raising=False)
    code = (
        "import os\n"
        "from pathlib import Path\n"
        "print('HOME=' + os.environ.get('HOME', ''))\n"
        "print('PP=' + os.environ.get('PYTHONPATH', ''))\n"
        "print('PHOME=' + str(Path.home()))\n"
    )
    res = _run(sb, code)
    assert res.success, res.stderr
    lines = dict(ln.strip().split("=", 1) for ln in res.stdout.splitlines() if "=" in ln)
    real_home = str(Path.home())
    assert lines["HOME"] != real_home
    assert lines["PHOME"] != real_home
    assert lines["PP"] == ""


def test_env_blacklisted_key_rejected_without_running(sb):
    res = _run(sb, "print('hola')", env_extra={"PYTHONPATH": "/evil"})
    assert not res.success
    assert "PYTHONPATH" in (res.error or "")
    assert res.stdout == ""


def test_allowed_env_extra_reaches_script(sb):
    res = _run(sb, "import os; print(os.environ['MI_PARAM'])", env_extra={"MI_PARAM": "42"})
    assert res.success, res.stderr
    assert res.stdout.strip() == "42"


def test_timeout_keeps_partial_output(sb):
    code = "import time, sys\nprint('parcial', flush=True)\ntime.sleep(30)\n"
    res = _run(sb, code, timeout=3)
    assert res.timed_out
    assert "parcial" in res.stdout


def test_output_is_capped_in_bytes(sb):
    code = "import sys\nsys.stdout.write('x' * 5_000_000)\n"
    res = _run(sb, code, limits=ResourceLimits(cpu_seconds=60, memory_mb=512, max_output_bytes=10_000))
    assert res.success
    assert len(res.stdout) < 11_000
    assert "truncada" in res.stdout


def test_limits_configurable_by_env(monkeypatch):
    monkeypatch.setenv("ATLASGEO_SANDBOX_MEM_MB", "256")
    monkeypatch.setenv("ATLASGEO_SANDBOX_TIMEOUT", "7")
    assert ResourceLimits().memory_mb == 256
    assert Sandbox(logger=logging.getLogger("t")).default_timeout == 7.0


def test_cancelar_la_llamada_borra_la_carpeta_del_sandbox(tmp_path):
    """Una llamada cancelada no devuelve resultado: la carpeta de la sesion la borra el propio sandbox."""
    import asyncio
    import logging

    from atlasgeo_ai.executor.sandbox import Sandbox

    sb = Sandbox(logging.getLogger("t"), base_dir=tmp_path / "sbx")

    async def run():
        task = asyncio.create_task(sb.run_python("import time; time.sleep(30)", script_id="largo", timeout=60))
        await asyncio.sleep(1.5)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run())
    assert not any((tmp_path / "sbx").iterdir())


def test_safe_env_no_desactiva_la_verificacion_ssl_de_gdal(monkeypatch, tmp_path):
    """SEC-18: GDAL_HTTP_UNSAFESSL del entorno del usuario no llega al codigo del LLM."""
    monkeypatch.setenv("GDAL_HTTP_UNSAFESSL", "YES")
    monkeypatch.setenv("GDAL_DATA", "/gdal")
    env = build_safe_env(home=tmp_path)
    assert "GDAL_HTTP_UNSAFESSL" not in env and env["GDAL_DATA"] == "/gdal"
