# ==============================================================================
# SCRIPT_ID: gateway_script_reuse_tests
# DESCRIPTION: Tests del ciclo de aprendizaje (F5): reutilizar un script guardado
#   por su id sin reenviar el codigo (run_generated_script) en el sandbox real,
#   registro unificado runtime + cerebros, versionado al reemplazar, deteccion de
#   duplicados y metrica de uso. Perfil y rutas aislados en tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de tools.script_registry y run_generated_script"}
# DEPENDENCIES: [pytest, gateway.local_tools, tools.script_registry, executor.sandbox]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.executor.sandbox import Sandbox  # noqa: E402
from atlasgeo_ai.gateway import local_tools  # noqa: E402
from atlasgeo_ai.tools import script_registry as reg  # noqa: E402

HEADER = """# ==============================================================================
# SCRIPT_ID: {sid}
# DESCRIPTION: {desc}
# INPUTS: {{}}
# OUTPUTS: {{}}
# DEPENDENCIES: []
# EPSG_TARGET: dynamic
# ==============================================================================
"""


def _script(sid: str, desc: str, body: str = 'print("hola desde el script")') -> str:
    return HEADER.format(sid=sid, desc=desc) + body + "\n"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    runtime = tmp_path / "gen"
    (runtime / "executor").mkdir(parents=True)
    monkeypatch.setattr(local_tools, "SCRIPTS_PATH", str(runtime))
    monkeypatch.setattr(reg, "brain_script_dirs", lambda: [])
    return runtime


def _sandbox(tmp_path: Path) -> Sandbox:
    return Sandbox(logger=logging.getLogger("t_reuse"))


def _run(sandbox, args):
    res = asyncio.run(local_tools._handle_run_script(None, sandbox, None, args))
    return res, json.loads(res["content"][0]["text"]) if not res["isError"] else None


def test_run_generated_script_ejecuta_sin_reenviar_codigo(env, tmp_path):
    (env / "executor" / "saludo.py").write_text(_script("saludo", "Imprime un saludo"), encoding="utf-8")
    res, payload = _run(_sandbox(tmp_path), {"script_id": "saludo"})
    assert not res["isError"] and payload["success"] is True
    assert "hola desde el script" in payload["stdout"]
    assert payload["reused_script"] == {"script_id": "saludo", "origin": "runtime"}


def test_uso_se_registra_y_alimenta_la_metrica(env, tmp_path):
    (env / "executor" / "saludo.py").write_text(_script("saludo", "Imprime un saludo"), encoding="utf-8")
    reg.record_created("saludo", "executor")
    sb = _sandbox(tmp_path)
    _run(sb, {"script_id": "saludo"})
    _run(sb, {"script_id": "saludo"})
    st = reg.learning_stats()
    assert st["scripts_created"] == 1 and st["total_runs"] == 2
    assert st["reuse_pct"] == 100.0 and st["top"][0]["script_id"] == "saludo"


def test_script_inexistente_da_error_accionable(env, tmp_path):
    res, _ = _run(_sandbox(tmp_path), {"script_id": "no_existe"})
    assert res["isError"] and "list_generated_scripts" in res["content"][0]["text"]
    res, _ = _run(_sandbox(tmp_path), {})
    assert res["isError"]


def test_script_peligroso_no_corre_aunque_este_guardado(env, tmp_path):
    (env / "executor" / "malo.py").write_text(
        _script("malo", "hace algo feo", "import os\nos.system('echo hola')"), encoding="utf-8"
    )
    res, _ = _run(_sandbox(tmp_path), {"script_id": "malo"})
    assert res["isError"] and "inspección de seguridad" in res["content"][0]["text"]


def test_fallo_del_script_cuenta_como_failure(env, tmp_path):
    (env / "executor" / "roto.py").write_text(_script("roto", "falla", "raise SystemExit(3)"), encoding="utf-8")
    _, payload = _run(_sandbox(tmp_path), {"script_id": "roto"})
    assert payload["success"] is False
    rec = json.loads(reg.usage_path().read_text(encoding="utf-8"))["scripts"]["roto"]
    assert rec["runs"] == 1 and rec["failures"] == 1


def test_registro_unifica_cerebros_con_prioridad_runtime(env, tmp_path, monkeypatch):
    base = tmp_path / "base_scripts"
    base.mkdir()
    (base / "solo_base.py").write_text(_script("solo_base", "viene del BASE"), encoding="utf-8")
    (base / "saludo.py").write_text(_script("saludo", "version base"), encoding="utf-8")
    (env / "executor" / "saludo.py").write_text(_script("saludo", "version runtime"), encoding="utf-8")
    monkeypatch.setattr(reg, "brain_script_dirs", lambda: [("base", base)])

    entries = {e["script_id"]: e for e in reg.iter_scripts(env)}
    assert entries["solo_base"]["origin"] == "base"
    assert entries["saludo"]["origin"] == "runtime"          # gana el runtime
    res, payload = _run(_sandbox(tmp_path), {"script_id": "solo_base"})  # se ejecuta el del BASE
    assert payload["success"] and payload["reused_script"]["origin"] == "base"

    listed = json.loads(asyncio.run(local_tools._handle_list_scripts({}))["content"][0]["text"])
    assert {"executor", "brain"} <= set(listed)


