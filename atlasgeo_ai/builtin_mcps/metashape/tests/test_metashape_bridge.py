# ==============================================================================
# SCRIPT_ID: metashape_bridge_tests
# DESCRIPTION: Puente en vivo con Metashape (AtlasGeo Bridge) sin Metashape real: instalacion en la carpeta de
#   scripts, bucle del buzon con un Qt simulado, cancelacion de pedidos, eleccion de destino y catalogo de la API.
# INPUTS: {}
# OUTPUTS: {"asserts": "session/bridge.py, session/manager.py, atlasgeo_metashape/bridge_main.py, core/catalog.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import threading
import time
import types

import pytest

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import bridge_main, protocol
from atlasgeo_ai.builtin_mcps.metashape.core import catalog
from atlasgeo_ai.builtin_mcps.metashape.ops import api
from atlasgeo_ai.builtin_mcps.metashape.session import bridge, manager


class _Timer:
    def __init__(self):
        self.active = False
        self.timeout = types.SimpleNamespace(connect=lambda fn: None)

    def setInterval(self, ms):
        pass

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def isActive(self):
        return self.active


QT_CORE = types.SimpleNamespace(QTimer=_Timer)
QT_WIDGETS = types.SimpleNamespace(QApplication=types.SimpleNamespace(processEvents=lambda: None))


@pytest.fixture()
def ventana(perfil, fake_metashape, monkeypatch):
    """Un 'Metashape abierto' con el puente conectado (proceso simulado = este)."""
    monkeypatch.setattr(manager, "running", lambda names, exclude=None: [{"name": "metashape.exe",
                                                                          "pid": os.getpid()}])
    b = bridge_main.Bridge(fake_metashape, QT_CORE, QT_WIDGETS)
    b.connect()
    yield b
    b.disconnect()


def test_instalar_estado_y_desinstalar(tmp_path):
    scripts = tmp_path / "scripts"
    assert bridge.status(scripts)["bridge_installed"] is False
    res = bridge.install(scripts)
    assert res["ok"] and (scripts / "atlasgeo_bridge.py").is_file()
    assert (scripts / "atlasgeo_metashape" / "bridge_main.py").is_file()
    loader = (scripts / "atlasgeo_bridge.py").read_text(encoding="utf-8")
    assert str(scripts) in loader and "bridge_main.start()" in loader
    st = bridge.status(scripts)
    assert st["bridge_installed"] and st["bridge_current"]
    (scripts / "atlasgeo_metashape" / "dispatch.py").write_text("# viejo", encoding="utf-8")
    assert bridge.status(scripts)["bridge_current"] is False
    assert bridge.uninstall(scripts)["removed"] is True
    assert not (scripts / "atlasgeo_bridge.py").exists() and bridge.uninstall(scripts)["removed"] is False


def test_el_puente_no_arranca_en_procesos_headless(monkeypatch):
    monkeypatch.setenv(protocol.ENV_HEADLESS, "1")
    monkeypatch.setattr(bridge_main, "_BRIDGE", None)
    assert bridge_main.start() is None


def test_anuncio_y_latido(ventana):
    st = bridge.state()
    assert st["state"] == "alive" and st["pid"] == os.getpid() and st["bridge_version"] == bridge.BRIDGE_VERSION
    assert manager.SESSION.mode() == manager.MODE_CONNECTED
    assert manager.resolve_target("auto") == ("live", None)
    ventana.disconnect()
    assert bridge.state()["state"] == "none" and manager.resolve_target("auto") == ("headless", None)


def test_pedido_en_vivo_ida_y_vuelta(ventana, fake_metashape):
    fake_metashape.app.document.addChunk().label = "Mi vuelo"
    res: dict = {}
    t = threading.Thread(target=lambda: res.update(manager.call("project_info", target="live", timeout=20)))
    t.start()
    end = time.time() + 15
    while t.is_alive() and time.time() < end:
        ventana.tick()
        time.sleep(0.05)
    t.join(timeout=5)
    assert res.get("target") == "live" and res["chunks"][0]["label"] == "Mi vuelo", res
    assert not list(bridge.box_dir().iterdir())          # buzon limpio


def test_jobs_en_tu_ventana_van_junto_al_psx_abierto(ventana, fake_metashape, tmp_path):
    from atlasgeo_ai.builtin_mcps.metashape.ops.common import job_root
    from atlasgeo_ai.paths import metashape_runtime_dir

    doc = fake_metashape.app.document
    doc.addChunk()
    psx = tmp_path / "obra" / "vuelo.psx"
    psx.parent.mkdir()
    doc.save(str(psx))
    res: dict = {}
    t = threading.Thread(target=lambda: res.update(root=job_root(None, "live")))
    t.start()
    end = time.time() + 15
    while t.is_alive() and time.time() < end:
        ventana.tick()
        time.sleep(0.05)
    t.join(timeout=5)
    assert res["root"] == psx.parent.resolve()
    assert job_root(str(psx), "headless") == psx.parent.resolve()
    assert job_root(None, "headless") == metashape_runtime_dir()


def test_pedido_cancelado_antes_de_empezar_se_descarta(ventana):
    base = manager.SESSION.submit(manager.payload("check"))
    (base.with_name(base.name + protocol.CANCEL_SUFFIX)).write_text("", encoding="utf-8")
    ventana.tick()
    assert not list(bridge.box_dir().iterdir())


def test_los_pedidos_de_vista_van_primero(ventana):
    manager.SESSION.submit(manager.payload("check"))
    time.sleep(0.02)
    gui = manager.SESSION.submit(manager.payload("check"), gui=True)
    ventana.tick()
    assert gui.with_name(gui.name + protocol.OUT_SUFFIX).is_file()


def test_ventana_sin_puente_da_instrucciones(perfil, monkeypatch):
    monkeypatch.setattr(manager, "running", lambda names, exclude=None: [{"name": "metashape.exe", "pid": 999}])
    err = manager.SESSION.ensure(launch=True)
    assert "sin AtlasGeo Bridge" in err and "headless" in err


def test_catalogo_de_la_api_se_genera_y_busca(perfil):
    catalog._CACHE.clear()
    res = api.search_impl("build dem", 5, None)
    assert res["count"] >= 1 and any(r["name"] == "Chunk.buildDem" for r in res["results"]), res
    assert catalog.catalog_path().is_file()
    det = api.details_impl("Metashape.Chunk")
    assert det["kind"] == "class" and "buildOrthomosaic" in det["members"]
    assert "similar" in api.details_impl("Chunk.noExiste")
    assert "kind" in api.search_impl("x", 5, "raro")["error"]


def test_submit_barre_respuestas_de_pedidos_abandonados(tmp_path):
    """Un pedido abandonado por timeout deja .cancel; si el puente lo termino despues, su .out no queda para siempre."""
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
    from atlasgeo_ai.builtin_mcps.metashape.session.manager import Session

    (tmp_path / ("req_viejo" + protocol.CANCEL_SUFFIX)).write_text("")
    (tmp_path / ("req_viejo" + protocol.OUT_SUFFIX)).write_text("{}")
    (tmp_path / ("req_vivo" + protocol.CANCEL_SUFFIX)).write_text("")     # aun sin respuesta: se conserva la marca
    Session._sweep(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["req_vivo" + protocol.CANCEL_SUFFIX]
