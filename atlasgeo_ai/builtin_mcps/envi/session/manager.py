"""Sesion de ENVI con ventana: una sola, compartida por todas las tools.

Orden de eleccion:
1. **conectado**: tu ENVI con la extension AtlasGeo Bridge esta escuchando (latido reciente) -> se usa esa ventana.
   AtlasGeo nunca la cierra ni la mata.
2. **lanzado**: no hay ENVI abierto -> AtlasGeo abre ENVI igual que su acceso directo (`idlrt -novm envi_rt.sav`,
   sin IDL Workbench); la extension (que se instala si falta) atiende los pedidos. Ese si lo cierra `envi_close_session`.
3. Hay un ENVI abierto sin puente -> error claro (licencia de una sesion): instalar la extension o cerrarlo.

Todo pedido corre en el hilo de la ventana de ENVI (IDL tiene uno solo): mientras dura, la ventana no responde.
"""

from __future__ import annotations

import atexit
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps import get_logger
from atlasgeo_ai.builtin_mcps.envi.core import install
from atlasgeo_ai.builtin_mcps.envi.idl.codegen import request_text
from atlasgeo_ai.builtin_mcps.envi.session import bridge, headless, procs
from atlasgeo_ai.tools.process_control import register_pid

log = get_logger("envi-mcp", server_name="envi")

MODE_CONNECTED = "conectado"   # tu ENVI con AtlasGeo Bridge
MODE_LAUNCHED = "lanzado"      # ENVI abierto por AtlasGeo
MODE_NONE = "ninguno"

CLOSED_MSG = "La sesion de ENVI se cerro durante la tarea."
STARTUP_TIMEOUT_S = 240.0      # arranque de ENVI hasta que la extension anuncia el puente
_STARTUP_POLL_S = 0.5
_REQUEST_POLL_S = 0.2
_CLOSED_CHECK_S = 10.0         # cada cuanto se mira si tu ENVI sigue abierto mientras atiende un pedido largo


def persistent() -> bool:
    return os.getenv("ENVI_PERSISTENT", "1").strip().lower() not in ("0", "false", "no")


def _request_name(gui: bool) -> str:
    """`dsp_*` (mostrar) va delante en la cola del puente; `req_*` (calculo) despues."""
    return ("dsp_" if gui else "req_") + uuid.uuid4().hex[:10]


