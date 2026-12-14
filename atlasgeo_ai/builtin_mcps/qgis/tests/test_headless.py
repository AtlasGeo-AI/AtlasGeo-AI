"""QGIS sin ventana: cuando se usa (QGIS cerrado en modo auto, o siempre en modo headless), que no repite un
comando que ya llego a la ventana, que no intenta cargar salidas sin mapa, la busqueda del Python de QGIS y el
lanzamiento del proceso con su respuesta (con un "Python de QGIS" falso: no necesita QGIS)."""

from __future__ import annotations

import sys

import pytest
from qgis_testkit import Q, run


@pytest.fixture()
def sin_qgis(monkeypatch):
    """QGIS cerrado: la conexion con el plugin falla sin llegar a enviar nada."""
    async def no_conecta(command_type, params=None):
        raise Q.connection.QgisNotRunning("Could not connect to QGIS.")

    async def no_escucha():
        return False

    monkeypatch.setattr(Q.connection, "_send_live", no_conecta)
    monkeypatch.setattr(Q.connection, "plugin_listening", no_escucha)
    calls = []

    async def fake_headless(command, params, timeout):
        calls.append((command, params))
        return {"algorithm": "native:buffer", "output": {"OUTPUT": "D:/ws/outputs/b.gpkg"}, "mode": "headless"}

    monkeypatch.setattr(Q.headless, "run", fake_headless)
    return calls


def test_con_qgis_cerrado_procesa_sin_la_ventana(monkeypatch, sin_qgis):
    monkeypatch.delenv("QGIS_MCP_MODE", raising=False)
    out = run(Q.connection.send("run_processing", {"algorithm": "native:buffer", "parameter": {}}))
    assert out["mode"] == "headless" and sin_qgis == [("run_processing", {"algorithm": "native:buffer", "parameter": {}})]
    with pytest.raises(Q.connection.QgisNotRunning):           # lo que necesita el mapa no tiene modo sin ventana
        run(Q.connection.send("load_layer_from_path", {"path": "a.gpkg", "name": "a"}))


def test_modo_live_nunca_procesa_sin_ventana(monkeypatch, sin_qgis):
    monkeypatch.setenv("QGIS_MCP_MODE", "live")
    with pytest.raises(Q.connection.QgisNotRunning):
        run(Q.connection.send("run_processing", {}))
    assert sin_qgis == []


def test_modo_headless_no_intenta_la_ventana(monkeypatch, sin_qgis):
    monkeypatch.setenv("QGIS_MCP_MODE", "headless")

    async def ventana(*a, **k):
        raise AssertionError("no debia intentar la ventana")

    monkeypatch.setattr(Q.connection, "_send_live", ventana)
    assert run(Q.connection.send("search_geoprocessing_tools", {"search": "buffer"}))["mode"] == "headless"


def test_un_comando_que_ya_llego_a_la_ventana_no_se_repite_sin_ella(monkeypatch, sin_qgis):
    monkeypatch.delenv("QGIS_MCP_MODE", raising=False)

    async def corte(command_type, params=None):
        raise ConnectionResetError("se cerro QGIS a mitad del proceso")

    async def escuchaba():
        return True

    monkeypatch.setattr(Q.connection, "_send_live", corte)
    monkeypatch.setattr(Q.connection, "plugin_listening", escuchaba)
    with pytest.raises(ConnectionResetError):
        run(Q.connection.send("run_processing", {}))
    assert sin_qgis == []


def test_sin_ventana_no_carga_las_salidas_en_el_mapa(monkeypatch, sin_qgis, tmp_path):
    out = tmp_path / "b.gpkg"
    out.write_bytes(b"x")
    pedidos = []

    async def no_carga(cmd, params=None):
        pedidos.append(cmd)
        return {}

    monkeypatch.setattr(Q.connection, "send", no_carga)
    loaded = run(Q.processing_guards.load_outputs({"output": {"OUTPUT": str(out)}, "mode": "headless"}, "native:buffer"))
    assert loaded == [] and pedidos == []


def test_busca_python_qgis_en_la_instalacion(monkeypatch, tmp_path):
    (tmp_path / "bin").mkdir()
    bat = tmp_path / "bin" / "python-qgis.bat"
    bat.write_text("@echo off", encoding="utf-8")
    monkeypatch.delenv("QGIS_PYTHON", raising=False)
    monkeypatch.setattr(Q.headless.osgeo_install, "bin_dirs", lambda: [str(tmp_path / "otra"), str(tmp_path / "bin")])
    assert Q.headless.python_qgis() == str(bat)
    monkeypatch.setenv("QGIS_PYTHON", str(tmp_path / "no_existe.bat"))
    assert Q.headless.python_qgis() is None
    monkeypatch.setenv("QGIS_PYTHON", "")
    monkeypatch.setattr(Q.headless.osgeo_install, "bin_dirs", lambda: [])
    with pytest.raises(Q.headless.HeadlessUnavailable, match="QGIS_PYTHON"):
        run(Q.headless.run("run_processing", {}, 10))


