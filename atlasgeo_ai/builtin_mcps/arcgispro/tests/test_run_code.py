"""run_arcpy_code: el mismo ejecutor (code_runner) en los dos modos -- sin ventana (worker) y en vivo (la caja
AtlasGeoCode.pyt que el add-in corre dentro de ArcGIS Pro) --, la revision del codigo antes de enviarlo y la
respuesta comun. Usa un arcpy falso: no necesita ArcGIS Pro."""

from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

from arcgis_mcp import code_runner, live_bridge, server, worker

from atlasgeo_ai.paths import bridge_dir

REASON = "set_layer_symbology no cubre renombrar capas en lote"


class _Map:
    def __init__(self, name, layers):
        self.name, self._layers = name, layers

    def listLayers(self):
        return self._layers


class _Project:
    def __init__(self, path="CURRENT", maps=None, active=None):
        self.path, self._maps, self.activeMap = path, maps or [], active

    def listMaps(self):
        return self._maps


def _fake_arcpy(project=None):
    mp = types.SimpleNamespace(ArcGISProject=lambda path: project or _Project(path))
    return types.SimpleNamespace(mp=mp, AddError=lambda msg: None)


def test_code_runner_captura_la_salida_el_resultado_y_el_proyecto():
    layers = [types.SimpleNamespace(name="rios"), types.SimpleNamespace(name="vias")]
    project = _Project(maps=[_Map("Mapa", layers)])
    out = code_runner.run("print('hola', ARGS['n'])\n_result = [l.name for l in MAP.listLayers()]",
                          {"n": 3}, _fake_arcpy(), project=project)
    assert out == {"ok": True, "output": "hola 3\n", "result": ["rios", "vias"]}     # sin mapa activo: el primero
    sin_proyecto = code_runner.run("_result = 'PROJECT' in globals()", {}, _fake_arcpy())
    assert sin_proyecto["result"] is False


def test_code_runner_devuelve_el_error_sin_cerrar_el_proceso():
    out = code_runner.run("print('antes')\nraise ValueError('sin capas')", {}, _fake_arcpy())
    assert out["ok"] is False and out["error"] == "ValueError: sin capas" and out["output"] == "antes\n"
    assert "Traceback" in out["traceback"]
    assert code_runner.run("import sys\nsys.exit(3)", {}, _fake_arcpy())["error"].startswith("SystemExit")
    raro = code_runner.run("_result = object()", {}, _fake_arcpy())
    assert raro["ok"] and isinstance(raro["result"], str)                  # lo que no es JSON vuelve como texto


def test_worker_run_code_con_y_sin_proyecto():
    job = {"action": "run_code", "params": {"code": "_result = PROJECT.path", "project": "D:/p/mapa.aprx"}}
    assert worker.process_job(_fake_arcpy(), job) == {"ok": True, "result": {"ok": True, "output": "", "result": "D:/p/mapa.aprx"}}
    falla = worker.process_job(_fake_arcpy(), {"action": "run_code", "params": {"code": "1/0"}})
    assert falla["ok"] is True and falla["result"]["ok"] is False and "ZeroDivisionError" in falla["result"]["error"]
    vacio = worker.process_job(_fake_arcpy(), {"action": "run_code", "params": {"code": " "}})
    assert vacio["ok"] is False and "necesita 'code'" in vacio["error"]["message"]


def _run(**kwargs):
    return asyncio.run(server.run_arcpy_code(**kwargs))


def test_rechaza_sin_motivo_y_codigo_peligroso(monkeypatch):
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: None)
    assert _run(code="print(1)")["status"] == "rejected"
    malo = _run(code="import os\nos.system('dir')", reason=REASON)
    assert malo["status"] == "rejected" and "revision de seguridad" in malo["message"]


def test_sin_pro_abierto_corre_sin_ventana(monkeypatch):
    calls = []

    async def fake_worker(action, params, timeout):
        calls.append((action, params))
        return {"status": "ok", "result": {"ok": True, "output": "listo\n", "result": 7}}

    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: None)
    monkeypatch.setattr(server, "_call_worker", fake_worker)
    out = _run(code="print('listo')", reason=REASON, args={"a": 1})
    assert out == {"status": "ok", "mode": "headless", "output": "listo\n", "result": 7}
    assert calls == [("run_code", {"code": "print('listo')", "args": {"a": 1}})]