class Session:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None   # ENVI que abrio AtlasGeo (None si usamos tu ENVI)
        self.notice: str | None = None              # aviso para el usuario (p. ej. se instalo la extension)

    # ---- estado -------------------------------------------------------------------------------------------
    def owned_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def own_pids(self) -> set[int]:
        """PID del ENVI que abrio AtlasGeo (vacio si no hay), para no contarlo como "otra instancia"."""
        return {self.proc.pid} if self.proc is not None and self.owned_alive() else set()

    def mode(self) -> str:
        if self.owned_alive():
            return MODE_LAUNCHED
        return MODE_CONNECTED if bridge.state()["state"] == "alive" else MODE_NONE

    def alive(self) -> bool:
        return self.mode() != MODE_NONE

    # ---- abrir --------------------------------------------------------------------------------------------
    def ensure(self, exe: Path, startup_timeout: float = STARTUP_TIMEOUT_S) -> str | None:
        """Deja una sesion lista (tu ENVI o uno nuevo). Devuelve un mensaje de error o None."""
        st = bridge.state()
        if self.owned_alive():
            if st["state"] == "alive":
                return None
            log.warning("el ENVI de AtlasGeo no da latido; se reinicia")
            self.stop()
        elif st["state"] == "alive":
            if procs.running(procs.IDL_PROCS):
                return None
            # Latido reciente de un ENVI que ya se cerro (o lo mataron): el anuncio no vale.
            bridge.clear_announce()
            st = {"state": "none"}
        others = procs.running(procs.ENVI_PROCS, exclude=self.own_pids())
        if others:
            pids = ", ".join(f"{o['name']} (PID {o['pid']})" for o in others)
            if st["state"] == "stale":
                return (f"Tu ENVI ({pids}) tiene AtlasGeo Bridge pero no responde desde hace {st.get('age_s')} s: "
                        "probablemente esta ocupado con una tarea. Espera a que termine y vuelve a intentar.")
            return (f"Hay un ENVI abierto sin AtlasGeo Bridge: {pids}. ENVI admite una sola sesion por licencia. "
                    "Para que AtlasGeo use esa ventana instala la extension (`atlasgeo envi install-extension`) y "
                    "reinicia ENVI (si ya la tiene, conectala desde su menu 'AtlasGeo Bridge'); o cierra ENVI.")
        return self._launch(exe, startup_timeout)

    def _ensure_extension(self, exe: Path) -> str | None:
        """El ENVI que abre AtlasGeo atiende los pedidos con la misma extension: se instala o actualiza si hace falta."""
        ext_dir = install.user_extensions_dir(install.envi_home(exe))
        if ext_dir is None:
            return "No se pudo deducir la carpeta de extensiones de ENVI: define ENVI_USER_EXTENSIONS_DIR en .env."
        status = bridge.extension_status(ext_dir)
        if status["extension_installed"] and status.get("extension_current"):
            return None
        res = bridge.install_extension(ext_dir)
        if not res.get("ok"):
            return res["error"]
        self.notice = (f"Se instalo la extension AtlasGeo Bridge en {res['installed_to']}: desde ahora tu ENVI "
                       "tambien queda conectado a AtlasGeo cuando lo abras tu (menu 'AtlasGeo Bridge' para desconectar).")
        log.info("%s", self.notice)
        return None

    def _launch(self, exe: Path, startup_timeout: float) -> str | None:
        envi_rt = install.envi_rt_sav(exe)
        if not envi_rt.is_file():
            return f"No se encontro {envi_rt} (programa de ENVI)."
        err = self._ensure_extension(exe)
        if err:
            return err
        d = bridge.bridge_dir()
        d.mkdir(parents=True, exist_ok=True)
        bridge.clear_announce()
        env = {**os.environ, bridge.ENV_BRIDGE_DIR: str(d), bridge.ENV_OWNER: bridge.OWNER_ATLASGEO}
        log.info("abriendo ENVI (sesion de AtlasGeo)")
        self.proc = subprocess.Popen([str(exe), "-novm", str(envi_rt)], env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=procs.NO_WINDOW)
        try:  # 'Matar programa' de la WebUI solo puede terminar PIDs que AtlasGeo registro (nunca tu ENVI)
            register_pid("envi", self.proc.pid, exe.name)
        except Exception:  # noqa: BLE001 - el registro es una ayuda, no debe impedir abrir ENVI
            log.warning("no se pudo registrar el PID %s de ENVI", self.proc.pid, exc_info=True)
        t0 = time.time()
        while time.time() - t0 < startup_timeout:
            if bridge.state()["state"] == "alive":
                return None
            if self.proc.poll() is not None:
                self.stop()
                return "ENVI se cerro al arrancar (¿licencia, o ya hay un ENVI abierto?)."
            time.sleep(_STARTUP_POLL_S)
        self.stop()
        return (f"ENVI no estuvo listo en {startup_timeout:.0f}s (no cargo la extension AtlasGeo Bridge: revisa "
                "`atlasgeo envi status`).")

    # ---- pedidos ------------------------------------------------------------------------------------------
    @staticmethod
    def _sweep(box: Path) -> None:
        """Borra resultados de pedidos abandonados por timeout que terminaron despues."""
        for cancel in box.glob("*.cancel"):
            out = cancel.with_suffix(".out")
            if out.is_file():
                out.unlink(missing_ok=True)
                cancel.unlink(missing_ok=True)

    def _closed(self) -> bool:
        if self.proc is not None:
            return not self.owned_alive()
        # Tu ENVI: mientras atiende el pedido no hay latido; se da por cerrado solo si ya no queda IDL corriendo.
        return bridge.state()["state"] != "alive" and not procs.running(procs.IDL_PROCS)

    def request(self, name: str, text: str, timeout: float) -> list[str] | str:
        """Deja un pedido (`req_*` / `dsp_*`) en el buzon y devuelve sus lineas OUT/ERR/DONE (o un mensaje de error)."""
        box = bridge.box_dir()
        box.mkdir(parents=True, exist_ok=True)
        self._sweep(box)
        tmp = box / f"{name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, box / f"{name}.txt")
        out = box / f"{name}.out"
        t0 = last_check = time.time()
        while time.time() - t0 < timeout:
            if out.is_file():
                lines = out.read_text(encoding="utf-8", errors="replace").splitlines()
                out.unlink(missing_ok=True)
                return lines
            now = time.time()
            if self.proc is not None or now - last_check >= _CLOSED_CHECK_S:
                last_check = now
                if self._closed():
                    (box / f"{name}.txt").unlink(missing_ok=True)
                    if self.proc is not None:
                        self.stop()
                    return CLOSED_MSG
            time.sleep(_REQUEST_POLL_S)
        if self.proc is not None:
            self.stop()  # ENVI propio colgado: se reabre en la proxima llamada
            return f"ENVI excedio el timeout de {timeout:.0f}s; la sesion se reinicio (sube `timeout` si la tarea es pesada)."
        # Tu ENVI: nunca se mata (perderias lo que tienes abierto). El pedido se marca como abandonado.
        (box / f"{name}.cancel").write_text("", encoding="utf-8")
        return (f"ENVI sigue ocupado con el pedido tras {timeout:.0f}s. Tu ENVI no se cerro; su resultado se descartara "
                "al terminar. Espera a que termine antes de pedir otra cosa, o repite con un `timeout` mayor.")

    # ---- cerrar -------------------------------------------------------------------------------------------
    def stop(self) -> bool:
        """Cierra el ENVI que abrio AtlasGeo. Tu ENVI (conectado) no se toca. Devuelve si cerro algo."""
        closed = False
        if self.proc is not None:
            if self.proc.poll() is None:
                procs.kill_tree(self.proc)
                closed = True
            bridge.clear_announce()
        self.proc = None
        return closed


SESSION = Session()
atexit.register(SESSION.stop)


def run_body(exe: Path, body: list[str], timeout: float, gui: bool = False) -> dict[str, Any]:
    """Ejecuta `body` (una sentencia IDL por linea) en la sesion de ENVI, o headless si ENVI_PERSISTENT=0.

    Devuelve {"lines", "elapsed_s"} o {"error"}. `gui=True` lo pone delante en la cola (mostrar capas: rapido);
    corre en el mismo hilo que todo lo demas."""
    try:
        text = request_text(body)
    except ValueError as exc:
        return {"error": f"Pedido no valido: {exc}"}
    name = _request_name(gui)
    if not persistent():
        return headless.run(exe, name, text, timeout)
    t0 = time.time()
    res: list[str] | str = CLOSED_MSG
    with procs.RUN_LOCK:
        for attempt in (1, 2):
            err = SESSION.ensure(exe)
            if err:
                return {"error": err}
            res = SESSION.request(name, text, timeout)
            if res == CLOSED_MSG and attempt == 1:
                log.warning("la sesion se cerro durante el pedido; se reabre y se reintenta una vez")
                continue
            break
    if isinstance(res, str):
        return {"error": res}
    return {"lines": res, "elapsed_s": round(time.time() - t0, 1)}