def _worker_falso(tmp_path, monkeypatch, body):
    """Un 'Python de QGIS' que es este mismo Python con un worker que responde como headless_worker.py."""
    worker = tmp_path / "worker.py"
    worker.write_text("import json, sys\njob = json.loads(sys.stdin.read())\nprint('aviso de QGIS')\n" + body,
                      encoding="utf-8")
    monkeypatch.setenv("QGIS_PYTHON", sys.executable)
    monkeypatch.setattr(Q.headless, "_WORKER", worker)


def test_lanza_el_proceso_y_lee_su_respuesta(monkeypatch, tmp_path):
    _worker_falso(tmp_path, monkeypatch, "print('@@ATLASGEO_QGIS@@' + json.dumps({'status': 'success', "
                                          "'result': {'eco': job['command'], 'mode': 'headless'}}))")
    assert run(Q.headless.run("run_processing", {"a": 1}, 60)) == {"eco": "run_processing", "mode": "headless"}


def test_el_proceso_sin_ventana_recibe_la_carpeta_de_tools_atlasgeo(monkeypatch, tmp_path):
    _worker_falso(tmp_path, monkeypatch, "import os\nprint('@@ATLASGEO_QGIS@@' + json.dumps({'status': 'success', "
                                          "'result': {'tools': os.environ.get('ATLASGEO_QGIS_TOOLS_DIR')}}))")
    assert run(Q.headless.run("refresh_atlasgeo_tools", {}, 60)) == {"tools": str(Q.config.QGIS_TOOLS_PATH)}
    assert Q.headless.handles("refresh_atlasgeo_tools")


def test_errores_del_proceso_sin_ventana(monkeypatch, tmp_path):
    _worker_falso(tmp_path, monkeypatch, "print('@@ATLASGEO_QGIS@@' + json.dumps({'status': 'success', "
                                          "'result': {'error': 'capa invalida', 'traceback': 'linea 3'}}))")
    with pytest.raises(RuntimeError, match="capa invalida\nlinea 3"):
        run(Q.headless.run("execute_code", {"code": "x"}, 60))
    _worker_falso(tmp_path, monkeypatch, "print('sin respuesta')")
    with pytest.raises(RuntimeError, match="no devolvio respuesta"):
        run(Q.headless.run("run_processing", {}, 60))
    _worker_falso(tmp_path, monkeypatch, "import time\ntime.sleep(30)")
    with pytest.raises(TimeoutError):
        run(Q.headless.run("run_processing", {}, 1))


def test_raices_de_osgeo_desde_variables_y_disco(monkeypatch, tmp_path):
    from atlasgeo_ai.builtin_mcps import osgeo_install

    raiz = tmp_path / "OSGeo4W"
    (raiz / "apps" / "qgis").mkdir(parents=True)
    monkeypatch.setenv("QGIS_PREFIX_PATH", str(raiz / "apps" / "qgis"))
    monkeypatch.delenv("OSGEO4W_ROOT", raising=False)
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    assert osgeo_install.install_roots()[0] == raiz                  # de <raiz>/apps/qgis a la raiz
    assert str(raiz / "bin") in osgeo_install.bin_dirs()


def test_la_prueba_del_puerto_es_rapida_con_qgis_cerrado(monkeypatch):
    import socket
    import time

    with socket.socket() as libre:              # un puerto que nadie escucha
        libre.bind(("127.0.0.1", 0))
        port = libre.getsockname()[1]
    monkeypatch.setattr(Q.connection, "resolve_port", lambda: port)
    monkeypatch.setattr(Q.connection, "_qgis_connection", None)
    started = time.monotonic()
    assert run(Q.connection.plugin_listening()) is False
    assert time.monotonic() - started < Q.connection._PROBE_TIMEOUT_S + 0.5


def test_cancelar_la_llamada_mata_el_proceso_sin_ventana(monkeypatch, tmp_path):
    """Si el cliente cancela, python-qgis (y sus hijos GDAL/GRASS) no deben quedar vivos."""
    import asyncio

    pid_file = tmp_path / "pid.txt"
    _worker_falso(tmp_path, monkeypatch,
                  f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)")

    async def lanzar_y_cancelar():
        task = asyncio.create_task(Q.headless.run("run_processing", {}, 120))
        for _ in range(100):
            await asyncio.sleep(0.1)
            if pid_file.exists() and pid_file.read_text():
                break
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(lanzar_y_cancelar())
    import psutil

    pid = int(pid_file.read_text())
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def test_el_worker_encuentra_el_proveedor_del_plugin():
    """El worker corre con el Python de QGIS (sin AtlasGeo instalado) y ubica el proveedor de tools del plugin por
    ruta relativa a su archivo: si el paquete se mueve, sin esto QGIS sin ventana no carga la caja AtlasGeo-AI."""
    import importlib.util
    import os

    spec = importlib.util.spec_from_file_location("_qgis_headless_worker", Q.headless._WORKER)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    assert os.path.isfile(worker._PROVIDER_FILE)
