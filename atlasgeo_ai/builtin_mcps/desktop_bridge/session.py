"""Sesion con la ventana de un programa de escritorio a traves de su puente (buzon de archivos).

Una sola sesion por programa, compartida por todas las tools:
1. **conectado**: la ventana del usuario con el puente da latido -> se usa. AtlasGeo nunca la cierra ni la mata.
2. **lanzado**: no hay ninguna abierta -> AtlasGeo abre el programa (con el puente) y solo esa la puede cerrar.
3. Hay una abierta sin puente -> error claro (licencia de una sesion): conectar el puente o cerrarla.

Cada programa es una subclase que da sus nombres de proceso, su buzon, como se instala el puente y como se abre.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.desktop_bridge import mailbox
from atlasgeo_ai.core import procs
from atlasgeo_ai.tools.process_control import register_pid

log = logging.getLogger(__name__)

MODE_CONNECTED = "conectado"   # la ventana del usuario con el puente
MODE_LAUNCHED = "lanzado"      # la ventana que abrio AtlasGeo
MODE_NONE = "ninguno"

REPLY_OK = "ok"
REPLY_CLOSED = "closed"
REPLY_TIMEOUT = "timeout"

STARTUP_POLL_S = 0.5
REQUEST_POLL_S = 0.2
CLOSED_CHECK_S = 10.0          # cada cuanto se mira si la ventana del usuario sigue abierta durante un pedido largo


class BridgeSession:
    """Base de la sesion de un programa. Las subclases definen los atributos de clase y `state`, `bridge_dir`,
    `_occupied_error` y `_launch`."""

    program = ""                          # nombre para los mensajes ("ENVI")
    server = ""                           # carpeta del servidor MCP (registro de PID, `atlasgeo <server> status`)
    window_procs: tuple[str, ...] = ()    # procesos que son una ventana del programa (ocupan la licencia)
    busy_procs: tuple[str, ...] = ()      # procesos que siguen vivos mientras la ventana atiende un pedido
    out_suffix = mailbox.OUT_SUFFIX
    # La ventana propia solo cuenta como sesion si da latido. False donde el programa no late mientras trabaja
    # (ENVI: IDL tiene un solo hilo); True donde late siempre (Metashape): sin latido, `auto` va a headless.
    owned_needs_heartbeat = False

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None   # ventana que abrio AtlasGeo (None si se usa la del usuario)
        self.notice: str | None = None              # aviso para el usuario (p. ej. se instalo el puente)

    # ---- lo que da cada programa ----------------------------------------------------------------------------
    def bridge_dir(self) -> Path:
        raise NotImplementedError

    def state(self) -> dict[str, Any]:
        raise NotImplementedError

    def _occupied_error(self, st: dict[str, Any], others: list[dict[str, Any]]) -> str:
        """Mensaje cuando hay una ventana abierta que no atiende (sin puente, o con el puente ocupado)."""
        raise NotImplementedError

    def _launch(self, *args: Any) -> str | None:
        raise NotImplementedError

    def helper_pids(self) -> set[int]:
        """PID de procesos de AtlasGeo con el mismo nombre que no son una ventana (p. ej. un headless)."""
        return set()

    # ---- estado ---------------------------------------------------------------------------------------------
    def box_dir(self) -> Path:
        return self.bridge_dir() / mailbox.BOX

    def clear_announce(self) -> None:
        mailbox.clear_announce(self.bridge_dir())

    def owned_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def own_pids(self) -> set[int]:
        """Procesos de AtlasGeo, para no contarlos como "otra ventana abierta"."""
        own = self.helper_pids()
        if self.owned_alive():
            own.add(self.proc.pid)
        return own

    def _announcer_alive(self, st: dict[str, Any]) -> bool:
        """El latido es de una ventana que sigue abierta, no de una recien cerrada o matada."""
        if os.name != "nt":   # sin lista de procesos: se confia en el latido
            return True
        found = procs.running(self.busy_procs, exclude=self.helper_pids())
        pid = st.get("pid")
        return any(p["pid"] == pid for p in found) if isinstance(pid, int) else bool(found)

    def mode(self) -> str:
        if self.owned_alive() and not self.owned_needs_heartbeat:
            return MODE_LAUNCHED
        st = self.state()
        if self.owned_alive():
            return MODE_LAUNCHED if st["state"] == "alive" else MODE_NONE
        return MODE_CONNECTED if st["state"] == "alive" and self._announcer_alive(st) else MODE_NONE

    def alive(self) -> bool:
        return self.mode() != MODE_NONE

    # ---- abrir ----------------------------------------------------------------------------------------------
    def ensure(self, *launch_args: Any, launch: bool = True) -> str | None:
        """Deja una sesion lista (la ventana del usuario o una nueva). Devuelve un mensaje de error o None."""
        st = self.state()
        if self.owned_alive():
            if st["state"] == "alive":
                return None
            log.warning("el %s de AtlasGeo no da latido; se reinicia", self.program)
            self.stop()
        elif st["state"] == "alive":
            if self._announcer_alive(st):
                return None
            self.clear_announce()   # latido reciente de una ventana que ya se cerro: el anuncio no vale
            st = {"state": "none"}
        others = procs.running(self.window_procs, exclude=self.own_pids())
        if others:
            return self._occupied_error(st, others)
        if not launch:
            return f"No hay un {self.program} con AtlasGeo Bridge abierto."
        return self._launch(*launch_args)

    def _spawn(self, cmd: list[str], env: dict[str, str], startup_timeout: float, **popen_kw: Any) -> str | None:
        """Abre el programa y espera a que su puente anuncie la sesion. Devuelve un mensaje de error o None."""
        self.box_dir().mkdir(parents=True, exist_ok=True)
        self.clear_announce()
        log.info("abriendo %s (sesion de AtlasGeo)", self.program)
        self.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, **popen_kw)
        try:  # 'Matar programa' de la WebUI solo puede terminar PIDs que AtlasGeo registro (nunca la del usuario)
            register_pid(self.server, self.proc.pid, Path(cmd[0]).name)
        except Exception:  # noqa: BLE001 - el registro es una ayuda, no debe impedir abrir el programa
            log.warning("no se pudo registrar el PID %s de %s", self.proc.pid, self.program, exc_info=True)
        t0 = time.time()
        while time.time() - t0 < startup_timeout:
            if self.state()["state"] == "alive":
                return None
            if self.proc.poll() is not None:
                self.stop()
                return f"{self.program} se cerro al arrancar (¿licencia, o ya hay otro {self.program} abierto?)."
            time.sleep(STARTUP_POLL_S)
        self.stop()
        return (f"{self.program} no estuvo listo en {startup_timeout:.0f}s (no cargo AtlasGeo Bridge: revisa "
                f"`atlasgeo {self.server} status`).")

    # ---- pedidos --------------------------------------------------------------------------------------------
    @classmethod
    def _sweep(cls, box: Path) -> None:
        mailbox.sweep(box, cls.out_suffix)

    def prepare_box(self) -> Path:
        """El buzon, creado y sin resultados tardios de pedidos abandonados."""
        box = self.box_dir()
        box.mkdir(parents=True, exist_ok=True)
        self._sweep(box)
        return box

    def _closed(self) -> bool:
        if self.proc is not None:
            return not self.owned_alive()
        # Ventana del usuario: mientras atiende un pedido puede no dar latido; cerrada solo si no queda el proceso.
        return self.state()["state"] != "alive" and not procs.running(self.busy_procs, exclude=self.helper_pids())

    def wait_reply(self, out: Path, timeout: float) -> str:
        """Espera el archivo de resultado `out`. Devuelve REPLY_OK, REPLY_CLOSED (la ventana se cerro; si era la de
        AtlasGeo queda cerrada) o REPLY_TIMEOUT."""
        t0 = last_check = time.time()
        while time.time() - t0 < timeout:
            if out.is_file():
                return REPLY_OK
            now = time.time()
            if self.proc is not None or now - last_check >= CLOSED_CHECK_S:
                last_check = now
                if self._closed():
                    if self.proc is not None:
                        self.stop()
                    return REPLY_CLOSED
            time.sleep(REQUEST_POLL_S)
        return REPLY_TIMEOUT

    # ---- cerrar ---------------------------------------------------------------------------------------------
    def stop(self) -> bool:
        """Cierra la ventana que abrio AtlasGeo. La del usuario (conectada) no se toca. Devuelve si cerro algo."""
        closed = False
        if self.proc is not None:
            if self.proc.poll() is None:
                procs.kill_popen(self.proc)
                closed = True
            self.clear_announce()
        self.proc = None
        return closed