def test_versionado_al_reemplazar(env, tmp_path):
    dest = env / "executor" / "algo.py"
    assert reg.archive_previous(dest, "x") is None                 # no existe aún
    dest.write_text("v1", encoding="utf-8")
    assert reg.archive_previous(dest, "v1") is None                # mismo contenido: nada que versionar
    old = reg.archive_previous(dest, "v2")
    assert old is not None and old.read_text(encoding="utf-8") == "v1"
    assert old.parent.name == "_versions"


def test_persist_script_versiona_y_cuenta(env, tmp_path, monkeypatch):
    import atlasgeo_ai.tools.graphify_mgr as gm

    monkeypatch.setattr(gm, "schedule_update", lambda logger=None: {"estado": "programado"})
    monkeypatch.setattr(local_tools, "register_validated", lambda *a, **k: {"estado": "ok"})

    class R:
        produced_files: list = []
        workdir = None

    class L:
        info = warning = error = staticmethod(lambda *a, **k: None)

    local_tools._persist_script(_script("calc", "calcula A"), "calc", "executor", R(), L())
    out = local_tools._persist_script(_script("calc", "calcula B", "print(2)"), "calc", "executor", R(), L())
    assert "replaced_version" in out and Path(out["replaced_version"]).is_file()
    rec = json.loads(reg.usage_path().read_text(encoding="utf-8"))["scripts"]["calc"]
    assert rec["versions"] == 1 and rec["created"]


def test_find_similar_detecta_duplicados(env):
    (env / "executor" / "calcular_ndvi_sentinel.py").write_text(
        _script("calcular_ndvi_sentinel", "Calcula el NDVI de una escena Sentinel-2"), encoding="utf-8"
    )
    (env / "executor" / "buffer_simple.py").write_text(_script("buffer_simple", "Buffer de puntos"), encoding="utf-8")
    sim = reg.find_similar("ndvi_sentinel_calculo", "Calcula el NDVI de Sentinel-2", env, threshold=0.4)
    assert sim and sim[0]["script_id"] == "calcular_ndvi_sentinel"
    assert reg.find_similar("otra_cosa_total", "geometrias raras", env) == []


def test_validate_script_advierte_de_similares(env, tmp_path, monkeypatch):
    import atlasgeo_ai.tools.graphify_mgr as gm

    monkeypatch.setattr(gm, "schedule_update", lambda logger=None: {"estado": "programado"})
    monkeypatch.setattr(local_tools, "register_validated", lambda *a, **k: {"estado": "ok"})
    (env / "executor" / "calcular_ndvi_sentinel.py").write_text(
        _script("calcular_ndvi_sentinel", "Calcula el NDVI de una escena Sentinel-2"), encoding="utf-8"
    )
    code = _script("ndvi_sentinel_calculo", "Calcula el NDVI de una escena Sentinel-2")
    res = asyncio.run(local_tools._handle_validate_script(
        None, _sandbox(tmp_path), None, {"script": code, "script_id": "ndvi_sentinel_calculo", "save": True}
    ))
    payload = json.loads(res["content"][0]["text"])
    assert payload["similar_existing"][0]["script_id"] == "calcular_ndvi_sentinel"
    assert "run_generated_script" in payload["similar_hint"]


def test_graphify_del_perfil_indexa_los_scripts_generados(tmp_path, monkeypatch):
    """En producción el grafo rastrea generated_scripts (+ mcps y skills), nada más."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    from atlasgeo_ai.paths import ensure_user_environment, user_home

    ensure_user_environment()
    ignore = (user_home() / ".graphifyignore").read_text(encoding="utf-8")
    assert "!generated_scripts/" in ignore and "!skills/" in ignore and "!mcps/" in ignore
    assert ignore.splitlines().count("/*") == 1  # ignora todo lo demás del perfil


def test_plantilla_gee_se_marca_como_referencia_y_apunta_a_la_tool(env, tmp_path):
    (env / "gee").mkdir()
    (env / "gee" / "gee_sentinel2_nbr.js").write_text(
        _script("gee_sentinel2_nbr", "Plantilla GEE sentinel2 nbr"), encoding="utf-8"
    )
    (env / "executor" / "saludo.py").write_text(_script("saludo", "Imprime un saludo"), encoding="utf-8")
    res = asyncio.run(local_tools._handle_list_scripts({}))
    listing = json.loads(res["content"][0]["text"])
    gee = listing["gee"][0]
    assert gee["reference_only"] is True and "gee_composite" in gee["run_with"]
    assert "reference_only" not in listing["executor"][0]


def test_ejecutar_plantilla_gee_indica_la_tool_a_usar(env, tmp_path):
    (env / "gee").mkdir()
    (env / "gee" / "gee_sentinel2_nbr.js").write_text(
        _script("gee_sentinel2_nbr", "Plantilla GEE sentinel2 nbr"), encoding="utf-8"
    )
    res, _ = _run(_sandbox(tmp_path), {"script_id": "gee_sentinel2_nbr"})
    msg = res["content"][0]["text"]
    assert res["isError"] and "gee_composite" in msg and "gee_timeseries" in msg
