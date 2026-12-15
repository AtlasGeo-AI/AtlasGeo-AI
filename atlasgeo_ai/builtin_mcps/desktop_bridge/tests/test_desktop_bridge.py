"""Base comun de los puentes de escritorio: buzon (anuncio, latido, pedidos abandonados) y ciclo de la sesion."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from atlasgeo_ai.builtin_mcps.desktop_bridge import mailbox
from atlasgeo_ai.builtin_mcps.desktop_bridge import session as bridge_session
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
from atlasgeo_ai.core import procs


def _anunciar(d: Path, age: float = 0.0, **info) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / mailbox.ANNOUNCE).write_text(json.dumps(info), encoding="utf-8")
    hb = d / mailbox.HEARTBEAT
    hb.write_text("x", encoding="utf-8")
    t = time.time() - age
    os.utime(hb, (t, t))


def test_el_buzon_usa_los_mismos_nombres_que_el_runtime_de_metashape():
    """El runtime corre dentro de Metashape y no importa AtlasGeo: sus nombres deben coincidir a mano."""
    assert (mailbox.ANNOUNCE, mailbox.HEARTBEAT, mailbox.BOX, mailbox.CANCEL_SUFFIX) == (
        protocol.ANNOUNCE, protocol.HEARTBEAT, protocol.BOX, protocol.CANCEL_SUFFIX)


def test_estado_segun_el_latido(tmp_path):
    assert mailbox.read_state(tmp_path, 15.0, ()) == {"state": "none"}
    _anunciar(tmp_path, owner="atlasgeo", pid=7, extra="no")
    st = mailbox.read_state(tmp_path, 15.0, ("owner", "pid"))
    assert st["state"] == "alive" and st["owner"] == "atlasgeo" and st["pid"] == 7 and "extra" not in st
    _anunciar(tmp_path, age=60)
    assert mailbox.read_state(tmp_path, 15.0, ())["state"] == "stale"
    mailbox.clear_announce(tmp_path)
    assert mailbox.read_state(tmp_path, 15.0, ()) == {"state": "none"}


def test_sweep_solo_borra_resultados_de_pedidos_abandonados(tmp_path):
    (tmp_path / "req_a.cancel").write_text("", encoding="utf-8")
    (tmp_path / "req_a.out.json").write_text("{}", encoding="utf-8")
    (tmp_path / "req_b.cancel").write_text("", encoding="utf-8")     # aun corriendo: la marca se queda
    (tmp_path / "req_c.out.json").write_text("{}", encoding="utf-8")  # pedido vivo: su resultado se queda
    mailbox.sweep(tmp_path, ".out.json")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["req_b.cancel", "req_c.out.json"]


class _Programa(bridge_session.BridgeSession):
    program = "Programa"
    server = "programa"
    window_procs = busy_procs = ("programa.exe",)

    def __init__(self, d: Path) -> None:
        super().__init__()
        self.d = d
        self.lanzado = 0

    def bridge_dir(self) -> Path:
        return self.d

    def state(self):
        return mailbox.read_state(self.d, 15.0, ("pid",))

    def _occupied_error(self, st, others):
        return f"ocupado {st['state']}"

    def _launch(self):
        self.lanzado += 1


class _Proc:
    pid = 42

    def __init__(self) -> None:
        self.rc = None

    def poll(self):
        return self.rc


@pytest.fixture()
def sin_procesos(monkeypatch):
    abiertos: list[dict] = []
    monkeypatch.setattr(procs, "running", lambda names, exclude=None: [p for p in abiertos
                                                                     if p["pid"] not in (exclude or set())])
    return abiertos


@pytest.mark.skipif(os.name != "nt", reason="sin lista de procesos se confia en el latido")
def test_latido_de_una_ventana_cerrada_no_cuenta(tmp_path, sin_procesos):
    s = _Programa(tmp_path)
    _anunciar(tmp_path, pid=5)
    assert s.mode() == bridge_session.MODE_NONE
    assert s.ensure() is None and s.lanzado == 1 and s.state()["state"] == "none"   # anuncio viejo olvidado
    _anunciar(tmp_path, pid=5)
    sin_procesos.append({"name": "programa.exe", "pid": 5})
    assert s.mode() == bridge_session.MODE_CONNECTED and s.ensure() is None and s.lanzado == 1


def test_ventana_ajena_sin_puente_da_error_y_no_lanza(tmp_path, sin_procesos):
    sin_procesos.append({"name": "programa.exe", "pid": 9})
    s = _Programa(tmp_path)
    assert s.ensure() == "ocupado none" and s.lanzado == 0
    sin_procesos.clear()
    assert "No hay un Programa" in s.ensure(launch=False) and s.lanzado == 0


def test_pedido_con_la_ventana_propia_cerrada_la_da_por_cerrada(tmp_path, sin_procesos, monkeypatch):
    matados = []
    monkeypatch.setattr(procs, "kill_popen", lambda p: matados.append(p.pid))
    s = _Programa(tmp_path)
    s.proc = _Proc()  # type: ignore[assignment]
    assert s.mode() == bridge_session.MODE_LAUNCHED
    s.proc.rc = 1
    assert s.wait_reply(tmp_path / "req.out", 5.0) == bridge_session.REPLY_CLOSED
    assert s.proc is None and matados == []          # ya habia terminado: no hay nada que matar


def test_stop_mata_solo_la_ventana_propia(tmp_path, monkeypatch):
    matados = []
    monkeypatch.setattr(procs, "kill_popen", lambda p: matados.append(p.pid))
    s = _Programa(tmp_path)
    assert s.stop() is False
    s.proc = _Proc()  # type: ignore[assignment]
    _anunciar(tmp_path)
    assert s.stop() is True and matados == [42] and s.state() == {"state": "none"}


def test_ventana_propia_sin_latido_segun_el_programa(tmp_path):
    """ENVI no late mientras trabaja: su ventana cuenta igual. Metashape si late: sin latido no cuenta (auto -> headless)."""
    s = _Programa(tmp_path)
    s.proc = _Proc()  # type: ignore[assignment]
    assert s.mode() == bridge_session.MODE_LAUNCHED
    s.owned_needs_heartbeat = True
    assert s.mode() == bridge_session.MODE_NONE
    _anunciar(tmp_path)
    assert s.mode() == bridge_session.MODE_LAUNCHED