def test_en_vivo_ejecuta_la_caja_dentro_de_pro_y_lee_su_resultado(monkeypatch, tmp_path):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: {"pid": 42, "bridge_version": "1.8.0"})
    sent = {}

    async def fake_live(action, payload, session_pid, timeout):       # lo que haria el add-in con la caja .pyt
        sent.update(action=action, pid=session_pid, **payload)
        request = json.loads(Path(payload["request_file"]).read_text(encoding="utf-8"))
        code = Path(request["code_file"]).read_text(encoding="utf-8")
        raw = code_runner.run(code, request["args"], _fake_arcpy(), project=_Project("D:/p/abierto.aprx"))
        Path(request["result_file"]).write_text(json.dumps(raw), encoding="utf-8")
        return {"status": "ok", "result": {"ok": True, "project": "D:/p/abierto.aprx"}}

    monkeypatch.setattr(server, "_run_live_action", fake_live)
    out = _run(code="_result = (PROJECT.path, ARGS['k'])", reason=REASON, args={"k": "v"})
    assert out == {"status": "ok", "mode": "live", "project": "D:/p/abierto.aprx", "result": ["D:/p/abierto.aprx", "v"]}
    assert sent["action"] == "run_code" and sent["pid"] == 42 and sent["toolbox"].endswith("AtlasGeoCode.pyt")
    assert not list((bridge_dir("arcgis") / "code").iterdir())              # no deja archivos temporales


def test_en_vivo_informa_el_error_del_codigo_y_el_puente_viejo(monkeypatch, tmp_path):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: {"pid": 1, "bridge_version": "1.7.0"})
    viejo = _run(code="print(1)", reason=REASON, mode="live")
    assert viejo["status"] == "error" and viejo["error_type"] == "BridgeOutdated"
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: {"pid": 1, "bridge_version": "1.8.0"})

    async def fake_live(action, payload, session_pid, timeout):
        request = json.loads(Path(payload["request_file"]).read_text(encoding="utf-8"))
        raw = code_runner.run("raise RuntimeError('capa bloqueada')", {}, _fake_arcpy())
        Path(request["result_file"]).write_text(json.dumps(raw), encoding="utf-8")
        return {"status": "error", "message": "El codigo fallo en ArcGIS Pro", "result": {}}

    monkeypatch.setattr(server, "_run_live_action", fake_live)
    out = _run(code="print(1)", reason=REASON)
    assert out["status"] == "error" and out["mode"] == "live" and "capa bloqueada" in out["message"]
    assert "Traceback" in out["traceback"]


def test_modo_vivo_sin_pro_abierto(monkeypatch):
    monkeypatch.setattr(live_bridge, "heartbeat", lambda pid=None: None)
    out = _run(code="print(1)", reason=REASON, mode="live")
    assert out["status"] == "error" and out["error_type"] == "BridgeNotActive"


def test_la_caja_pyt_ejecuta_sobre_el_proyecto_abierto(monkeypatch, tmp_path):
    errors = []
    fake = _fake_arcpy(_Project("CURRENT", maps=[_Map("Mapa", [])]))
    fake.AddError = errors.append
    fake.Parameter = lambda **kw: types.SimpleNamespace(**kw)
    monkeypatch.setitem(sys.modules, "arcpy", fake)
    path = Path(server._CODE_TOOLBOX)
    loader = importlib.machinery.SourceFileLoader("atlasgeo_code_pyt", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    assert module.Toolbox().tools == [module.RunCode]
    for code, ok in (("_result = PROJECT.path", True), ("raise KeyError('x')", False)):
        (tmp_path / "c.py").write_text(code, encoding="utf-8")
        request = tmp_path / "r.json"
        request.write_text(json.dumps({"code_file": str(tmp_path / "c.py"), "args": {},
                                       "result_file": str(tmp_path / "out.json")}), encoding="utf-8")
        module.RunCode().execute([types.SimpleNamespace(valueAsText=str(request))], None)
        raw = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
        assert raw["ok"] is ok and (raw.get("result") == "CURRENT" if ok else "KeyError" in raw["error"])
    assert len(errors) == 1                                                   # solo el que fallo marca la herramienta


@pytest.mark.parametrize("version, outdated", [("1.8.0", False), ("1.7.9", True), (None, True)])
def test_version_minima_del_puente(version, outdated):
    assert live_bridge.is_outdated(version, server.RUN_CODE_MIN_BRIDGE) is outdated
