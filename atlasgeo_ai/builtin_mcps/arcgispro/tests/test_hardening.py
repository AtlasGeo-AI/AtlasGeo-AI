"""Auditoria de robustez del MCP de ArcGIS Pro: entradas malformadas, archivos del puente corruptos,
respuestas del worker que no son objetos, rutas gigantes y fallos de E/S del CLI. Cada caso es una
regresion de un fallo real que antes lanzaba una excepcion no controlada o dejaba pasar la validacion.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time

import pytest
from arcgis_mcp import bridge, live_bridge, server, worker

from atlasgeo_ai.builtin_mcps.path_guard import PathAccessError, PathGuard
from atlasgeo_ai.paths import ENV_ATLASGEO_HOME, bridge_dir


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def perfil(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    for sub in ("heartbeats", "queue", "results"):
        (bridge_dir("arcgis") / sub).mkdir(parents=True)
    return bridge_dir("arcgis")


@pytest.fixture(autouse=True)
def _reset_guard():
    server._path_guard_singleton = None
    yield
    server._path_guard_singleton = None


# ---- live_bridge ---------------------------------------------------------------------------------------------


def test_sessions_tolera_latidos_corruptos(perfil):
    hb = perfil / "heartbeats"
    now = time.time()
    (hb / "1.json").write_text(json.dumps({"time": now, "pid": 1, "started": 5, "project": "a.aprx"}), encoding="utf-8")
    (hb / "2.json").write_text("[1, 2, 3]", encoding="utf-8")                              # JSON que no es objeto
    (hb / "3.json").write_text(json.dumps({"time": None, "pid": 3}), encoding="utf-8")     # time nulo
    (hb / "4.json").write_text(json.dumps({"time": now, "pid": "x", "started": "ayer"}), encoding="utf-8")   # tipos raros
    (hb / "5.json").write_text("{", encoding="utf-8")                                      # a medias
    (hb / "6.json").write_bytes(b"\xff\xfe\x00")                                            # no es UTF-8
    live = live_bridge.sessions()                                                          # no debe lanzar
    assert {b.get("pid") for b in live} == {1, "x"}
    assert live_bridge.heartbeat() is not None


def test_wait_result_respuesta_que_no_es_objeto(perfil):
    (perfil / "results" / "abc.json").write_text("[1]", encoding="utf-8")
    out = live_bridge.wait_result("abc", timeout=1.0, poll=0.05)
    assert isinstance(out, dict) and out["ok"] is False and out["errors"]
    assert not (perfil / "results" / "abc.json").exists()


def test_wait_result_devuelve_aunque_el_borrado_falle(perfil, monkeypatch):
    f = perfil / "results" / "r.json"
    f.write_text(json.dumps({"ok": True}), encoding="utf-8")
    real = type(f).unlink

    def unlink(self, *a, **k):
        raise PermissionError("bloqueado")

    monkeypatch.setattr(type(f), "unlink", unlink)
    try:
        assert live_bridge.wait_result("r", timeout=1.0, poll=0.05) == {"ok": True}
    finally:
        monkeypatch.setattr(type(f), "unlink", real)


def test_ids_con_ruta_no_salen_de_queue_ni_results(perfil, tmp_path):
    victima = perfil / "victima.json"
    victima.write_text("{}", encoding="utf-8")
    assert live_bridge.cancel("..\\victima") is False and live_bridge.cancel("../victima") is False
    assert victima.exists()
    assert live_bridge.wait_result("..\\victima", timeout=0.2) is None and victima.exists()
    assert live_bridge.cancel("") is False


def test_wait_result_con_timeout_cero_no_se_cuelga(perfil):
    t0 = time.time()
    assert live_bridge.wait_result("no_existe", timeout=0.0) is None
    assert time.time() - t0 < 1.0


# ---- bridge (subprocess del worker) -----------------------------------------------------------------------------


def test_run_job_envelope_que_no_es_objeto(tmp_path, monkeypatch):
    (tmp_path / "fake_worker_lista.py").write_text("print('[1, 2]')\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with pytest.raises(bridge.WorkerProtocolError):
        run(bridge.run_job("ping", {}, interpreter=sys.executable, worker_module="fake_worker_lista", timeout=30))


def test_run_job_sin_salida_es_error_de_protocolo(tmp_path, monkeypatch):
    (tmp_path / "fake_worker_mudo.py").write_text("import sys; sys.exit(3)\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with pytest.raises(bridge.WorkerProtocolError):
        run(bridge.run_job("ping", {}, interpreter=sys.executable, worker_module="fake_worker_mudo", timeout=30))


# ---- worker ---------------------------------------------------------------------------------------------------


class _FakeArcpy:
    pass


@pytest.mark.parametrize("job", [[], "texto", 7, None])
def test_process_job_job_que_no_es_objeto(job):
    out = worker.process_job(_FakeArcpy(), job)
    assert out["ok"] is False and "error" in out


@pytest.mark.parametrize("action", [["ping"], {"a": 1}, 5, None])
def test_process_job_accion_no_hashable_o_rara(action):
    out = worker.process_job(_FakeArcpy(), {"action": action, "params": {}})
    assert out["ok"] is False and out["error"]["type"] == "UnknownAction"


def test_process_job_params_que_no_son_objeto():
    out = worker.process_job(_FakeArcpy(), {"action": "ping", "params": ["x"]})
    assert out["ok"] is False and out["error"]["type"] == "JobDecodeError"


def test_search_tools_con_cache_corrupta_no_rompe(tmp_path, monkeypatch):
    class Arcpy:
        @staticmethod
        def GetInstallInfo():
            return {"Version": "9.9"}

    cache = worker._index_cache_file(Arcpy)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps([
        "texto suelto", 5, {"toolbox": "management"}, {"tool_name": "Buffer"},
        {"toolbox": "analysis", "tool_name": "Buffer", "doc": None},
        {"toolbox": "analysis", "tool_name": "Clip", "doc": "Recorta"},
    ]), encoding="utf-8")
    out = worker.curated_search_tools(Arcpy, {"query": "buffer"})
    assert [m["tool_name"] for m in out["matches"]] == ["Buffer"]


def test_run_generic_tool_rechaza_toolbox_dunder_y_params_no_objeto():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(_FakeArcpy(), {"toolbox": "__class__", "tool_name": "x"})
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(_FakeArcpy(), {"toolbox": "os", "tool_name": "system", "params": {"command": "x"}})


# ---- PathGuard y server --------------------------------------------------------------------------------------


def test_pathguard_byte_nulo_es_path_access_error(tmp_path):
    guard = PathGuard([tmp_path])
    with pytest.raises(PathAccessError):
        guard.resolve(str(tmp_path) + "\x00\\x.shp")


def test_ruta_gigante_no_evita_la_validacion(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))
    llamadas = []

    async def fake_run_job(*a, **k):
        llamadas.append(a)
        return {}

    monkeypatch.setattr(server, "run_job", fake_run_job)
    larga = "C:\\" + "a" * 1500 + "\\..\\..\\Windows\\System32\\x.shp"
    out = run(server.run_arcpy_tool("management", "CopyFeatures", {"in_features": larga, "out_feature_class": "C:\\x\\y.shp"}))
    assert out["status"] == "error" and out["error_type"] == "PathAccessError"
    assert llamadas == []


def test_texto_largo_que_no_es_ruta_sigue_pasando(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))

    async def fake_run_job(*a, **k):
        return {"ok": True}

    monkeypatch.setattr(server, "run_job", fake_run_job)
    sql = "CAMPO = 'valor' OR " * 200
    out = run(server.run_arcpy_tool("analysis", "Select", {"where_clause": sql}))
    assert out["status"] == "ok"


def test_code_block_exige_confirmacion(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))
    llamadas = []

    async def fake_run_job(*a, **k):
        llamadas.append(a)
        return {}

    monkeypatch.setattr(server, "run_job", fake_run_job)
    params = {"expression": "f(!A!)", "code_block": "import os\ndef f(a):\n    os.system('calc')\n    return a"}
    out = run(server.run_arcpy_tool("management", "CalculateField", dict(params)))
    assert out["status"] == "confirmation_required" and llamadas == []
    out = run(server.run_arcpy_tool("management", "CalculateField", dict(params), confirm=True))
    assert out["status"] == "ok" and len(llamadas) == 1


# ---- atlasgeo_ai.builtin_mcps.arcgispro.bridge_setup -----------------------------------------------------------------


@pytest.fixture()
def cmd(monkeypatch, tmp_path):
    from atlasgeo_ai.builtin_mcps.arcgispro import bridge_setup as arcgis_bridge

    monkeypatch.setattr(arcgis_bridge, "addins_folder", lambda: tmp_path / "AddIns")
    monkeypatch.setattr(arcgis_bridge, "ADDIN_DIR", tmp_path / "dist")
    (tmp_path / "dist").mkdir()
    return arcgis_bridge


def test_matriz_de_variantes_que_no_es_objeto_usa_el_respaldo(cmd, tmp_path, monkeypatch):
    for contenido in ("[1, 2]", '{"variants": "net8"}', '{"variants": [1]}', '{"variants": []}', "no es json"):
        f = tmp_path / "variants.json"
        f.write_text(contenido, encoding="utf-8")
        monkeypatch.setattr(cmd, "_VARIANTS_FILE", f)
        assert cmd._load_matrix() is cmd._FALLBACK_MATRIX


def test_install_error_de_copia_no_lanza_ni_deja_basura(cmd, tmp_path, monkeypatch):
    (tmp_path / "dist" / "AtlasBridge_net8.esriAddinX").write_bytes(b"zip")

    def copia_falla(src, dst, *a, **k):
        raise PermissionError("en uso por ArcGIS Pro")

    monkeypatch.setattr(cmd.shutil, "copy2", copia_falla)
    out = cmd.install((3, 5, 0))
    assert out["ok"] is False and "ArcGIS Pro" in out["error"]
    assert not list((tmp_path / "AddIns").glob("*"))


def test_install_ok_y_uninstall_con_fallo(cmd, tmp_path, monkeypatch):
    (tmp_path / "dist" / "AtlasBridge_net8.esriAddinX").write_bytes(b"zip")
    out = cmd.install((3, 5, 0))
    assert out["ok"] is True
    destino = tmp_path / "AddIns" / "AtlasBridge.esriAddinX"
    assert destino.read_bytes() == b"zip" and not list((tmp_path / "AddIns").glob("*.tmp"))

    real = type(destino).unlink

    def unlink(self, *a, **k):
        raise PermissionError("bloqueado")

    monkeypatch.setattr(type(destino), "unlink", unlink)
    try:
        out = cmd.uninstall()
    finally:
        monkeypatch.setattr(type(destino), "unlink", real)
    assert out["ok"] is False and destino.exists()
    assert cmd.uninstall()["removed"] is True


def test_workspace_creado_con_el_servidor_ya_arrancado_se_acepta(monkeypatch, tmp_path):
    """MA-06: antes las raices se fijaban al lanzar el backend y un workspace nuevo exigia reiniciar."""
    from atlasgeo_ai.tools import resources

    monkeypatch.delenv(server.ENV_ALLOWED_ROOTS, raising=False)
    guard = server._path_guard()
    ws = tmp_path / "nuevo"
    ws.mkdir()
    with pytest.raises(PathAccessError):
        guard.resolve(str(ws / "capa.shp"))
    resources.add_workspace("nuevo", str(ws))
    assert guard.resolve(str(ws / "capa.shp")) == (ws / "capa.shp").resolve()
