"""AtlasGeo Bridge dentro de la ventana de Metashape (se carga desde la carpeta de scripts al arrancar).

Un QTimer en el hilo de la GUI revisa el buzon y ejecuta los pedidos con `dispatch.run` sobre el documento
abierto (`Metashape.app.document`): lo que hace AtlasGeo se ve en tu ventana. Durante una operacion larga el
callback de progreso renueva el latido y procesa eventos, asi la ventana sigue respondiendo y se puede cancelar.
Menu "AtlasGeo": Conectar / Desconectar / Estado.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Optional

from . import RUNTIME_VERSION, protocol
from .jsonio import read_json, write_json

_TICK_MS = 300
_BRIDGE: Optional["Bridge"] = None   # referencia global: si se pierde, Qt destruye el timer


class Bridge:
    def __init__(self, M: Any, QtCore: Any, QtWidgets: Any) -> None:
        self.M = M
        self.QtWidgets = QtWidgets
        self.dir = protocol.default_bridge_dir()
        self.box = self.dir / protocol.BOX
        self.timer = QtCore.QTimer()
        self.timer.setInterval(_TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.busy = False
        self._last_beat = 0.0

    # ---- conexion -----------------------------------------------------------------------------------------
    def connect(self) -> None:
        self.box.mkdir(parents=True, exist_ok=True)
        write_json(self.dir / protocol.ANNOUNCE, {
            "bridge_version": RUNTIME_VERSION, "pid": os.getpid(), "started": time.time(),
            "owner": os.environ.get(protocol.ENV_OWNER) or protocol.OWNER_USER,
            "metashape_version": getattr(self.M.app, "version", None)})
        self.beat(force=True)
        self.timer.start()

    def disconnect(self) -> None:
        self.timer.stop()
        for name in (protocol.ANNOUNCE, protocol.HEARTBEAT):
            try:
                (self.dir / name).unlink()
            except OSError:
                pass

    def status(self) -> None:
        state = "conectado" if self.timer.isActive() else "desconectado"
        self.M.app.messageBox(f"AtlasGeo Bridge {RUNTIME_VERSION}: {state}\nBuzon: {self.dir}")

    def beat(self, force: bool = False) -> None:
        now = time.time()
        if force or now - self._last_beat >= protocol.HEARTBEAT_EVERY_S:
            self._last_beat = now
            try:
                (self.dir / protocol.HEARTBEAT).write_text(str(now), encoding="utf-8")
            except OSError:
                pass

    def pump(self) -> None:
        self.QtWidgets.QApplication.processEvents()

    # ---- pedidos ------------------------------------------------------------------------------------------
    def _next(self) -> Optional[Path]:
        reqs = sorted(self.box.glob("*" + protocol.REQ_SUFFIX),
                      key=lambda p: (not p.name.startswith(protocol.GUI_PREFIX), p.stat().st_mtime))
        return reqs[0] if reqs else None

    def tick(self) -> None:
        if self.busy:
            return
        self.beat()
        try:
            req_path = self._next()
        except OSError:
            return
        if req_path is None:
            return
        rid = req_path.name[: -len(protocol.REQ_SUFFIX)]
        run_path = self.box / (rid + protocol.RUN_SUFFIX)
        out_path = self.box / (rid + protocol.OUT_SUFFIX)
        cancel = self.box / (rid + protocol.CANCEL_SUFFIX)
        try:
            os.replace(req_path, run_path)   # tomado: AtlasGeo ya no lo reenvia ni lo cuenta como pendiente
        except OSError:
            return
        if cancel.exists():
            cancel.unlink()
            run_path.unlink()
            return
        self.busy = True
        try:
            req = read_json(run_path)
            if not isinstance(req, dict):
                res = {"ok": False, "error": "pedido ilegible"}
            else:
                from .dispatch import run
                res = run(self.M, self.M.app.document, req, live=True, heartbeat=self.beat, pump=self.pump)
            write_json(out_path, res)
        except Exception as exc:  # noqa: BLE001 - el puente nunca se cae por un pedido
            write_json(out_path, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        finally:
            self.busy = False
            try:
                run_path.unlink()
            except OSError:
                pass
            if cancel.exists():          # AtlasGeo dejo de esperar: nadie leera la respuesta
                for f in (cancel, out_path):
                    try:
                        f.unlink()
                    except OSError:
                        pass
            self.beat(force=True)


def start() -> Optional[Bridge]:
    """Arranca el puente en la ventana de Metashape (no en los procesos headless de AtlasGeo)."""
    global _BRIDGE
    if os.environ.get(protocol.ENV_HEADLESS) == "1" or _BRIDGE is not None:
        return _BRIDGE
    import Metashape as M
    from PySide2 import QtCore, QtWidgets

    _BRIDGE = Bridge(M, QtCore, QtWidgets)
    M.app.addMenuItem("AtlasGeo/Conectar", _BRIDGE.connect)
    M.app.addMenuItem("AtlasGeo/Desconectar", _BRIDGE.disconnect)
    M.app.addMenuItem("AtlasGeo/Estado", _BRIDGE.status)
    _BRIDGE.connect()
    return _BRIDGE
